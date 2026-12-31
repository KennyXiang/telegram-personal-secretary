from pathlib import Path

import pytest

from core import timeutil
from skills.obsidian import vault
from skills.obsidian.skill import ObsidianSkill
from tests.test_core import env, run, setup_skill  # noqa: F401

TEMPLATE = """<%*
const day = moment(tp.file.title, "YYYY-MM-DD", true);
%>

## 计划

```tasks
not done
(due on <% tp.file.title %>)
```

## 日记


## 待办

<!-- 输入 - [ ] 内容 -->


## 回顾
"""


NAV = "[[Daily/{prev}|前一天]] · [[Daily/{next}|后一天]]"


@pytest.fixture(autouse=True)
def default_layout():
    vault.configure({})
    yield
    vault.configure({})


def make_vault(root: Path) -> Path:
    (root / "Templates").mkdir(parents=True)
    (root / "Templates/Daily.md").write_text(TEMPLATE)
    (root / "Daily").mkdir()
    (root / "Daily/2026-11-17.md").write_text(
        "## 日记\n\n我自己写的。\n\n## 待办\n\n- [ ] 寄文件 📅 2026-11-18\n- [x] 买菜 ✅ 2026-11-16\n\n## 回顾\n")
    (root / "Daily/2026-08-01.md").write_text("旧格式日记\n- [ ] 老任务\n")
    (root / ".obsidian").mkdir()
    (root / ".obsidian/x.md").write_text("- [ ] 隐藏")
    return root


def test_parse_skips_code_templates_and_hidden(tmp_path):
    root = make_vault(tmp_path)
    ts = {t["text"]: t for t in vault.scan_tasks(root)}
    assert set(ts) == {"寄文件", "买菜", "老任务"}
    assert ts["寄文件"]["due"] == "2026-11-18" and ts["买菜"]["status"] == "done" and ts["买菜"]["done"] == "2026-11-16"


def test_apply_add_task_creates_daily_from_template(tmp_path):
    vault.configure({"nav": NAV})
    root = make_vault(tmp_path)
    vault.apply(root, {"op": "add_task", "date": "2026-11-20", "text": "交报告\n第二行", "due": "2026-11-25"})
    vault.apply(root, {"op": "add_task", "date": "2026-11-20", "text": "读书"})
    s = (root / "Daily/2026-11-20.md").read_text()
    assert "[[Daily/2026-11-19|前一天]]" in s and "<%" not in s and "due on 2026-11-20" in s
    assert "<!-- 输入 - [ ] 内容 -->\n- [ ] 由助手代写：交报告 第二行 📅 2026-11-25\n- [ ] 由助手代写：读书\n\n\n## 回顾" in s


def test_apply_diary_and_complete_never_touch_owner_text(tmp_path):
    root = make_vault(tmp_path)
    before = (root / "Daily/2026-11-17.md").read_text()
    vault.apply(root, {"op": "append_diary", "date": "2026-11-17", "text": "今天下雨。"})
    raw = next(t["raw"] for t in vault.scan_tasks(root) if t["text"] == "寄文件")
    vault.apply(root, {"op": "complete_task", "path": "Daily/2026-11-17.md", "raw": raw, "done": "2026-11-19"})
    after = (root / "Daily/2026-11-17.md").read_text()
    assert "我自己写的。\n\n由助手代写\n\n今天下雨。\n\n## 待办" in after
    assert "- [x] 寄文件 📅 2026-11-18 ✅ 2026-11-19" in after
    assert after.replace("\n由助手代写\n\n今天下雨。\n", "").replace("- [x] 寄文件 📅 2026-11-18 ✅ 2026-11-19",
                                                                   "- [ ] 寄文件 📅 2026-11-18") == before
    with pytest.raises(vault.OpError):  # already checked → refuses rather than guessing
        vault.apply(root, {"op": "complete_task", "path": "Daily/2026-11-17.md", "raw": raw, "done": "2026-11-19"})
    vault.apply(root, {"op": "add_task", "date": "2026-08-01", "text": "补"})  # old format: section appended
    assert (root / "Daily/2026-08-01.md").read_text().endswith("- [ ] 老任务\n\n## 待办\n\n- [ ] 由助手代写：补\n")


@pytest.mark.parametrize("op", [
    {"op": "complete_task", "path": "../x.md", "raw": "- [ ] a"},
    {"op": "complete_task", "path": "Templates/Example.md", "raw": "- [ ] a"},
    {"op": "complete_task", "path": ".obsidian/x.md", "raw": "- [ ] 隐藏"},
    {"op": "add_task", "date": "../../etc", "text": "x"},
    {"op": "rm", "path": "Daily/2026-11-17.md"},
])
def test_apply_rejects_unsafe_ops(tmp_path, op):
    root = make_vault(tmp_path)
    with pytest.raises(vault.OpError):
        vault.apply(root, op)


