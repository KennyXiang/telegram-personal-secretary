"""Route outgoing messages to channels by level. Only ever talks to the owner."""
from __future__ import annotations

import logging

from core.types import INFO, URGENT, Channel
from core.i18n import L

log = logging.getLogger(__name__)


class Notifier:
    def __init__(self, primary: str, urgent: list[str] | None = None):
        self.primary = primary
        self.urgent = urgent or []
        self.channels: dict[str, Channel] = {}

    def add(self, ch: Channel) -> None:
        self.channels[ch.name] = ch

    store = None

    def record(self, kind, reason):
        if self.store:
            self.store.execute("INSERT INTO decisions(kind,reason) VALUES(?,?)", (kind, reason))

    async def proactive(self, kind, text, key, level=INFO, **kwargs):
        from core import settings, timeutil
        s = self.store
        if s and level != URGENT:
            stamp = "notice." + kind
            if kind != "important" and s.kv_get(stamp) == key:
                self.record(kind, L("Same event already sent", "相同事件已发送"))
                return False
            if kind == "review" and settings.enabled(s, "quiet") and self.batch:
                if kind == "review":
                    s.kv_set("digest.review", text[:800])
                self.record(kind, L("Merged into the morning brief", "合并到早报"))
                return False
        sent = await self(text, level, **kwargs)
        if sent and s:
            s.kv_set("notice." + kind, key)
            s.kv_set("notice.last", timeutil.to_db(timeutil.now()))
        reasons = {"urgent":L("urgent email", "紧急邮件"), "important":L("important, VIP or matches a follow-up", "重要、VIP 或跟进命中"), "evening":L("unreported email", "有尚未汇报的邮件"),
                   "briefing":L("daily deadlines and email summary", "每日截止与邮件汇总"), "chat":L("passed the time and topic checks", "通过时段和话题检查")}
        self.record(kind, L("Sent · ", "已发送 · ") + reasons.get(kind, L("as scheduled", "按计划")) if sent else L("Failed to send", "发送失败"))
        return sent

    batch = False

    async def __call__(self, text: str, level: str = INFO, buttons=None) -> bool:
        targets = [self.primary] + (self.urgent if level == URGENT else [])
        sent = False
        for name in dict.fromkeys(targets):
            ch = self.channels.get(name)
            if not ch:
                continue
            try:
                if buttons and name == "telegram":
                    await ch.send(text, level, buttons=buttons)
                else:
                    await ch.send(text, level)
                sent = True
            except Exception:  # noqa: BLE001 — one channel failing must not block others
                log.exception("send via %s failed", name)
        if not sent:
            # last resort: any other channel
            for ch in self.channels.values():
                if ch.name not in targets:
                    try:
                        await ch.send(text, level)
                        return True
                    except Exception:  # noqa: BLE001
                        log.exception("fallback send via %s failed", ch.name)
            log.error("message could not be delivered")
        return sent
