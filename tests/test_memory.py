import json
from datetime import timedelta

from core import timeutil
from core.context import Context
from core.events import Events
from skills.mail.imap_client import Account
from skills.mail.skill import MailSkill
from skills.memory import seed
from skills.memory.skill import MemorySkill
from tests.test_core import FakeLLM, env, run  # noqa: F401
from tests.test_mail import mk, triage


def mem_skill(env, llm=None, events=None):
    store, notify, _sink, l = env
    m = MemorySkill()
    run(m.setup(Context(store, notify, llm or l, {}, events or Events())))
    return m


def test_remember_recall_forget(env):
    m = mem_skill(env)
    a = run(m.remember("喜欢阅读数学推导", "study", pinned=True))["remembered"]
    assert "exists" in run(m.remember("喜欢阅读数学推导"))
    run(m.remember("同事只有周一周二有空", "people"))
    assert run(m.recall("同事"))["count"] == 1
    assert run(m.recall("同事 推导"))["count"] == 2
    assert run(m.recall(category="study"))["memories"][0]["id"] == a["id"]
    ids = [run(m.remember(f"x{i}"))["remembered"]["id"] for i in range(4)]
    assert run(m.forget(ids))["needs_confirmation"]
    assert len(run(m.forget(ids, confirm=True))["forgotten"]) == 4


def test_context_includes_pinned_tracks_and_summaries(env):
    store = env[0]
    m = mem_skill(env)
    run(m.remember("称呼用户为小明", "profile", pinned=True))
    run(m.remember("不重要的细节"))
    run(m.track("商店 申诉", ["商店", "support"], "waiting", next_check="2026-12-01"))
    store.execute("INSERT INTO daily_summaries VALUES('2026-11-18','聊了课程安排','x')")
    ctx = m.context()
    assert "称呼用户为小明" in ctx and "不重要的细节" not in ctx and "另有 1 条" in ctx
    assert "商店 申诉（等待中" in ctx and "聊了课程安排" in ctx


def test_track_lifecycle(env):
    m = mem_skill(env)
    t = run(m.track("会员认证", ["membership"], note="材料不足"))["tracking"]
    run(m.update_track(t["id"], note="已联系支持", status="waiting"))
    got = run(m.list_tracks())["tracks"][0]
    assert got["status"] == "waiting" and [n["note"] for n in got["notes"]] == ["材料不足", "已联系支持"]
    run(m.update_track(t["id"], status="closed"))
    assert run(m.list_tracks())["count"] == 0 and run(m.list_tracks(True))["count"] == 1


def test_mail_matches_track_and_is_promoted(env):
    store, notify, sink, _ = env
    events = Events()
    m = mem_skill(env, events=events)
    tid = run(m.track("商店 订单申诉", ["support", "order review"], "waiting"))["tracking"]["id"]
    llm = FakeLLM(store, [triage((0, "fyi", "x")),
                          triage((0, "fyi", "商店 回复了 Order 申诉"), (1, "fyi", "物流更新"))])
    mail = MailSkill()
    run(mail.setup(Context(store, notify, llm, {"accounts": []}, events)))
    mail.accounts = [Account("school", "h", "u", "p")]
    batches = [[mk(1)], [mk(2, "support@example.org", "Re: review"), mk(3, subject="包裹")]]
    mail.fetch = lambda a, uv, last: (1, batches.pop(0))
    run(mail.check())
    run(mail.check())
    assert len(sink.sent) == 2
    assert "重要动态" in sink.sent[0][0] and "物流更新" in sink.sent[0][0]
    assert "🔗 跟进：商店 订单申诉" in sink.sent[1][0]
    notes = run(m.list_tracks())["tracks"][0]["notes"]
    assert notes[-1]["source"] == "mail" and "商店 回复" in notes[-1]["note"]
    assert store.one("SELECT category FROM mails WHERE uid=2")["category"] == "action"


