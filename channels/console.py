"""Terminal channel for local dry runs (SECRETARY_DRY_RUN=1). Reads stdin, prints replies."""
from __future__ import annotations

import asyncio
import sys
from typing import Awaitable, Callable

from core.store import Store
from core.types import URGENT, Channel, Message
from core.i18n import L


class Console(Channel):
    name = "console"
    bidirectional = True

    async def start(self, on_message: Callable[[Message], Awaitable[None]]) -> None:
        loop = asyncio.get_running_loop()
        while True:
            line = await loop.run_in_executor(None, sys.stdin.readline)
            if not line:  # EOF: stay alive so scheduled jobs keep running
                await asyncio.Event().wait()
            if line.strip():
                await on_message(Message(self.name, "owner", line.strip()))

    async def send(self, text: str, level: str = "info") -> None:
        print(("🔔 " if level == URGENT else "") + L("assistant> ", "助手> ") + text, flush=True)


def create(cfg: dict, store: Store) -> Console:
    return Console()