def test_skill_writes_vault_directly(env, monkeypatch, tmp_path):
    monkeypatch.setenv("SECRETARY_VAULT_DIR", str(tmp_path / "live"))
    o = setup_skill(ObsidianSkill(), env)
    assert o.vault == tmp_path / "live"
    make_vault(o.vault)
    assert "冲突" not in o.sync_note()
    assert run(o.add_task("交报告", due="2026-11-25"))["added"]["text"] == "交报告"
    today = timeutil.now().date().isoformat()
    assert "- [ ] 由助手代写：交报告 📅 2026-11-25" in (o.vault / f"Daily/{today}.md").read_text()
    tid = next(t["id"] for t in run(o.list_tasks())["tasks"] if t["text"] == "寄文件")
    assert run(o.complete_task([tid, "zzzzz"])) == {"done": ["寄文件"], "not_found": ["zzzzz"], "sync": o.sync_note()}
    assert run(o.complete_task([tid]))["not_found"] == [tid]  # already checked off
    assert {t["text"] for t in run(o.list_tasks())["tasks"]} == {"由助手代写：交报告", "老任务"}
    assert "交报告" in run(o.cmd_todo("")) and "已写入" in run(o.cmd_todo("买牛奶"))
    assert "written" in run(o.write_diary("今天下雨。", day="2026-11-17"))
    assert "error" in run(o.write_diary("  "))
    assert "error" in run(o.read_note("../../etc/passwd.md"))
    assert not list(o.vault.rglob("*.tmp"))  # atomic writes leave no temp files behind


def test_conflict_copies_are_not_read_or_written(tmp_path):
    root = make_vault(tmp_path)
    (root / "Daily/2026-11-17.sync-conflict-20261127-101010-ABCDEFG.md").write_text("- [ ] 寄文件 📅 2026-11-18\n")
    assert [t["text"] for t in vault.scan_tasks(root)].count("寄文件") == 1
    assert vault.conflict_files(root) == ["Daily/2026-11-17.sync-conflict-20261127-101010-ABCDEFG.md"]
    with pytest.raises(vault.OpError):
        vault.apply(root, {"op": "complete_task", "path": "Daily/2026-11-17.sync-conflict-20261127-101010-ABCDEFG.md",
                           "raw": "- [ ] 寄文件 📅 2026-11-18"})


def test_diary_samples_only_owner_prose(tmp_path):
    root = make_vault(tmp_path)
    vault.apply(root, {"op": "append_diary", "date": "2026-11-17", "text": "这是助手写的一段话，不能当成风格样本。" * 3})
    (root / "Daily/2026-11-18.md").write_text("[[Daily/x|前一天]]\n\n## 日记\n\n" + "今天去了趟超市，买了点水果，挺累的但还行。" * 3)
    s = vault.diary_samples(root)
    assert [x["date"] for x in s] == ["2026-11-18"]
    assert "超市" in s[0]["text"] and "前一天" not in s[0]["text"]
    assert "助手写的" not in vault.own_writing((root / "Daily/2026-11-17.md").read_text())
    vault.configure({"other_headings": ["回顾"]})
    old = "日记\n*由助手代写*\n助手写的段落\n回顾\n我自己的复盘"
    assert vault.own_writing(old) == "我自己的复盘"


def test_custom_layout_is_shared_by_skills(env, tmp_path):
    from core.context import Context
    from skills.life.skill import Life
    store, notify, _, llm = env
    root = tmp_path / "custom"
    o = ObsidianSkill()
    run(o.setup(Context(store, notify, llm, {
        "vault_dir": str(root), "daily_dir": "Journal", "skip_dirs": ["Private"],
        "tasks_heading": "# Tasks", "diary_heading": "# Log"})))
    run(o.write_diary("第一段", day="2026-11-17"))
    run(o.add_task("寄文件"))
    assert (root / "Journal/2026-11-17.md").read_text().startswith("# Log\n\n由助手代写\n\n第一段\n\n")
    run(setup_skill(Life(), env).capture("灵感", "新想法"))
    today = (root / f"Journal/{timeutil.now().date()}.md").read_text()
    assert "新想法" in today and "- [ ] 由助手代写：寄文件" in today
    assert "error" in run(o.read_note("Private/x.md"))
    run(ObsidianSkill().setup(Context(store, notify, llm)))  # back to the default vault
