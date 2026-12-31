import json
from datetime import timedelta

from core import settings, timeutil
from core.context import Context
from skills.chat.skill import ChatSkill
from tests.test_core import FakeLLM, env, run  # noqa: F401


def chat_skill(env, script=()):
    store, notify, sink, _ = env
    llm = FakeLLM(store, list(script))
    c = ChatSkill()
    run(c.setup(Context(store, notify, llm, {"hours": "0-24"}, prompt=lambda: "PERSONA")))
    return c, llm, sink


def reply(send, msg="周末有什么想玩的吗", topic="周末"):
    return {"role": "assistant", "content": json.dumps({"send": send, "topic": topic, "message": msg}, ensure_ascii=False)}


def test_gate(env):
    store = env[0]
    c, _, _ = chat_skill(env)
    assert c.gate() is None
    store.execute("INSERT INTO messages(role,content) VALUES('user','hi')")
    assert c.gate() == "刚聊过"
    store.execute("UPDATE messages SET created_at=datetime('now','-2 hours')")
    assert c.gate() is None
    run(c.pause_chat(1))
    assert c.gate() == "暂停中"
    run(c.resume_chat())
    settings.put(store, "chat.hours", "3-4")
    assert c.gate(timeutil.now().replace(hour=10)) == "不在时段内"
    settings.put(store, "chat.enabled", False)
    assert c.gate() == "已关闭"


def test_speak_records_topic_and_backs_off(env):
    store = env[0]
    c, llm, sink = chat_skill(env, [reply(True), reply(False, ""), reply(True, "电影看了吗", "电影")])
    p0 = c.probability()
    r = run(c.speak())
    assert r["sent"] and sink.sent[-1][0] == "周末有什么想玩的吗"
    assert "PERSONA" in llm.seen[0][0]["content"] and "无" in llm.seen[0][0]["content"]
    assert c.unanswered() == 1 and abs(c.probability() - p0 / 2) < 1e-9
    assert c.gate() == "刚聊过"                                     # its own message counts as recent
    store.execute("UPDATE messages SET created_at=datetime('now','-5 hours')")
    assert c.gate() is None
    assert not run(c.speak())["sent"] and len(sink.sent) == 1       # model chose silence
    run(c.speak())
    assert "周末" in llm.seen[2][0]["content"]                       # recent topic passed to avoid repeats
    assert store.kv_get("chat.topics") == ["周末", "电影"]
    store.execute("INSERT INTO messages(role,content) VALUES('user','看了')")
    assert c.unanswered() == 0


def test_min_gap(env):
    store = env[0]
    c, _, _ = chat_skill(env)
    store.execute("INSERT INTO messages(role,content,channel,created_at) VALUES('assistant','x','proactive',"
                  "datetime('now','-1 hours'))")
    assert c.gate() == "离上次主动聊天太近"
    assert "主动聊天" in run(c.cmd_chat("")) and "暂停" not in run(c.cmd_chat("on"))


def test_tick_records_decision(env, monkeypatch):
    store = env[0]
    c, _, sink = chat_skill(env, [reply(False)])
    monkeypatch.setattr("skills.chat.skill.random.random", lambda: 0.99)
    run(c.tick())
    assert "没抽中" in store.kv_get("chat.last_tick")["result"] and "没抽中" in run(c.cmd_chat(""))
    monkeypatch.setattr("skills.chat.skill.random.random", lambda: 0.0)
    run(c.tick())
    assert store.kv_get("chat.last_tick")["result"] == "没有自然的话题" and sink.sent == []
