"""Bark iOS push (one-way). Env: BARK_KEY, optional BARK_SERVER (default https://api.day.app)."""
from __future__ import annotations

import os

import httpx

from core.store import Store
from core.types import URGENT, Channel
from core.i18n import L


class Bark(Channel):
    name = "bark"
    bidirectional = False

    def __init__(self, server: str, key: str):
        self.key = key
        self.http = httpx.AsyncClient(base_url=server.rstrip("/"), timeout=15)

    async def send(self, text: str, level: str = URGENT) -> None:
        r = await self.http.post("/push", json={
            "device_key": self.key, "title": L("Assistant", "助手"), "body": text[:1000], "group": "secretary",
            "level": "timeSensitive" if level == URGENT else "active"})
        r.raise_for_status()

    async def close(self) -> None:
        await self.http.aclose()


def create(cfg: dict, store: Store) -> Bark | None:
    key = os.environ.get("BARK_KEY", "")
    return Bark(os.environ.get("BARK_SERVER", "https://api.day.app"), key) if key else None
