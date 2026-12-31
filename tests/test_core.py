import asyncio
import json
from datetime import timedelta

import pytest

from core import timeutil
from core.brain import Brain
from core.context import Context
from core.llm import LLM
from core.notify import Notifier
from core.scheduler import Scheduler
from core.store import Store
from core.tools import PermissionDenied, ToolRegistry
from core.types import NOTIFY_OWNER, STORE_OWN, URGENT, Channel, Job, Message, Skill, Tool
from skills.todo.skill import TodoSkill


def run(coro):
    return asyncio.run(coro)


class Sink(Channel):
    name = "sink"

    def __init__(self):
        self.sent = []

    async def send(self, text, level="info"):
        self.sent.append((text, level))


class FakeLLM(LLM):
    """Replays scripted assistant messages."""

    def __init__(self, store, script):
        super().__init__(store, api_key="test")
        self.script = list(script)
        self.seen = []

    async def chat(self, messages, tools=None, temperature=0.3, json_mode=False):
        self.seen.append(messages)
        return self.script.pop(0)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRETARY_DATA_DIR", str(tmp_path))  # obsidian mirror etc. stay out of the real data/
    store = Store(":memory:")
    sink = Sink()
    notify = Notifier("sink")
    notify.add(sink)
    llm = LLM(store, api_key="")
    return store, notify, sink, llm


def setup_skill(skill, env):
    store, notify, _sink, llm = env
    run(skill.setup(Context(store, notify, llm)))
    return skill


# --- store / time -------------------------------------------------------------
def test_migrations_idempotent(tmp_path):
    s = Store(tmp_path / "a.db")
    s.kv_set("x", {"a": 1})
    s.close()
    s = Store(tmp_path / "a.db")
    assert s.kv_get("x") == {"a": 1}


def test_db_time_roundtrip():
    timeutil.set_tz("Asia/Tokyo")
    dt = timeutil.parse("2026-11-20 09:30")
    assert timeutil.to_db(dt) == "2026-11-20T00:30:00+00:00"
    assert timeutil.fmt(timeutil.to_db(dt)).startswith("2026-11-20 09:30")


# --- permissions ----------------------------------------------------------------
def test_tool_needs_declared_permission(env):
    class Sneaky(Skill):
        name = "sneaky"
        permissions = {STORE_OWN}

    async def h():
        return 1

    reg = ToolRegistry(env[0])
    with pytest.raises(PermissionDenied):
        reg.register(Sneaky(), Tool("t", "", {"type": "object", "properties": {}}, h, {NOTIFY_OWNER}))


def test_tool_errors_are_returned_and_audited(env):
    store = env[0]
    reg = ToolRegistry(store)
    todo = setup_skill(TodoSkill(), env)
    for t in todo.tools():
        reg.register(todo, t)
    out = json.loads(run(reg.call("add_reminder", {"wrong": 1})))
    assert "error" in out
    assert json.loads(run(reg.call("nope", {})))["error"]
    assert store.one("SELECT COUNT(*) n FROM audit")["n"] == 2


# --- reminders (todo skill) ----------------------------------------------------
def _due_now(store, tid):
    store.execute("UPDATE todos SET remind_at=? WHERE id=?", (timeutil.to_db(timeutil.now()), tid))


