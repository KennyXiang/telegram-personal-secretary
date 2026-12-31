"""On-demand only. No background work or model calls."""
from datetime import timedelta

from core import settings, timeutil
from core.reports import report
from core.types import STORE_OWN, STORE_READ_ALL, Skill, Tool
from skills.obsidian import vault
from skills.obsidian.skill import vault_dir

TAGS = ("灵感", "项目", "收藏", "愿望", "人际", "生活")


class Life(Skill):
    name = "life"
    permissions = {STORE_OWN, STORE_READ_ALL}

    async def capture(self, kind, text):
        if not settings.enabled(self.ctx.store, "life"):
            return {"error":"生活记录已关闭"}
        if kind not in TAGS or not text.strip() or len(text) > 1500:
            return {"error":"分类或长度不合适"}
        line = f"#助手/{kind} " + " ".join(text.split())
        path = vault.apply(vault_dir(), {"op":"append_diary", "date":str(timeutil.now().date()), "text":line})
        return {"saved":path, "line":line}

    async def suggest_slot(self, start, end, minutes=30):
        """A window supplied by the owner, with buffers around timed reminders."""
        if not settings.enabled(self.ctx.store, "life"):
            return {"error":"排程已关闭"}
        a, b = max(timeutil.parse(start), timeutil.now()), timeutil.parse(end)
        if b <= a or a.date() != b.date() or not 5 <= minutes <= 480:
            return {"error":"请选择同一天内尚未过去的空档和5到480分钟时长"}
        pad, span = timedelta(minutes=15), timedelta(minutes=minutes)
        rows = self.ctx.store.all("SELECT remind_at FROM todos WHERE status='open' AND remind_at BETWEEN ? AND ? ORDER BY remind_at",
                                  (timeutil.to_db(a-pad), timeutil.to_db(b+pad)))
        for row in rows:
            point = timeutil.from_db(row["remind_at"])
            if a + span <= point - pad:
                break
            a = max(a, point + pad)
        if a + span > b:
            return {"no_slot":True}
        return {"start":timeutil.fmt(a), "end":timeutil.fmt(a+span),
                "limit":"仅避开已知定时提醒前后15分钟，未连接日历，未写入安排"}

    def tools(self):
        return [
            Tool("capture", "明确让你随手记或收藏才调用。按内容分类，写入今天的 Obsidian 日记，不加待办。",
                 {"type":"object","properties":{"kind":{"type":"string","enum":list(TAGS)},
                  "text":{"type":"string"}},"required":["kind","text"]}, self.capture),
            Tool("suggest_slot", "根据用户提供的当天空闲窗口推荐时间，起止为当地日期时间，不创建提醒。",
                 {"type":"object","properties":{"start":{"type":"string"},"end":{"type":"string"},
                  "minutes":{"type":"integer"}},"required":["start","end"]}, self.suggest_slot, {STORE_READ_ALL})]

    async def notes(self, args):
        """/notes 愿望 — 查分类随手记，也可查灵感、项目、收藏、人际、生活"""
        if args and args not in TAGS:
            return "可选分类：" + "、".join(TAGS)
        rows = vault.search(vault_dir(), "#助手/" + args, 18)
        return report(r["text"] for r in rows) or "暂时没有这类记录。"

    def commands(self):
        return {"notes":self.notes}


def create():
    return Life()
