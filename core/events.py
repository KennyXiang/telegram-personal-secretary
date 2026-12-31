"""Tiny in-process event bus so skills can cooperate without importing each other (DESIGN.md D11).

    ctx.events.on("mail.new", handler)          # handler(payload) -> any
    results = await ctx.events.emit("mail.new", payload)   # list of handler return values

A failing handler is logged and skipped; it never breaks the emitter.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from typing import Any, Awaitable, Callable

log = logging.getLogger(__name__)
Handler = Callable[[Any], Awaitable[Any]]


class Events:
    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = defaultdict(list)

    def on(self, name: str, handler: Handler) -> None:
        self._handlers[name].append(handler)

    async def emit(self, name: str, payload: Any) -> list[Any]:
        out = []
        for h in self._handlers.get(name, []):
            try:
                out.append(await h(payload))
            except Exception:  # noqa: BLE001
                log.exception("event handler for %s failed", name)
        return out