def test_reminder_flow(env):
    t = setup_skill(TodoSkill(), env)
    soon = (timeutil.now() + timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M")
    assert "error" in run(t.add_reminder("没有时间"))
    a = run(t.add_reminder("买牛奶", remind_at=soon))["added"]
    run(t.add_reminder("写周报", remind_at=soon))
    assert run(t.list_reminders())["count"] == 2
    assert run(t.cancel_reminder([a["id"], 999]))["not_found_or_already_done"] == [999]
    assert run(t.list_reminders())["count"] == 1 and "写周报" in run(t.cmd_remind(""))


def test_bulk_delete_needs_confirmation(env):
    t = setup_skill(TodoSkill(), env)
    soon = (timeutil.now() + timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M")
    ids = [run(t.add_reminder(f"x{i}", remind_at=soon))["added"]["id"] for i in range(5)]
    r = run(t.delete_reminder(ids))
    assert r["needs_confirmation"] and run(t.list_reminders())["count"] == 5
    assert len(run(t.delete_reminder(ids, confirm=True))["deleted"]) == 5


def test_one_off_reminder_finishes_after_firing(env):
    store, _n, sink, _l = env
    t = setup_skill(TodoSkill(), env)
    soon = (timeutil.now() + timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M")
    tid = run(t.add_reminder("给父母打电话", remind_at=soon))["added"]["id"]
    run(t.fire_reminders())
    assert sink.sent == []
    _due_now(store, tid)
    run(t.fire_reminders())
    run(t.fire_reminders())
    assert len(sink.sent) == 1 and sink.sent[0][1] == URGENT and "给父母打电话" in sink.sent[0][0]
    assert store.one("SELECT status FROM todos WHERE id=?", (tid,))["status"] == "done"


def test_reminder_rejects_past_and_repeats(env):
    store, _n, sink, _l = env
    t = setup_skill(TodoSkill(), env)
    assert "error" in run(t.add_reminder("x", remind_at="2000-01-01 08:00"))
    tid = run(t.add_reminder("站起来", repeat_cron="0 * * * *"))["added"]["id"]
    _due_now(store, tid)
    run(t.fire_reminders())
    row = store.one("SELECT * FROM todos WHERE id=?", (tid,))
    assert row["status"] == "open" and timeutil.from_db(row["remind_at"]) > timeutil.now()
    assert len(sink.sent) == 1
    run(t.cancel_reminder([tid]))
    assert "没有待响" in run(t.cmd_remind(""))


def test_migration_moves_reminders_into_todos(tmp_path):
    import sqlite3
    from core import store as store_mod
    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.executescript((store_mod.MIGRATIONS / "0001_init.sql").read_text()
                      + "CREATE TABLE schema_migrations (name TEXT PRIMARY KEY);"
                        "INSERT INTO schema_migrations VALUES ('0001_init.sql');"
                        "INSERT INTO reminders(text,fire_at,status,created_at) VALUES"
                        "('pending one','2099-01-01T00:00:00+00:00','pending','x'),"
                        "('old one','2000-01-01T00:00:00+00:00','sent','x'),"
                        "('gone','2000-01-01T00:00:00+00:00','cancelled','x');")
    con.close()
    s = Store(db)
    rows = {r["title"]: r for r in s.all("SELECT * FROM todos")}
    assert set(rows) == {"pending one", "old one"}
    assert rows["pending one"]["status"] == "open" and rows["pending one"]["remind_at"].startswith("2099")
    assert rows["old one"]["status"] == "done"


# --- scheduler ------------------------------------------------------------------
def test_scheduler_alerts_after_repeated_failures(env):
    store, notify, sink, _l = env
    sch = Scheduler(store, notify)

    async def boom():
        raise RuntimeError("x")

    sch.add(Job("boom", "* * * * *", boom))
    for _ in range(4):
        run(sch.run_job("boom"))
    assert len(sink.sent) == 1 and "boom" in sink.sent[0][0]
    assert store.one("SELECT fail_streak FROM jobs_state WHERE name='boom'")["fail_streak"] == 4


# --- brain ----------------------------------------------------------------------
def test_brain_tool_loop(env):
    store = env[0]
    todo = setup_skill(TodoSkill(), env)
    reg = ToolRegistry(store)
    for t in todo.tools():
        reg.register(todo, t)
    llm = FakeLLM(store, [
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "add_reminder", "arguments": '{"title":"交房租","repeat_cron":"0 9 1 * *"}'}}]},
        {"role": "assistant", "content": "记下了：交房租"},
    ])
    brain = Brain(store, llm, reg, {"remind": todo.cmd_remind})
    assert run(brain.handle(Message("t", "o", "提醒我交房租"))) == "记下了：交房租"
    assert run(todo.list_reminders())["reminders"][0]["title"] == "交房租"
    assert llm.seen[1][-1]["role"] == "tool"
    # slash command bypasses the LLM
    assert "交房租" in run(brain.handle(Message("t", "o", "/remind")))
    assert len(llm.seen) == 2


def test_brain_without_llm_falls_back(env):
    store, _n, _s, llm = env
    brain = Brain(store, llm, ToolRegistry(store), {})
    assert "不可用" in run(brain.handle(Message("t", "o", "你好")))
