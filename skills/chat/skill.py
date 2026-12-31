"""Proactive small talk (DESIGN.md D14). Two stages, cheapest first:
1. Gate (free, no LLM): enabled, not paused, inside active hours, no recent conversation, min gap since the
   last one, then a dice roll sized so the expected count is ~daily_target per day, halved for each
   unanswered proactive message in a row (never zero, so it doesn't give up forever).
2. Speak (one LLM call, no tools): the model sees the normal system prompt (persona, memories, today's state)
   plus recent chat and recent topics, and may still decide there's nothing natural to say.
"""
from __future__ import annotations

import json
import logging
import random
from datetime import datetime, timedelta, timezone

from core import settings, timeutil
from core.types import LLM_CALL, NOTIFY_OWNER, STORE_OWN, STORE_READ_ALL, Command, Job, Skill, Tool

log = logging.getLogger(__name__)
ACTIVE_CONVO_MIN = 45     # skip if anyone spoke this recently
MAX_BACKOFF = 3           # unanswered streak beyond this doesn't lower the odds further
TOPICS_KEPT = 15
TICK_MIN = 30

PROMPT = """【主动聊天】现在不是 用户 在找你，是你主动开口的时刻。
像朋友一样随口说一两句任务之外的日常：可以接着他最近提过的兴趣、项目、天气季节节日，或一句轻松的问候。
- 不要催任务、不问热量体重、不查作业或训练，不提醒待办（那些有别的功能负责）。
- 不虚构自己的经历或情感，不制造依赖，不必每次都提问。≤60 字，自然、不像模板。
- 不要和这些最近聊过的话题重复：{topics}
- 小事、短期兴趣、购物纠结、闲聊一律不追问。没有新内容就不发。不要索要回复。
- 仅当最近三天 用户 明确说过一件重要的事且事件刚结束，才可标记 care=true，附 evidence 为他提到该事件的原话。问候一次即可。
- 对方说嗯、好的、忙或没接话就自然结束。输出加上 care 布尔值。
只输出 JSON：{{"send": true 或 false, "topic": "两三个字的话题", "message": "要发的话"}}"""


def _parse_db_utc(s: str) -> datetime:
    """messages.created_at is SQLite datetime('now'): naive UTC."""
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)


