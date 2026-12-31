"""Training plan, workout log and body weight. Reminds on training days; never nags (DESIGN.md §6)."""
from __future__ import annotations

from datetime import date, timedelta

from core import settings, timeutil
from core.types import NOTIFY_OWNER, STORE_OWN, Command, Job, Skill, Tool

WD = "一二三四五六日"
STATUS = {"done": "完成", "partial": "部分完成", "skipped": "跳过"}
DEFAULT_NOTE = "请按当天状态调整训练。"


def _day(s: str | None) -> date:
    return timeutil.parse(s).date() if s else timeutil.now().date()


class FitnessSkill(Skill):
    name = "fitness"
    permissions = {STORE_OWN, NOTIFY_OWNER}

    def setting_defaults(self) -> dict:
        return {"fitness.reminder_note": DEFAULT_NOTE}

    def _plan(self, weekday: int) -> dict | None:
        return self.ctx.store.one("SELECT weekday, name, exercises FROM fitness_plan WHERE weekday=?", (weekday,))

    def weekly_avg(self, weeks: int = 8) -> list[dict]:
        since = (timeutil.now().date() - timedelta(weeks=weeks)).isoformat()
        rows = self.ctx.store.all("SELECT day, weight FROM body_metrics WHERE weight IS NOT NULL AND day >= ? "
                                  "ORDER BY day", (since,))
        weeks_: dict[str, list[float]] = {}
        for r in rows:
            d = date.fromisoformat(r["day"])
            monday = (d - timedelta(days=d.weekday())).isoformat()
            weeks_.setdefault(monday, []).append(r["weight"])
        return [{"week_of": k, "avg": round(sum(v) / len(v), 1), "n": len(v)} for k, v in weeks_.items()]

    # --- tools -----------------------------------------------------------------
    async def get_plan(self, weekday: int | None = None) -> dict:
        today = timeutil.now().isoweekday()
        if weekday:
            p = self._plan(weekday)
            return {"weekday": f"周{WD[weekday - 1]}", "plan": p or "休息日"}
        rows = {r["weekday"]: r for r in self.ctx.store.all("SELECT * FROM fitness_plan")}
        return {"today": f"周{WD[today - 1]}",
                "week": [{"weekday": f"周{WD[i - 1]}", "name": rows[i]["name"] if i in rows else "休息",
                          "exercises": rows[i]["exercises"] if i in rows else ""} for i in range(1, 8)]}

    async def set_plan(self, weekday: int, name: str = "", exercises: str = "") -> dict:
        if not 1 <= weekday <= 7:
            return {"error": "weekday 必须是 1（周一）到 7（周日）"}
        if not name.strip():
            self.ctx.store.execute("DELETE FROM fitness_plan WHERE weekday=?", (weekday,))
            return {"set": f"周{WD[weekday - 1]} 改为休息日"}
        self.ctx.store.execute(
            "INSERT INTO fitness_plan(weekday,name,exercises,updated_at) VALUES(?,?,?,?) ON CONFLICT(weekday) "
            "DO UPDATE SET name=excluded.name, exercises=excluded.exercises, updated_at=excluded.updated_at",
            (weekday, name.strip(), exercises.strip(), timeutil.to_db(timeutil.now())))
        return {"set": self._plan(weekday)}

    async def log_workout(self, status: str = "done", day: str | None = None, note: str | None = None) -> dict:
        if status not in STATUS:
            return {"error": f"status 只能是 {list(STATUS)}"}
        d = _day(day)
        plan = self._plan(d.isoweekday())
        self.ctx.store.execute(
            "INSERT INTO workouts(day,plan_name,status,note,created_at) VALUES(?,?,?,?,?) ON CONFLICT(day) "
            "DO UPDATE SET plan_name=excluded.plan_name, status=excluded.status, note=excluded.note",
            (d.isoformat(), plan["name"] if plan else "计划外", status, note, timeutil.to_db(timeutil.now())))
        return {"logged": {"day": d.isoformat(), "plan": plan["name"] if plan else "计划外",
                           "status": STATUS[status], "note": note}}

    async def log_body(self, weight: float | None = None, waist: float | None = None, day: str | None = None) -> dict:
        if weight is None and waist is None:
            return {"error": "至少要有体重或腰围"}
        if weight is not None and not 30 <= weight <= 250:
            return {"error": f"体重 {weight} kg 不合理，请确认单位"}
        d = _day(day).isoformat()
        self.ctx.store.execute(
            "INSERT INTO body_metrics(day,weight,waist,created_at) VALUES(?,?,?,?) ON CONFLICT(day) DO UPDATE SET "
            "weight=COALESCE(excluded.weight, weight), waist=COALESCE(excluded.waist, waist)",
            (d, weight, waist, timeutil.to_db(timeutil.now())))
        return {"logged": self.ctx.store.one("SELECT day, weight, waist FROM body_metrics WHERE day=?", (d,)),
                "weekly_avg": self.weekly_avg(4),
                "hint": "看周平均趋势，不评价单日波动"}

    async def fitness_history(self, days: int = 28) -> dict:
        since = (timeutil.now().date() - timedelta(days=days)).isoformat()
        return {"workouts": self.ctx.store.all("SELECT * FROM workouts WHERE day >= ? ORDER BY day DESC", (since,)),
                "body": self.ctx.store.all("SELECT day, weight, waist FROM body_metrics WHERE day >= ? ORDER BY day DESC",
                                           (since,)),
                "weekly_avg": self.weekly_avg()}

    # --- reminder & context ------------------------------------------------------------
    def _today_text(self) -> str | None:
        p = self._plan(timeutil.now().isoweekday())
        if not p:
            return None
        return f"🏋️ 今天{p['name']}\n{p['exercises']}"

    async def morning(self) -> None:
        text = self._today_text()
        if text:  # rest days: no message
            note = settings.get(self.ctx.store, "fitness.reminder_note", DEFAULT_NOTE)
            await self.ctx.notify.proactive("fitness", text + (f"\n\n{note}" if note else ""),
                                            timeutil.now().date().isoformat())

    def context(self) -> str:
        today = timeutil.now().date()
        p = self._plan(today.isoweekday())
        w = self.ctx.store.one("SELECT status FROM workouts WHERE day=?", (today.isoformat(),))
        avg = self.weekly_avg(2)
        line = f"今天周{WD[today.isoweekday() - 1]}：" + (f"计划{p['name']}" if p else "休息日")
        if w:
            line += f"，已记录{STATUS[w['status']]}"
        elif p:
            line += "，还没记录"
        if avg:
            line += f"；最近体重周均 {avg[-1]['avg']} kg"
        return ("## 健身\n" + line + "\n具体动作用 get_plan 查。练完/跳过用 log_workout 记，体重用 log_body 记。"
                "疼痛或明显疲劳时优先调整，不要催练；体重只看周平均。")

    # --- wiring --------------------------------------------------------------------------
    def tools(self) -> list[Tool]:
        wd = {"type": "integer", "description": "1=周一 … 7=周日"}
        day = {"type": "string", "description": "日期 YYYY-MM-DD，默认今天"}
        return [
            Tool("get_plan", "查训练计划：传 weekday 查某天，不传查整周", {"type": "object", "properties": {"weekday": wd}},
                 self.get_plan),
            Tool("set_plan", "修改某天的训练计划；name 留空 = 改成休息日。exercises 每行一个动作，如「腿举 3×8–12」",
                 {"type": "object", "properties": {"weekday": wd, "name": {"type": "string"},
                                                   "exercises": {"type": "string"}}, "required": ["weekday"]},
                 self.set_plan),
            Tool("log_workout", "记录一次训练：done 完成 / partial 部分完成 / skipped 跳过；同一天再记会覆盖",
                 {"type": "object", "properties": {"status": {"type": "string", "enum": list(STATUS)}, "day": day,
                                                   "note": {"type": "string", "description": "加减重量、哪里不舒服等"}}},
                 self.log_workout),
            Tool("log_body", "记录体重（kg）和/或腰围（cm）", {"type": "object", "properties": {
                "weight": {"type": "number"}, "waist": {"type": "number"}, "day": day}}, self.log_body),
            Tool("fitness_history", "最近的训练记录、体重和每周平均体重",
                 {"type": "object", "properties": {"days": {"type": "integer", "description": "默认 28"}}},
                 self.fitness_history),
        ]

    def jobs(self) -> list[Job]:
        return [Job("fitness.morning", self.ctx.config.get("cron", "0 9 * * *"), self.morning)]

    async def cmd_workout(self, _: str) -> str:
        """/workout — 今天的训练计划和是否已记录"""
        text = self._today_text() or "今天是休息日。"
        w = self.ctx.store.one("SELECT status, note FROM workouts WHERE day=?", (timeutil.now().date().isoformat(),))
        return text + (f"\n\n已记录：{STATUS[w['status']]}" + (f"（{w['note']}）" if w["note"] else "") if w else "")

    async def cmd_weight(self, args: str) -> str:
        """/weight 70.5 — 记录今天的体重；不带数字则显示每周平均"""
        if args.strip():
            try:
                r = await self.log_body(weight=float(args.strip()))
            except ValueError:
                return "用法：/weight 70.5"
            if "error" in r:
                return r["error"]
        weeks = self.weekly_avg()
        if not weeks:
            return "还没有体重记录。"
        return ("已记录。" if args.strip() else "") + "每周平均：\n" + "\n".join(
            f"{w['week_of'][5:]} 起 {w['avg']} kg（{w['n']} 次）" for w in weeks)

    def commands(self) -> dict[str, Command]:
        return {"workout": self.cmd_workout, "weight": self.cmd_weight}


def create() -> FitnessSkill:
    return FitnessSkill()
