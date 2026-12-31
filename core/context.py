from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from core.events import Events
from core.llm import LLM
from core.notify import Notifier
from core.store import Store


@dataclass
class Context:
    """What a skill receives in setup(). Skills reach the outside world only through this."""
    store: Store
    notify: Notifier
    llm: LLM
    config: dict[str, Any] = field(default_factory=dict)  # this skill's [skills.<name>] section
    events: Events = field(default_factory=Events)
    prompt: Callable[[], str] = lambda: ""  # the full conversation system prompt (persona, memories…)
