"""English is the default; nothing Chinese may show up in it, and switching works at any time."""
import asyncio
import json
import re

import pytest

from core import i18n, settings, timeutil
from core.admin import page
from core.app import App
from core.types import Message
from skills.life.skill import Life
from skills.memory.skill import MemorySkill
from skills.mail.skill import TRIAGE_PROMPT
from skills.chat.skill import PROMPT
from skills.memory.skill import REVIEW_PROMPT, SUMMARY_PROMPT
from skills.obsidian.skill import ObsidianSkill
from skills.briefing.skill import BriefingSkill
from skills.obsidian import vault
from channels.presentation import entities, reaction
from tests.test_core import FakeLLM, env, run, setup_skill  # noqa: F401
from tests.test_mail import mk, setup_mail, triage

CJK = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uff00-\uff5e]")
ALL_SKILLS = ["todo", "obsidian", "memory", "mail", "briefing", "chat", "life"]


@pytest.fixture(autouse=True)
def english(chinese):
    i18n.set_language("en")


def english_only(text):
    # /language itself names 中文, and the settings page offers it
    found = CJK.findall(text.replace("中文", ""))
    assert not found, (found[:10], text[max(0, CJK.search(text.replace("中文", "")).start() - 60):][:160])


def test_default_app_is_english_and_switches(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRETARY_DATA_DIR", str(tmp_path))

    async def main():
        app = App({"skills": {"enabled": ALL_SKILLS}}, dry_run=True)
        await app.setup()

        async def say(text):
            return await app.brain.handle(Message("telegram", "7", text))
        for cmd in app.commands:
            if cmd != "language":
                english_only(await say("/" + cmd))
        english_only(json.dumps(app.tools.schemas(), ensure_ascii=False))
        english_only(app.brain.system_prompt())
        for key in settings.SETTINGS:
            if key != "language":
                english_only(settings.label(key) + settings.help_text(key))
        assert "English" in await say("/language")
        assert "中文" in await say("/language zh")
        assert "待办" in json.dumps(app.tools.schemas(), ensure_ascii=False) and "使用简体中文" in app.brain.system_prompt()
        app.store.close()
        again = App({"skills": {"enabled": ["todo"]}}, dry_run=True)  # the choice survives a restart
        assert i18n.language() == "zh"
        again.switch_language(None)
        assert i18n.language() == "en"
        again.store.close()
        await app.llm.close()
        await again.llm.close()
    asyncio.run(main())


def test_dashboard_page():
    en = page()
    english_only(en.replace("周.", "").replace("[,，]", ""))
    assert "⟦" not in en and "¦" not in en and "Follow-ups" in en
    i18n.set_language("zh")
    assert "跟进事项" in page() and "⟦" not in page()


def test_prompts():
    for p in (TRIAGE_PROMPT(), PROMPT().format(topics="x"), SUMMARY_PROMPT(), REVIEW_PROMPT().format(today="t", budget=1)):
        english_only(p)


def test_notes_work_across_a_switch(env):
    o = setup_skill(ObsidianSkill(), env)
    life = setup_skill(Life(), env)
    run(o.add_task("buy milk"))
    run(life.capture("wish", "see the ocean"))
    note = next((o.vault / vault.DAILY).glob("*.md"))
    assert "- [ ] Added by assistant: buy milk" in note.read_text() and "## Tasks" in note.read_text()
    assert "#assistant/wish see the ocean" in note.read_text()
    i18n.set_language("zh")
    run(o.add_task("寄信"))
    run(life.capture("愿望", "学琴"))
    text = note.read_text()
    assert "## 待办" not in text and "- [ ] 由助手代写：寄信" in text
    out = run(life.notes("愿望"))
    assert "see the ocean" in out and "学琴" in out


def test_brief_mail_and_followups(env):
    store, notify, sink, _ = env
    notify.store = store
    m = setup_skill(MemorySkill(), env)
    run(m.track("Book refund", ["ref-128"], kind="refund", next_check="2020-01-01"))
    run(m.track("Passport", kind="document", deadline=str(timeutil.now().date())))
    store.kv_set("mail.gmail", {"last_uid": 1, "uidvalidity": 7})
    mail, _, _, _ = setup_mail(env, [triage((0, "urgent", "Interview moved to 9:00 tomorrow"), (1, "action", "Rent payment is due Friday"))],
                               [[mk(2, subject="Interview"), mk(3, subject="Rent")]])
    run(mail.check())
    b = setup_skill(BriefingSkill(), env)
    run(b.send_brief())
    texts = [t for t, _ in sink.sent] + [b.compose(), run(m.cmd_track("")), run(mail.cmd_mail(""))]
    for t in texts:
        english_only(t)
    assert any("Check the original payment method" in t for t in texts) and any("🔴 Urgent" in t for t in texts)


def test_old_kinds_are_converted():
    from core.store import MIGRATIONS, Store
    s = Store()
    s.execute("INSERT INTO tracks(title,created_at,updated_at,kind) VALUES('x','x','x','物流')")
    s.db.executescript((MIGRATIONS / "0009_track_kinds.sql").read_text(encoding="utf-8"))
    assert s.one("SELECT kind FROM tracks")["kind"] == "delivery"


def test_english_chat_details(env):
    from core.brain import ASKS_ABILITIES, REFUSES_TASK
    assert ASKS_ABILITIES.search("What can you do?") and not ASKS_ABILITIES.search("what a day")
    assert REFUSES_TASK.search("don't add a task for this") and not REFUSES_TASK.search("add a task")
    assert reaction("Thanks!") == "❤" and reaction("ok") == "👍" and reaction("thanks, check my email") is None
    kinds = [e["type"] for e in entities("📌 Do first\n• Refund: check order\n• 10:30 meeting")]
    assert kinds == ["bold", "bold"]
    m = setup_skill(MemorySkill(), env)
    run(m.remember("Prefers trains over flights for travel"))
    assert "similar" not in run(m.remember("Works at a bakery in the morning"))
    assert "similar" in run(m.remember("Prefers trains for travel"))
