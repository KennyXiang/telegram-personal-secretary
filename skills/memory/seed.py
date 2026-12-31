"""Import a seed file of memories / tracks / reminders. Safe to re-run: anything imported before
(recorded in kv "seed.imported") is skipped, even if the owner has since edited or deleted it.

    python -m skills.memory.seed /data/seed.json          # in the container
    SECRETARY_DATA_DIR=./data python -m skills.memory.seed private/seed.json   # locally

Seed format: {"memories": [{"content", "category", "pinned"}],
              "tracks":   [{"title", "keywords", "status", "next_check", "note"}],
              "todos":    [{"title", "remind_at", "note"}]}
Keep the seed file out of git (it holds personal data).
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tomllib
from pathlib import Path

from core import timeutil
from core.context import Context
from core.llm import LLM
from core.notify import Notifier
from core.store import Store
from skills.memory.skill import MemorySkill
from skills.todo.skill import TodoSkill


async def run(store: Store, seed: dict) -> dict:
    ctx = Context(store, Notifier("none"), LLM(store, ""))
    mem, todo = MemorySkill(), TodoSkill()
    await mem.setup(ctx)
    await todo.setup(ctx)
    n = {"memories": 0, "tracks": 0, "todos": 0, "skipped": 0}
    done = set(store.kv_get("seed.imported", []))

    def first_time(key: str) -> bool:
        if key in done:
            n["skipped"] += 1
            return False
        done.add(key)
        return True

    for m in seed.get("memories", []):
        if not first_time("m:" + m["content"]):
            continue
        r = await mem.remember(m["content"], m.get("category", "other"), m.get("pinned", False))
        n["memories" if "remembered" in r else "skipped"] += 1
    for t in seed.get("tracks", []):
        if not first_time("t:" + t["title"]):
            continue
        if store.one("SELECT id FROM tracks WHERE title=?", (t["title"],)):
            n["skipped"] += 1
            continue
        await mem.track(t["title"], t.get("keywords"), t.get("status", "open"), t.get("next_check"), t.get("note"))
        n["tracks"] += 1
    for t in seed.get("todos", []):
        if not first_time("d:" + t["title"]):
            continue
        if store.one("SELECT id FROM todos WHERE title=?", (t["title"],)):
            n["skipped"] += 1
            continue
        # todos now live in Obsidian; only timed reminders are seeded here
        r = await todo.add_reminder(t["title"], t.get("remind_at"), note=t.get("note")) if t.get("remind_at") else {}
        n["todos" if "added" in r else "skipped"] += 1
    store.kv_set("seed.imported", sorted(done))
    return n


def main() -> None:
    cfg_path = Path(os.environ.get("SECRETARY_CONFIG", "config.example.toml"))
    timeutil.set_tz(tomllib.load(open(cfg_path, "rb")).get("app", {}).get("tz", "UTC"))
    data = Path(os.environ.get("SECRETARY_DATA_DIR", "data"))
    store = Store(data / "secretary.db")
    print(asyncio.run(run(store, json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))))


if __name__ == "__main__":
    main()
