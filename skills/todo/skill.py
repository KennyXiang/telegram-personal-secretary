"""Timed reminders: one-off or repeating pushes at a set time (DESIGN.md D8, D15, D16).
Todos themselves live in Obsidian (skills/obsidian); this skill only rings the bell."""
from __future__ import annotations

from datetime import datetime, timedelta

from croniter import croniter

from core import timeutil
from core.reports import report
from core.types import NOTIFY_OWNER, STORE_OWN, URGENT, Command, Job, Skill, Tool
from core.i18n import L

BULK_CONFIRM = 3  # deleting more than this many at once needs confirmation (DESIGN.md §5.3)


def _row(r: dict) -> dict:
    out = {"id": r["id"], "title": r["title"], "status": r["status"]}
    if r["remind_at"]:
        out["remind_at"] = timeutil.fmt(r["remind_at"])
    if r["repeat_cron"]:
        out["repeat_cron"] = r["repeat_cron"]
    if r["note"]:
        out["note"] = r["note"]
    return out


def _t(s: str | None) -> str | None:
    return timeutil.to_db(timeutil.parse(s)) if s else None


def _line(r: dict) -> str:
    when = f"⏰ {r['remind_at']}" if r.get("remind_at") else L("(no time)", "（无时间）")
    return f"#{r['id']} {r['title']} {when}" + (L(f" repeats {r['repeat_cron']}", f" 周期 {r['repeat_cron']}") if r.get("repeat_cron") else "")


