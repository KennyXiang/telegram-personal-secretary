import json
from datetime import timedelta
from email.message import EmailMessage

from core import timeutil
from core.context import Context
from core.types import INFO, URGENT
from skills.briefing.skill import BriefingSkill
from skills.mail.imap_client import RawMail, parse
from skills.mail.skill import MailSkill
from skills.todo.skill import TodoSkill
from tests.test_core import FakeLLM, env, run, setup_skill  # noqa: F401 — env is a fixture


def raw(frm, subject, body, html=False, bulk=False):
    m = EmailMessage()
    m["From"], m["Subject"], m["Date"] = frm, subject, "Thu, 19 Nov 2026 10:00:00 -0800"
    if bulk:
        m["List-Unsubscribe"] = "<mailto:x@y>"
    m.set_content(body, subtype="html" if html else "plain")
    return m.as_bytes()


def test_parse_plain_and_html():
    m = parse(5, raw("Boss <Boss@Corp.com>", "周报", "<p>请&amp;今天<b>交</b></p><script>x()</script>", html=True))
    assert m.from_addr == "boss@corp.com" and m.snippet == "请&今天 交" and not m.bulk
    assert parse(6, raw("a@b.c", "sale", "50% off", bulk=True)).bulk


def mk(uid, frm="a@x.com", subject="hi", bulk=False):
    return RawMail(uid, "", frm, subject, timeutil.now(), "body", bulk)


def setup_mail(env, script, batches, cfg=None):
    store, notify, sink, _ = env
    llm = FakeLLM(store, script)
    m = MailSkill()
    run(m.setup(Context(store, notify, llm, {
        "accounts": [{"name": "gmail", "host": "h", "user_env": "T_U", "pass_env": "T_P"}],
        "vip_senders": ["boss@corp.com"], **(cfg or {})})))
    from skills.mail.imap_client import Account
    m.accounts = [Account("gmail", "h", "u", "p")]
    calls = []

    def fake_fetch(acct, uv, last):
        calls.append((uv, last))
        return 7, batches.pop(0)
    m.fetch = fake_fetch
    return m, llm, sink, calls


def triage(*items):
    return {"role": "assistant", "content": json.dumps({"items": [
        {"i": i, "category": c, "summary": s} for i, c, s in items]}, ensure_ascii=False)}


def test_mail_pipeline(env):
    store = env[0]
    m, llm, sink, calls = setup_mail(env, [
        triage((0, "fyi", "老板发来周报模板")),
        triage((0, "urgent", "面试改到明天 9 点，需确认"), (1, "action", "房东问续租"), (2, "fyi", "快递已签收")),
    ], [
        [mk(1, "boss@corp.com", "模板"), mk(2, "shop@x.com", "大促", bulk=True)],
        [mk(3, subject="面试时间变更"), mk(4, subject="续租"), mk(5, subject="快递")],
    ])
    run(m.check())                      # first run: backfill quietly
    assert sink.sent == [] and calls[0] == (None, None)
    rows = {r["uid"]: r for r in store.all("SELECT * FROM mails")}
    assert rows[1]["category"] == "action"          # VIP can't be fyi
    assert rows[2]["category"] == "ignore"          # bulk never reaches the LLM
    assert "大促" not in json.dumps(llm.seen[0], ensure_ascii=False)
    assert llm.seen[0][0]["role"] == "system" and "不可信" in llm.seen[0][0]["content"]
    run(m.check())                      # second run: pushes
    assert calls[1] == (7, 2)
    assert sink.sent[0][1] == URGENT and "面试" in sink.sent[0][0]
    assert len(sink.sent) == 3
    assert sink.sent[1][1] == INFO and "快递已签收" in sink.sent[1][0] and "重要动态" in sink.sent[1][0]
    assert "续租" in sink.sent[2][0] and "快递已签收" not in sink.sent[2][0]
    d = run(m.mail_digest())
    assert d["ignored_count"] == 1 and d["mails"][0]["category"] == "urgent"
    assert run(m.mail_search("房东"))["count"] == 1


def test_llm_failure_does_not_advance_cursor(env):
    store = env[0]
    m, _llm, _s, calls = setup_mail(env, [], [[mk(1)], [mk(1)]])
    try:
        run(m.check())
    except Exception:
        pass
    assert store.one("SELECT COUNT(*) n FROM mails")["n"] == 0
    assert store.kv_get("mail.gmail") is None


def test_briefing(env, tmp_path):
    store = env[0]
    t = setup_skill(TodoSkill(), env)
    today = timeutil.now().date().isoformat()
    later = (timeutil.now() + timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M")
    run(t.add_reminder("开会", remind_at=later))
    daily = tmp_path / "obsidian" / "vault" / "Daily"
    daily.mkdir(parents=True)
    (daily / "2000-01-01.md").write_text(f"- [ ] 交报销 📅 2000-01-01\n- [ ] 交作业 📅 {today}\n- [ ] 读书\n- [x] 旧的 ✅ 2000-01-01\n")
    b = setup_skill(BriefingSkill(), env)
    text = b.compose()
    assert "逾期" in text and "交报销" in text and "交作业" in text and "另有 1 条" in text and "旧的" not in text
    if timeutil.parse(later).date() == timeutil.now().date():
        assert "开会" in text
    assert "冲突" not in text
    assert "邮件" in text and "没有需要处理的邮件" in text
