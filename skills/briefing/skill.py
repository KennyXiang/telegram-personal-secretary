"""Daily morning brief. Pure formatting over other skills' tables — no LLM call, so it is
cheap, deterministic and still works when the LLM is down or over budget."""
from __future__ import annotations

import sqlite3
from datetime import timedelta

from core import timeutil, settings
from core.approval import offer, track_choices
from core.reports import report
from core.types import INFO, NOTIFY_OWNER, STORE_READ_ALL, Command, Job, Skill
from skills.obsidian import vault
from skills.obsidian.skill import vault_dir

MAX_LINES = 8


class BriefingSkill(Skill):
    name = "briefing"
    permissions = {STORE_READ_ALL, NOTIFY_OWNER}

    def _todos(self, start: str, end: str) -> list[str]:
        """Obsidian tasks (overdue / due or planned today) + today's timed reminders."""
        today = timeutil.now().date().isoformat()
        tasks = [t for t in vault.scan_tasks(vault_dir()) if t["status"] == "open"]
        overdue = sorted((t for t in tasks if t.get("due") and t["due"] < today), key=lambda t: t["due"])
        now_ = [t for t in tasks if today in (t.get("due"), t.get("scheduled")) and t not in overdue]
        reminders = self.ctx.store.all("SELECT title, remind_at FROM todos WHERE status='open' AND remind_at >= ? "
                                       "AND remind_at < ? ORDER BY remind_at", (start, end))
        now_.sort(key=lambda t: t.get("due") != today)
        out = []
        if settings.enabled(self.ctx.store, "focus") and (now_ or overdue):
            pick = (now_ if now_ and now_[0].get("due") == today else overdue or now_)[0]
            out.append(("已逾期，建议先处理：" if pick in overdue else ("今天截止，建议先处理：" if pick.get("due")==today else "建议先处理：")) + pick["text"][:100])
            now_ = [t for t in now_ if t != pick]
            overdue = [t for t in overdue if t != pick]
            tasks.remove(pick)
        if overdue:
            out.append("⚠️ 已逾期")
            out += [f"• {t['text']}（📅 {t['due'][5:]}）" for t in overdue[:MAX_LINES]]
        if now_:
            out.append("📌 今天")
            out += [f"• {t['text']}" + ("（今天截止）" if t.get("due") == today else "") for t in now_[:MAX_LINES]]
        if settings.enabled(self.ctx.store, "deadlines"):
            soon = [(timeutil.now().date()+timedelta(days=d)).isoformat() for d in (1, 3)]
            for t in sorted((t for t in tasks if t.get("due") in soon and t not in now_), key=lambda t: t["due"])[:3]:
                out.append(f"提前准备 · {t['due'][5:]} 截止 · {t['text'][:80]}")
        if reminders:
            out.append("⏰ 今天的提醒")
            out += [f"• {timeutil.from_db(r['remind_at']):%H:%M} {r['title']}" for r in reminders[:MAX_LINES]]
        if not out:
            out.append("📌 今天没有安排的待办")
        rest = len(tasks) - len(overdue) - len(now_)
        if rest > 0:
            out.append(f"另有 {rest} 条未完成待办，发 /todo 查看")
        if vault.conflict_files(vault_dir()):
            out.append("（Obsidian 有同步冲突文件，请合并后删除）")
        return out

    def _tracks(self, before: str) -> list[str]:
        try:
            due = self.ctx.store.all("SELECT id, title FROM tracks WHERE status!='closed' AND next_check_at < ? "
                                     "ORDER BY next_check_at", (before,))
            n = self.ctx.store.one("SELECT COUNT(*) n FROM tracks WHERE status!='closed'")["n"]
        except sqlite3.OperationalError:  # memory skill never enabled
            return []
        if not n:
            return []
        out = ["🔎 跟进事项"]
        out += [f"• 今天该看一眼：[{t['id']}] {t['title']}" for t in due]
        out.append(f"共 {n} 件进行中，发 /track 查看")
        return out

    def _mails(self, since: str) -> list[str]:
        try:
            rows = self.ctx.store.all("SELECT account, category, summary FROM mails WHERE created_at >= ? "
                                      "AND category IN ('urgent','action') ORDER BY category DESC, id", (since,))
            counts = {r["category"]: r["n"] for r in self.ctx.store.all(
                "SELECT category, COUNT(*) n FROM mails WHERE created_at >= ? GROUP BY category", (since,))}
        except sqlite3.OperationalError:  # mail skill never enabled
            return []
        out = ["📧 邮件（过去 24 小时）"]
        mark = {"urgent": "🔴", "action": "🟡"}
        out += [f"{mark[r['category']]} [{r['account']}] {r['summary']}" for r in rows[:MAX_LINES]]
        if len(rows) > MAX_LINES:
            out.append(f"…还有 {len(rows) - MAX_LINES} 封，发 /mail 查看")
        tail = [f"可浏览 {counts['fyi']} 封" if counts.get("fyi") else "",
                f"已忽略营销/订阅 {counts['ignore']} 封" if counts.get("ignore") else ""]
        if not rows:
            out.append("没有需要处理的邮件")
        if any(tail):
            out.append("，".join(t for t in tail if t))
        return out

    def compose(self) -> str:
        now = timeutil.now()
        start = now.replace(hour=0, minute=0, second=0)
        lines = [f"☀️ 早上好，今天是 {now:%m月%d日} 周{timeutil.WEEKDAYS[now.weekday()]}", ""]
        lines += self._todos(timeutil.to_db(start), timeutil.to_db(start + timedelta(days=1)))
        tracks = self._tracks(timeutil.to_db(start + timedelta(days=1)))
        if tracks:
            lines += [""] + tracks
        mail = self._mails(timeutil.to_db(now - timedelta(hours=24)))
        if mail:
            lines += [""] + mail
        return report(lines)

    async def send_brief(self) -> None:
        s, now = self.ctx.store, timeutil.now()
        day = str(now.date())
        if s.kv_get("notice.briefing") == day:
            return
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        lines = [f"早呀，今天是 {now:%m 月 %d 日}，周{timeutil.WEEKDAYS[now.weekday()]}。"]
        lines += self._todos(timeutil.to_db(start), timeutil.to_db(start + timedelta(days=1)))
        current = []
        due = s.all("SELECT * FROM tracks WHERE status!='closed' AND ((next_check_at IS NOT NULL AND next_check_at<=?) "
                    "OR (next_check_at IS NULL AND deadline<=? AND kind NOT IN ('生日','纪念日'))) "
                    "ORDER BY COALESCE(next_check_at,deadline) LIMIT 4", (timeutil.to_db(now),day))
        for t in due:
            last = s.one("SELECT source,created_at FROM track_notes WHERE track_id=? ORDER BY id DESC LIMIT 1", (t["id"],))
            if last and last["source"]=="mail" and timeutil.from_db(last["created_at"]) > now-timedelta(hours=18):
                continue
            action = {"退款":"先核对原支付渠道，仍未到账就带订单号联系商家。",
                      "物流":"先看承运商最后一条记录，超出预计时间再联系商家。",
                      "申请":"先到申请系统核对状态，超过公布时间再询问负责部门。",
                      "订阅":"先看下一笔扣款和用量，再决定是否续订。",
                      "证件":"核对办理周期和预约名额，别把证件号码发给我。"}.get(
                          t["kind"],"建议先核对对方是否有新回复，已办妥就结束跟进。")
            lines.append(f"跟进 #{t['id']} · {t['title'][:80]}"+(f" · 约定日期 {t['deadline']}" if t["deadline"] else "")+"\n"+action)
            current.append(t)
        if settings.enabled(s, "deadlines"):
            for t in s.all("SELECT id,title,kind,deadline FROM tracks WHERE status!='closed' AND deadline BETWEEN ? AND ? ORDER BY deadline",
                           (day,str(now.date()+timedelta(days=30)))):
                d = (timeutil.parse(t["deadline"]).date()-now.date()).days
                offsets = {"证件":(30,7,1,0), "订阅":(7,1,0), "生日":(7,0), "纪念日":(7,0),
                           "物流":(0,), "退款":(0,)}.get(t["kind"], (3,1,0))
                if d in offsets and not any(x["id"]==t["id"] for x in current):
                    lines.append(f"{t['kind']} · {t['deadline']} · {t['title'][:90]}")
        if settings.enabled(s, "quiet"):
            plan = s.one("SELECT name FROM fitness_plan WHERE weekday=?", (now.isoweekday(),))
            if plan and not s.one("SELECT 1 FROM workouts WHERE day=?", (day,)):
                lines.append(f"今天练{plan['name']}，动作见 /workout。")
                note = settings.get(s, "fitness.reminder_note", "")
                if note:
                    lines[-1] += "\n" + note[:160]
            if review := s.kv_get("digest.review"):
                lines.append(review)
        await self._digest(lines, day, current)

    async def evening(self):
        await self._digest(["傍晚邮件小结"], "pm-" + str(timeutil.now().date()), None)

    async def _digest(self, lines, day, current):
        s, now = self.ctx.store, timeutil.now()
        evening = current is None
        kind = "evening" if evening else "briefing"
        if s.kv_get("notice." + kind) == day:
            return
        rows = s.all("SELECT m.id,m.account,m.from_addr,m.created_at,m.summary,m.category,m.proposal FROM mails m "
                     "WHERE m.notified=0 AND m.important=0 AND m.track_id IS NULL AND m.category='action' "
                     "ORDER BY m.id LIMIT 9")
        buttons, used, unique = [], [], set()
        for t in current or []:
            buttons.extend(track_choices(s,t))
        for r in rows[:8]:
            used.append(r["id"])
            summary = " ".join(r["summary"].split())
            if (r["account"],r["from_addr"],summary) in unique:
                continue
            unique.add((r["account"],r["from_addr"],summary))
            n = len(unique)
            label = "邮件"
            lines.append(f"{label} {n} [{r['account']}] · {summary[:220]}")
            if r["proposal"]:
                lines[-1] += "\n建议：" + r["proposal"]
            buttons.append((f"邮件 {n} 加待办", offer(s, "mail_task", {"id": r["id"], "at": r["created_at"]}, 86400)))
        if len(rows) > 8:
            lines.append("还有邮件，发 /mail 查看。")
        ordinary = s.all("SELECT id,summary FROM mails WHERE category='fyi' AND important=0 AND track_id IS NULL AND notified=0 AND created_at>=? ORDER BY id DESC LIMIT 80",
                         (timeutil.to_db(now-timedelta(days=1)),))
        if ordinary:
            lines.append(f"其他动态 · {len(ordinary)} 封")
            lines.extend("· " + " ".join(r["summary"].split())[:100] for r in ordinary[:3])
            lines.append("完整摘要见 /mail，含初筛邮件见 /mail all。")
            used.extend(r["id"] for r in ordinary)

        if evening and not used:
            return
        if await self.ctx.notify.proactive(kind, report(lines), day, buttons=buttons):
            s.db.executemany("UPDATE mails SET notified=1 WHERE id=?", [(i,) for i in used])
            if evening:
                return
            for t in current:
                delay = (3,7,14,30)[min(3,t["reviews"])]
                check = now.replace(hour=0,minute=0,second=0)+timedelta(days=delay)
                if t["deadline"] and t["deadline"]>str(now.date()):
                    check = min(check,timeutil.parse(t["deadline"]))
                s.execute("UPDATE tracks SET next_check_at=?,reviews=reviews+1 WHERE id=? AND revision=? AND status!='closed'",
                          (timeutil.to_db(check),t["id"],t["revision"]))
            s.execute("DELETE FROM kv WHERE key='digest.review'")

    def jobs(self) -> list[Job]:
        return [Job("briefing.morning", self.ctx.config.get("cron", "0 8 * * *"), self.send_brief),
                Job("briefing.evening", "0 18 * * *", self.evening)]

    async def cmd_brief(self, _: str) -> str:
        """/brief — 立即生成一份早报（今日待办、跟进事项、邮件）"""
        return self.compose()

    def commands(self) -> dict[str, Command]:
        return {"brief": self.cmd_brief}


def create() -> BriefingSkill:
    return BriefingSkill()