def test_daily_summary(env):
    store = env[0]
    llm = FakeLLM(store, [{"role": "assistant", "content": "聊了健身计划。"}])
    m = mem_skill(env, llm=llm)
    run(m.summarize_day())                         # no messages → no LLM call
    assert llm.seen == []
    store.execute("INSERT INTO messages(role,content) VALUES('user','今天练腿了')")
    run(m.summarize_day())
    assert "今天练腿了" in llm.seen[0][1]["content"]
    assert store.one("SELECT summary FROM daily_summaries")["summary"] == "聊了健身计划。"


def test_seed_is_idempotent(env):
    store = env[0]
    later = (timeutil.now() + timedelta(days=2)).strftime("%Y-%m-%d %H:%M")
    data = {"memories": [{"content": "a", "pinned": True}], "tracks": [{"title": "t", "keywords": ["k"]}],
            "todos": [{"title": "交学费", "remind_at": later}]}
    assert run(seed.run(store, data)) == {"memories": 1, "tracks": 1, "todos": 1, "plan_days": 0, "skipped": 0}
    assert run(seed.run(store, data))["skipped"] == 3
    store.execute("DELETE FROM memories")              # owner deleted it…
    assert run(seed.run(store, data))["memories"] == 0  # …so a re-import must not bring it back


def test_expiry_archive_and_maintenance(env):
    store = env[0]
    m = mem_skill(env)
    a = run(m.remember("这周三期中考", "study", expires="2000-01-01"))["remembered"]["id"]
    b = run(m.remember("喜欢陶艺", pinned=True))["remembered"]["id"]
    run(m.forget([b]))                                  # archived, not deleted
    assert run(m.recall("陶艺"))["count"] == 0 and run(m.recall("陶艺", archived=True))["count"] == 1
    assert "陶艺" not in m.context()
    run(m.update_memory(b, restore=True))
    assert run(m.recall("陶艺"))["count"] == 1
    run(m.maintenance())
    assert store.one("SELECT archive_reason FROM memories WHERE id=?", (a,))["archive_reason"] == "已过失效日期"
    store.execute("UPDATE memories SET archived_at='2000-01-01T00:00:00+00:00' WHERE id=?", (a,))
    run(m.maintenance())
    assert store.one("SELECT id FROM memories WHERE id=?", (a,)) is None   # old archive purged
    run(m.forget([b], permanent=True))
    assert store.one("SELECT id FROM memories WHERE id=?", (b,)) is None


def test_similar_hint(env):
    m = mem_skill(env)
    run(m.remember("同事只有周一周二有空"))
    r = run(m.remember("同事只有周二周一有空可以联系"))
    assert r["similar"] and "update_memory" in r["hint"]
    assert "similar" not in run(m.remember("喜欢阅读散文"))


def test_weekly_review(env):
    store, _n, sink, _ = env
    llm = FakeLLM(store, [{"role": "assistant", "content": json.dumps({
        "merge": [{"ids": [1, 2], "content": "同事只有周五、周六有空"}],
        "archive": [{"id": 3, "reason": "考试已结束"}, {"id": 999}],
        "expire": [{"id": 4, "date": "2027-01-01"}], "unpin": [4]}, ensure_ascii=False)}])
    m = mem_skill(env, llm=llm)
    run(m.remember("同事周五有空"))
    run(m.remember("同事周六有空", pinned=True))
    run(m.remember("本月测验"))
    run(m.remember("在准备读书会", pinned=True))
    done = run(m.review())
    assert done == {"merged": 1, "archived": 1, "expiring": 1, "unpinned": 1}
    active = [x["content"] for x in run(m.recall())["memories"]]
    assert "同事只有周五、周六有空" in active and "同事周五有空" not in active and len(active) == 2
    merged = store.one("SELECT pinned FROM memories WHERE content='同事只有周五、周六有空'")
    assert merged["pinned"] == 1                        # pinned survives the merge
    assert "合并了 1 组" in sink.sent[-1][0] and "归档了 1 条" in sink.sent[-1][0]