class ChatSkill(Skill):
    name = "chat"
    permissions = {STORE_OWN, NOTIFY_OWNER, LLM_CALL, STORE_READ_ALL}

    def setting_defaults(self) -> dict:
        c = self.ctx.config
        return {"chat.enabled": c.get("enabled", True), "chat.hours": c.get("hours", "7-23"),
                "chat.daily_target": c.get("daily_target", 1.5), "chat.min_gap_hours": c.get("min_gap_hours", 3)}

    def _s(self, key: str):
        return settings.get(self.ctx.store, f"chat.{key}", self.setting_defaults()[f"chat.{key}"])

    def _hours(self) -> tuple[int, int]:
        a, b = str(self._s("hours")).split("-")
        return int(a), int(b)

    def unanswered(self) -> int:
        """Proactive messages sent since 用户 last said anything."""
        last_user = self.ctx.store.one("SELECT MAX(id) i FROM messages WHERE role='user'")["i"] or 0
        return self.ctx.store.one("SELECT COUNT(*) n FROM messages WHERE channel='proactive' AND id > ?",
                                  (last_user,))["n"]

    def gate(self, now: datetime | None = None) -> str | None:
        """Return why we must stay quiet now, or None if a proactive message is allowed."""
        now = now or timeutil.now()
        if not self._s("enabled"):
            return "已关闭"
        paused = self.ctx.store.kv_get("chat.paused_until")
        if paused and now < timeutil.from_db(paused):
            return "暂停中"
        start, end = self._hours()
        if not start <= now.hour < end:
            return "不在时段内"
        last = self.ctx.store.one("SELECT created_at FROM messages ORDER BY id DESC LIMIT 1")
        if last and now - _parse_db_utc(last["created_at"]) < timedelta(minutes=ACTIVE_CONVO_MIN):
            return "刚聊过"
        ender = self.ctx.store.one("SELECT content,created_at FROM messages WHERE role='user' ORDER BY id DESC LIMIT 1")
        if ender and ender["content"].strip() in ("嗯","好的","收到","谢谢","忙","先这样","哦","好") and now - _parse_db_utc(ender["created_at"]) < timedelta(hours=12):
            return "对方已收尾"
        if self.unanswered() >= 2:
            last = self.ctx.store.one("SELECT created_at FROM messages WHERE channel='proactive' ORDER BY id DESC LIMIT 1")
            if last and now - _parse_db_utc(last["created_at"]) < timedelta(days=7):
                return "连续没接话，本周先安静"
        last_notice = self.ctx.store.kv_get("notice.last")
        if last_notice and now - timeutil.from_db(last_notice) < timedelta(minutes=60):
            return "刚收到通知"
        last_p = self.ctx.store.one("SELECT MAX(created_at) t FROM messages WHERE channel='proactive'")["t"]
        if last_p and now - _parse_db_utc(last_p) < timedelta(hours=float(self._s("min_gap_hours"))):
            return "离上次主动聊天太近"
        return None

    def probability(self) -> float:
        start, end = self._hours()
        slots = max(1, (end - start) * 60 // TICK_MIN)
        return min(1.0, float(self._s("daily_target")) / slots) * 0.5 ** min(self.unanswered(), MAX_BACKOFF)

    async def tick(self) -> None:
        why = self.gate()
        if why is None:
            p = self.probability()
            if random.random() >= p:
                why = f"没抽中（概率 {p:.1%}）"
            else:
                r = await self.speak()
                why = "已发送" if r["sent"] else r["reason"]
        self.ctx.store.kv_set("chat.last_tick", {"at": timeutil.to_db(timeutil.now()), "result": why})
        self.ctx.notify.record("chat", why)
        log.info("chat.tick: %s", why)

    async def speak(self) -> dict:
        topics = self.ctx.store.kv_get("chat.topics", [])
        recent = self.ctx.store.all("SELECT role, content FROM messages WHERE created_at>=datetime('now','-3 days') ORDER BY id DESC LIMIT 10")
        convo = "\n".join(f"{'用户' if r['role'] == 'user' else '助手'}：{r['content'][:200]}" for r in reversed(recent))
        out = await self.ctx.llm.chat([
            {"role": "system", "content": "参考语气，不要主动翻旧账。\n" + self.ctx.prompt() + "\n\n" + PROMPT.format(topics="、".join(topics) or "无")},
            {"role": "user", "content": "最近的对话（供参考，别重复）：\n" + (convo or "（无）")},
        ], temperature=0.9, json_mode=True)
        try:
            plan = json.loads(out.get("content") or "{}")
        except ValueError:
            return {"sent": False, "reason": "模型输出无法解析"}
        msg = str(plan.get("message", "")).strip()
        if plan.get("send") is not True or not msg:
            return {"sent": False, "reason": "没有自然的话题"}
        topic = str(plan.get("topic", "")).strip()[:32]
        if not topic or len(msg) > 80 or any(t in topic or topic in t for t in topics if t):
            return {"sent": False, "reason": "话题重复或内容过长"}
        if any(x in msg for x in ("决定了吗", "后来呢", "怎么样了", "买了吗", "还纠结", "进展如何")):
            return {"sent": False, "reason": "避免追问"}
        if not plan.get("care") and any(word in msg for word in ("面试", "答辩", "考试", "手术", "毕业", "后来", "上次", "前几天")):
            return {"sent":False, "reason":"旧话题未标重要依据"}
        if plan.get("care"):
            evidence = str(plan.get("evidence", "")).strip()
            owner = next((r for r in recent if r["role"] == "user" and evidence in r["content"]), None)
            if (not settings.enabled(self.ctx.store, "care") or len(evidence) < 5 or not owner
                    or not any(k in owner["content"] for k in ("重要", "面试", "考试", "答辩", "紧张", "手术", "毕业"))
                    or self.ctx.store.kv_get("chat.care") == owner["content"][:120]):
                return {"sent": False, "reason": "没有新的重要事件依据"}
            self.ctx.store.kv_set("chat.care", owner["content"][:120])
        if not await self.ctx.notify.proactive("chat", msg, topic):
            return {"sent": False, "reason": "重复或未送达"}
        self.ctx.store.execute("INSERT INTO messages(role,content,channel) VALUES('assistant',?,'proactive')", (msg,))
        if topic:
            self.ctx.store.kv_set("chat.topics", (topics + [topic])[-TOPICS_KEPT:])
        return {"sent": True, "message": msg, "topic": topic}

    # --- control -------------------------------------------------------------------
    async def pause_chat(self, hours: float = 24) -> dict:
        until = timeutil.now() + timedelta(hours=hours)
        self.ctx.store.kv_set("chat.paused_until", timeutil.to_db(until))
        return {"paused_until": timeutil.fmt(until)}

    async def resume_chat(self) -> dict:
        self.ctx.store.execute("DELETE FROM kv WHERE key='chat.paused_until'")
        return {"resumed": True}

    def tools(self) -> list[Tool]:
        return [
            Tool("pause_chat", "主人说先别主动找他聊天/想安静一阵时，暂停主动聊天若干小时（默认 24）",
                 {"type": "object", "properties": {"hours": {"type": "number"}}}, self.pause_chat),
            Tool("resume_chat", "恢复主动聊天", {"type": "object", "properties": {}}, self.resume_chat),
        ]

    def jobs(self) -> list[Job]:
        return [Job("chat.tick", f"*/{TICK_MIN} * * * *", self.tick)]

    async def cmd_chat(self, args: str) -> str:
        """/chat — 主动聊天的状态；/chat off 暂停 24 小时；/chat on 恢复"""
        a = args.strip().lower()
        if a == "off":
            return f"好，先不主动找你，到 {(await self.pause_chat())['paused_until']} 再说。"
        if a == "on":
            await self.resume_chat()
            return "好，恢复了。"
        why = self.gate()
        return (f"主动聊天：{'开启' if self._s('enabled') else '关闭'}，时段 {self._s('hours')} 点，每天约 "
                f"{self._s('daily_target')} 次。\n现在：{why or '可以开口'}；连续未回复 {self.unanswered()} 次，"
                f"本时段概率 {self.probability():.1%}。"
                + (f"\n上次检查 {timeutil.fmt(t['at'])}：{t['result']}" if (t := self.ctx.store.kv_get("chat.last_tick")) else ""))

    def commands(self) -> dict[str, Command]:
        return {"chat": self.cmd_chat}


def create() -> ChatSkill:
    return ChatSkill()