class TodoSkill(Skill):
    name = "todo"
    permissions = {STORE_OWN, NOTIFY_OWNER}

    def _get(self, id: int) -> dict | None:
        return self.ctx.store.one("SELECT * FROM todos WHERE id=?", (id,))

    def open_reminders(self) -> list[dict]:
        return self.ctx.store.all("SELECT * FROM todos WHERE status='open' AND remind_at IS NOT NULL "
                                  "ORDER BY remind_at, id")

    # --- tools ---------------------------------------------------------------
    async def add_reminder(self, title: str, remind_at: str | None = None, repeat_cron: str | None = None,
                           note: str | None = None) -> dict:
        now = timeutil.now()
        if repeat_cron:
            if not croniter.is_valid(repeat_cron):
                return {"error": L(f"invalid cron expression: {repeat_cron}", f"cron 表达式无效: {repeat_cron}")}
            if not remind_at:
                remind_at = croniter(repeat_cron, now).get_next(datetime).strftime("%Y-%m-%d %H:%M")
        if not remind_at:
            return {"error": L("A reminder needs a time (remind_at) or a schedule (repeat_cron); put things without a time into the Obsidian tasks", "提醒需要时间（remind_at）或周期（repeat_cron）；没有时间的事项请记成 Obsidian 待办")}
        if not repeat_cron and timeutil.parse(remind_at) <= now:
            return {"error": L(f"The time {timeutil.fmt(timeutil.parse(remind_at))} is already past; please check it", f"提醒时间 {timeutil.fmt(timeutil.parse(remind_at))} 已经过去了，请确认时间")}
        cur = self.ctx.store.execute(
            "INSERT INTO todos(title,note,remind_at,repeat_cron,created_at) VALUES(?,?,?,?,?)",
            (title.strip(), note, _t(remind_at), repeat_cron, timeutil.to_db(now)))
        return {"added": _row(self._get(cur.lastrowid))}

    async def list_reminders(self, status: str = "open") -> dict:
        if status == "open":
            rows = self.open_reminders()
        else:
            where = "" if status == "all" else "WHERE status='done'"
            rows = self.ctx.store.all(f"SELECT * FROM todos {where} ORDER BY id DESC LIMIT 50")
        return {"count": len(rows), "reminders": [_row(r) for r in rows]}

    async def cancel_reminder(self, ids: list[int]) -> dict:
        now = timeutil.to_db(timeutil.now())
        done = [i for i in ids if self.ctx.store.execute(
            "UPDATE todos SET status='done', done_at=?, remind_at=NULL WHERE id=? AND status='open'", (now, i)).rowcount]
        return {"cancelled": done, "not_found_or_already_done": [i for i in ids if i not in done]}

    async def update_reminder(self, id: int, title: str | None = None, remind_at: str | None = None,
                              repeat_cron: str | None = None, note: str | None = None,
                              clear: list[str] | None = None) -> dict:
        r = self._get(id)
        if not r:
            return {"error": L(f"reminder {id} does not exist", f"提醒 {id} 不存在")}
        if repeat_cron and not croniter.is_valid(repeat_cron):
            return {"error": L(f"invalid cron expression: {repeat_cron}", f"cron 表达式无效: {repeat_cron}")}
        clear = set(clear or [])
        new = {
            "title": title or r["title"],
            "remind_at": _t(remind_at) if remind_at else r["remind_at"],
            "repeat_cron": None if "repeat_cron" in clear else (repeat_cron or r["repeat_cron"]),
            "note": None if "note" in clear else (r["note"] if note is None else note),
        }
        if new["repeat_cron"] and not remind_at:
            new["remind_at"] = timeutil.to_db(croniter(new["repeat_cron"], timeutil.now()).get_next(datetime))
        self.ctx.store.execute(
            "UPDATE todos SET title=:title, remind_at=:remind_at, repeat_cron=:repeat_cron, note=:note WHERE id=:id",
            {**new, "id": id})
        return {"updated": _row(self._get(id))}

    async def delete_reminder(self, ids: list[int], confirm: bool = False) -> dict:
        rows = [r for i in ids if (r := self._get(i))]
        if len(rows) > BULK_CONFIRM and not confirm:
            return {"needs_confirmation": True, "will_delete": [_row(r) for r in rows],
                    "hint": L("Show these entries to the user first and call again with confirm=true once they agree", "请先把这些条目给用户确认，用户同意后再以 confirm=true 调用")}
        for r in rows:
            self.ctx.store.execute("DELETE FROM todos WHERE id=?", (r["id"],))
        return {"deleted": [r["id"] for r in rows]}

    # --- firing --------------------------------------------------------------
    async def fire_reminders(self) -> None:
        """Runs every minute. Reminders missed while the bot was down fire on the next run."""
        now = timeutil.now()
        due = self.ctx.store.all(
            "SELECT * FROM todos WHERE status='open' AND remind_at IS NOT NULL AND remind_at<=? ORDER BY remind_at",
            (timeutil.to_db(now),))
        for r in due:
            text = f"⏰ {r['title']}" + (f"\n{r['note']}" if r["note"] else "")
            if (now - timeutil.from_db(r["remind_at"])).total_seconds() > 300:
                text += L(f"\n(was due {timeutil.fmt(r['remind_at'])}, delivered late)", f"\n（原定 {timeutil.fmt(r['remind_at'])}，迟到了）")
            await self.ctx.notify(text, URGENT)
            if r["repeat_cron"]:
                nxt = timeutil.to_db(croniter(r["repeat_cron"], now).get_next(datetime))
                self.ctx.store.execute("UPDATE todos SET remind_at=? WHERE id=?", (nxt, r["id"]))
            else:
                self.ctx.store.execute("UPDATE todos SET remind_at=NULL, status='done', done_at=? WHERE id=?",
                                       (timeutil.to_db(now), r["id"]))

    # --- wiring --------------------------------------------------------------
    def tools(self) -> list[Tool]:
        ids = {"type": "array", "items": {"type": "integer"}, "description": L("Reminder ids", "提醒 id 列表")}
        props = {
            "title": {"type": "string", "description": L("What to be reminded of", "提醒的内容")},
            "remind_at": {"type": "string", "description": L("When to remind, YYYY-MM-DD HH:MM in the user's time zone; pushed to the user at that time", "提醒时间 YYYY-MM-DD HH:MM（用户时区）；到点推送给用户")},
            "repeat_cron": {"type": "string",
                            "description": L("5-field cron expression for repeating reminders in the user's time zone, e.g. weekdays at 8: '0 8 * * 1-5'", "周期提醒的 5 段 cron 表达式（用户时区），如每个工作日 8 点 '0 8 * * 1-5'")},
            "note": {"type": "string", "description": L("Extra details", "补充说明")},
        }
        return [
            Tool("add_reminder", L("Set a reminder that is pushed at a given time (one-off: remind_at, repeating: repeat_cron). "
                 "This is only an alarm; the thing to do goes into the Obsidian tasks (add_task).", "设一个到点推送的提醒（一次性填 remind_at，周期性填 repeat_cron）。"
                 "这只是闹钟；要做的事本身记到 Obsidian 待办（add_task）。"),
                 {"type": "object", "properties": props, "required": ["title"]}, self.add_reminder),
            Tool("list_reminders", L("List reminders; by default only the pending ones", "列出提醒，默认只列还没响的"),
                 {"type": "object", "properties": {"status": {"type": "string", "enum": ["open", "done", "all"]}}},
                 self.list_reminders),
            Tool("cancel_reminder", L("Cancel reminders (also how to stop repeating ones)", "取消提醒（周期提醒也是用它停掉）"),
                 {"type": "object", "properties": {"ids": ids}, "required": ["ids"]}, self.cancel_reminder),
            Tool("update_reminder", L("Change a reminder's text, time, schedule or note; clear lists the fields to empty", "修改提醒的内容、时间、周期或备注；clear 列出要清空的字段"),
                 {"type": "object", "properties": {
                     "id": {"type": "integer"}, **props,
                     "clear": {"type": "array", "items": {"type": "string", "enum": ["repeat_cron", "note"]}}},
                  "required": ["id"]}, self.update_reminder),
            Tool("delete_reminder", L(f"Delete reminder records. More than {BULK_CONFIRM} needs the user's confirmation, then pass confirm=true", f"删除提醒记录。超过 {BULK_CONFIRM} 条需要用户确认后传 confirm=true"),
                 {"type": "object", "properties": {"ids": ids, "confirm": {"type": "boolean"}},
                  "required": ["ids"]}, self.delete_reminder),
        ]

    async def cleanup(self) -> None:
        """Nightly: finished reminders older than 30 days are deleted."""
        cutoff = timeutil.to_db(timeutil.now() - timedelta(days=30))
        self.ctx.store.execute("DELETE FROM todos WHERE status='done' AND done_at < ?", (cutoff,))

    def jobs(self) -> list[Job]:
        return [Job("todo.fire_reminders", "* * * * *", self.fire_reminders),
                Job("todo.cleanup", "20 3 * * *", self.cleanup)]

    async def cmd_remind(self, _: str) -> str:
        """/remind — pending reminders
        /remind — 列出还没响的提醒"""
        rows = [_row(r) for r in self.open_reminders()]
        return report(_line(r) for r in rows) if rows else L("No pending reminders.", "没有待响的提醒。")

    def commands(self) -> dict[str, Command]:
        return {"remind": self.cmd_remind}


def create() -> TodoSkill:
    return TodoSkill()
