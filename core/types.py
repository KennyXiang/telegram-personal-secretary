"""Stable interfaces shared by core, skills and channels. See DESIGN.md §4."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Awaitable, Callable

if TYPE_CHECKING:
    from core.context import Context

# --- permissions (DESIGN.md §5.1) -------------------------------------------
STORE_OWN = "store.own"
STORE_READ_ALL = "store.read_all"
NOTIFY_OWNER = "notify.owner"
MAIL_READ = "mail.read"
LLM_CALL = "llm.call"
NET_HTTP = "net.http"
ALL_PERMS = {STORE_OWN, STORE_READ_ALL, NOTIFY_OWNER, MAIL_READ, LLM_CALL, NET_HTTP}

# --- notification levels -----------------------------------------------------
INFO = "info"
URGENT = "urgent"


@dataclass
class Message:
    channel: str
    sender_id: str
    text: str
    quote: str = ""
    image: bytes = b""
    voice: bytes = b""


@dataclass
class Tool:
    """A function exposed to the LLM. `handler(**args)` returns a JSON-able value."""
    name: str
    description: str
    parameters: dict  # JSON Schema object
    handler: Callable[..., Awaitable[Any]]
    perms: set[str] = field(default_factory=lambda: {STORE_OWN})

    def schema(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description, "parameters": self.parameters}}


@dataclass
class Job:
    """A recurring task. `cron` is a 5-field cron expression in the owner's time zone."""
    name: str
    cron: str
    func: Callable[[], Awaitable[None]]


# Slash-command handler: receives the text after the command, returns the reply.
Command = Callable[[str], Awaitable[str]]


class Skill:
    name: str = ""
    permissions: set[str] = {STORE_OWN}

    async def setup(self, ctx: "Context") -> None:
        self.ctx = ctx

    def tools(self) -> list[Tool]:
        return []

    def jobs(self) -> list[Job]:
        return []

    def commands(self) -> dict[str, Command]:
        return {}

    def context(self) -> str:
        """Optional text appended to the system prompt on every conversation turn (keep it short)."""
        return ""

    def setting_defaults(self) -> dict:
        """Optional: defaults for this skill's keys in core.settings.SETTINGS (shown in the admin UI)."""
        return {}


class Channel:
    name: str = ""
    bidirectional: bool = False

    async def start(self, on_message: Callable[[Message], Awaitable[None]]) -> None:
        """Run forever, calling on_message for each incoming message. One-way channels return at once."""

    async def send(self, text: str, level: str = INFO) -> None:
        raise NotImplementedError

    async def close(self) -> None:
        pass
