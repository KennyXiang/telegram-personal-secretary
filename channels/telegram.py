"""Telegram Bot API via long polling (no public port needed). Only the owner can talk to the bot.

Env: TELEGRAM_BOT_TOKEN (from @BotFather), TELEGRAM_OWNER_ID (numeric user id).
If TELEGRAM_OWNER_ID is empty the bot runs in setup mode: it replies to anyone with their
user id and does nothing else, so the owner can find their id.
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Awaitable, Callable

import httpx

from channels.presentation import chunks, entities, reaction
from core.store import Store
from core import settings
from core.types import INFO, Channel, Message
from core.i18n import L

log = logging.getLogger(__name__)
MAX_LEN = 4000
POLL_TIMEOUT = 50


class Telegram(Channel):
    name = "telegram"
    bidirectional = True

    def __init__(self, token: str, owner_id: str, store: Store):
        self.token = token
        self.owner_id = owner_id
        self.store = store
        self.voice_ready = bool(os.environ.get("ASR_API_KEY"))
        self.http = httpx.AsyncClient(base_url=f"https://api.telegram.org/bot{token}",
                                      timeout=POLL_TIMEOUT + 15)

    async def _api(self, method: str, **params) -> dict | list:
        r = await self.http.post(f"/{method}", json=params)
        data = r.json()
        if not data.get("ok"):
            raise RuntimeError(f"telegram {method}: {data.get('error_code')} {data.get('description')}")
        return data["result"]

    async def start(self, on_message: Callable[[Message], Awaitable[None]]) -> None:
        me = await self._api("getMe")
        log.info("telegram bot @%s ready%s", me.get("username"), "" if self.owner_id else " (setup mode)")
        offset = self.store.kv_get("telegram.offset", 0)
        backoff = 1
        while True:
            try:
                updates = await self._api("getUpdates", offset=offset, timeout=POLL_TIMEOUT,
                                          allowed_updates=["message", "callback_query"])
                backoff = 1
            except (httpx.HTTPError, RuntimeError, ValueError) as e:
                log.warning("telegram poll failed: %s", e)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 300)
                continue
            for u in updates:
                offset = u["update_id"] + 1
                self.store.kv_set("telegram.offset", offset)
                if cb := u.get("callback_query"):
                    try:
                        await self.callback(cb, on_message)
                    except Exception:
                        log.warning("callback failed")
                    continue
                m = u.get("message") or {}
                sender = str((m.get("from") or {}).get("id", ""))
                chat = (m.get("chat") or {}).get("id")
                if not self.owner_id:
                    await self._api("sendMessage", chat_id=chat,
                                    text=L(f"Your Telegram user id is {sender}\nPut it in TELEGRAM_OWNER_ID in .env and restart the assistant.", f"你的 Telegram user id 是 {sender}\n把它填进 .env 的 TELEGRAM_OWNER_ID 后重启助手。"))
                    continue
                if sender != self.owner_id or m.get("chat", {}).get("type") != "private":
                    log.warning("ignored message from non-owner %s", sender)
                    continue
                try:
                    await self.receive(m, sender, on_message)
                except Exception:  # noqa: BLE001 — keep polling no matter what
                    log.exception("handling message failed")
                    await self.send(L("Something went wrong with that message. See the log for details.", "处理消息时出错了，详情见日志。"))

    async def callback(self, cb, on_message):
        chat = cb.get("message", {}).get("chat", {})
        if (not self.owner_id or str(cb["from"]["id"]) != self.owner_id or chat.get("type") != "private"
                or str(chat.get("id")) != self.owner_id):
            return
        data = cb.get("data", "")
        if not data.startswith("act:"):
            return
        try:
            await self._api("answerCallbackQuery", callback_query_id=cb["id"])
        except Exception:
            pass
        token = data[4:]
        command = "/cancel " if token.startswith("-") else "/confirm "
        await on_message(Message(self.name, self.owner_id, command + token.lstrip("-")))

    async def media(self, file):
        limit = 1048576
        if file.get("file_size", 0) > limit:
            return b""
        remote = await self._api("getFile", file_id=file["file_id"])
        if remote.get("file_size", 0) > limit:
            return b""
        buf = bytearray()
        try:
            async with self.http.stream("GET", f"https://api.telegram.org/file/bot{self.token}/{remote['file_path']}") as r:
                r.raise_for_status()
                async for chunk in r.aiter_bytes(32768):
                    if len(buf) + len(chunk) > limit:
                        return b""
                    buf.extend(chunk)
        except httpx.HTTPError:
            return b""
        return bytes(buf)

    async def receive(self, m, sender, on_message):
        text = m.get("text") or m.get("caption") or ""
        ref = m.get("reply_to_message") or {}
        quote = ref.get("text") or ref.get("caption") or ""
        if ref.get("sticker") and text.strip() in ("send this sticker", "发这个表情", "发这张贴纸", "/sticker"):
            try:
                await self._api("sendSticker", chat_id=self.owner_id, sticker=ref["sticker"]["file_id"])
            except (RuntimeError, httpx.HTTPError):
                await self.send(ref["sticker"].get("emoji") or "😊")
            return
        if ref.get("sticker"):
            quote = L("Sticker ", "贴纸 ") + (ref["sticker"].get("emoji") or "")
        msg = Message(self.name, sender, text, quote)
        if m.get("photo") and settings.enabled(self.store, "photos"):
            choices = [p for p in m["photo"] if p.get("file_size", 0) <= 1048576]
            if choices:
                msg.image = await self.media(choices[-1])
            if not msg.image:
                return await self.send(L("The image is too large or could not be downloaded. Please send a smaller one.", "图片太大或下载失败，请发小一点的照片。"))
        elif m.get("voice"):
            if not settings.enabled(self.store, "voice") or not self.voice_ready:
                return await self.send(L("Voice transcription is not set up. Please send text.", "没接通语音转写，请先发文字。"))
            if m["voice"].get("duration", 61) > 60:
                return await self.send(L("Please keep voice messages under one minute.", "语音请控制在一分钟内。"))
            msg.voice = await self.media(m["voice"])
            if not msg.voice:
                return await self.send(L("The recording is too large or could not be downloaded.", "语音过大或下载失败。"))
        elif m.get("sticker"):
            emoji = m["sticker"].get("emoji") or "😊"
            if not settings.enabled(self.store, "reactions"):
                return await on_message(Message(self.name, sender, L("Sent a sticker ", "发了一张贴纸 ") + emoji, quote))
            return await self.react(m, reaction(emoji) or "❤", emoji)
        elif not text:
            return await self.send(L("Please send text, a sticker or a photo.", "请发文字、贴纸或照片。"))
        elif not quote and len(text) <= 48 and settings.enabled(self.store, "reactions") and (emoji := reaction(text)):
            return await self.react(m, emoji, text)
        asyncio.create_task(self._typing())
        await on_message(msg)

    async def react(self, message, emoji, text):
        try:
            await self._api("setMessageReaction", chat_id=self.owner_id, message_id=message["message_id"],
                            reaction=[{"type":"emoji","emoji":emoji}])
        except (RuntimeError, httpx.HTTPError):
            log.info("Telegram reaction unavailable, sending emoji")
            await self.send(emoji)
        self.store.execute("INSERT INTO messages(role,content,channel) VALUES('user',?,'telegram')", (text,))

    async def _typing(self) -> None:
        try:
            await self._api("sendChatAction", chat_id=self.owner_id, action="typing")
        except Exception:  # noqa: BLE001 — cosmetic only
            pass

    async def send(self, text: str, level: str = INFO, buttons=None) -> None:
        if not self.owner_id:
            log.warning("TELEGRAM_OWNER_ID not set; dropping message")
            return
        pieces = list(chunks(text, MAX_LEN))
        preview = text.startswith(("Please confirm · ", "待确认"))
        style = settings.enabled(self.store, "style") and not preview
        for i, piece in enumerate(pieces):
            opts = {"chat_id": self.owner_id, "text": piece, "link_preview_options": {"is_disabled":True}}
            rich = entities(piece) if style else []
            if buttons and i == len(pieces)-1 and settings.enabled(self.store, "buttons"):
                keys = [{"text": label, "callback_data": "act:" + token} for label, token in buttons]
                opts["reply_markup"] = {"inline_keyboard": [keys[j:j+2] for j in range(0, len(keys), 2)]}
            if rich:
                try:
                    await self._api("sendMessage", entities=rich, **opts)
                    continue
                except RuntimeError as e:
                    if "400" not in str(e):
                        raise
                    log.info("Telegram rejected styled text, using plain text")
            await self._api("sendMessage", **opts)

    async def close(self) -> None:
        await self.http.aclose()


def create(cfg: dict, store: Store) -> Telegram | None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    return Telegram(token, os.environ.get("TELEGRAM_OWNER_ID", "").strip(), store) if token else None
