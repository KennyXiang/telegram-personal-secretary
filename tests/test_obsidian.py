from pathlib import Path

import pytest

from core import timeutil
from skills.obsidian import vault
from skills.obsidian.skill import ObsidianSkill
from tests.test_core import env, run, setup_skill  # noqa: F401

TEMPLATE = """<%*
const day = moment(tp.file.title, "YYYY-MM-DD", true);
%>

## 今日安排

```tasks
not done
(due on <% tp.file.title %>)
```

## 今日记录


## 今日新增待办

<!-- 输入 - [ ] 内容 -->


## 今日复盘
"""


def make_vault(root: Path) -> Path:
    (root / "Templates").mkdir(parents=True)
    (root / "Templates/Daily.md").write_text(TEMPLATE)
    (root / "Daily").mkdir()
    (root / "Daily/2026-11-17.md").write_text(
        "## 今日记录\n\n我自己写的。\n\n## 今日新增待办\n\n- [ ] 交作业 📅 2026-11-18\n- [x] 买菜 ✅ 2026-11-16\n\n## 今日复盘\n")
    (root / "Daily/2026-08-01.md").write_text("旧格式日记\n- [ ] 老任务\n")
    (root / ".obsidian").mkdir()
    (root / ".obsidian/x.md").write_text("- [ ] 隐藏")
    return root


def test_parse_skips_code_templates_and_hidden(tmp_path):
    root = make_vault(tmp_path)
    ts = {t["text"]: t for t in vault.scan_tasks(root)}
    assert set(ts) == {"交作业", "买菜", "老任务"}
    assert ts["交作业"]["due"] == "2026-11-18" and ts["买菜"]["status"] == "done" and ts["买菜"]["done"] == "2026-11-16"


def test_apply_add_task_creates_daily_from_template(tmp_path):
    root = make_vault(tmp_path)
    vault.apply(root, {"op": "add_task", "date": "2026-11-20", "text": "交报告\n第二行", "due": "2026-11-25"})
    vault.apply(root, {"op": "add_task", "date": "2026-11-20", "text": "读书"})
    s = (root / "Daily/2026-11-20.md").read_text()
    assert "[[Daily/2026-11-19|← 昨日]]" in s and "<%" not in s and "due on 2026-11-20" in s
    assert "<!-- 输入 - [ ] 内容 -->\n- [ ] 由助手代写：交报告 第二行 📅 2026-11-25\n- [ ] 由助手代写：读书\n\n\n## 今日复盘" in s


def test_apply_diary_and_complete_never_touch_owner_text(tmp_path):
    root = make_vault(tmp_path)
    before = (root / "Daily/2026-11-17.md").read_text()
    vault.apply(root, {"op": "append_diary", "date": "2026-11-17", "text": "今天下雨。"})
    raw = next(t["raw"] for t in vault.scan_tasks(root) if t["text"] == "交作业")
    vault.apply(root, {"op": "complete_task", "path": "Daily/2026-11-17.md", "raw": raw, "done": "2026-11-19"})
    after = (root / "Daily/2026-11-17.md").read_text()
    assert "我自己写的。\n\n由助手代写\n\n今天下雨。\n\n## 今日新增待办" in after
    assert "- [x] 交作业 📅 2026-11-18 ✅ 2026-11-19" in after
    assert after.replace("\n由助手代写\n\n今天下雨。\n", "").replace("- [x] 交作业 📅 2026-11-18 ✅ 2026-11-19",
                                                                   "- [ ] 交作业 📅 2026-11-18") == before
    with pytest.raises(vault.OpError):  # already checked → refuses rather than guessing
        vault.apply(root, {"op": "complete_task", "path": "Daily/2026-11-17.md", "raw": raw, "done": "2026-11-19"})
    vault.apply(root, {"op": "add_task", "date": "2026-08-01", "text": "补"})  # old format: section appended
    assert (root / "Daily/2026-08-01.md").read_text().endswith("- [ ] 老任务\n\n## 今日新增待办\n\n- [ ] 由助手代写：补\n")


@pytest.mark.parametrize("op", [
    {"op": "complete_task", "path": "../x.md", "raw": "- [ ] a"},
    {"op": "complete_task", "path": "System/Example.md", "raw": "- [ ] a"},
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
    tid = next(t["id"] for t in run(o.list_tasks())["tasks"] if t["text"] == "交作业")
    assert run(o.complete_task([tid, "zzzzz"])) == {"done": ["交作业"], "not_found": ["zzzzz"], "sync": o.sync_note()}
    assert run(o.complete_task([tid]))["not_found"] == [tid]  # already checked off
    assert {t["text"] for t in run(o.list_tasks())["tasks"]} == {"由助手代写：交报告", "老任务"}
    assert "交报告" in run(o.cmd_todo("")) and "已写入" in run(o.cmd_todo("买牛奶"))
    assert "written" in run(o.write_diary("今天下雨。", day="2026-11-17"))
    assert "error" in run(o.write_diary("  "))
    assert "error" in run(o.read_note("../../etc/passwd.md"))
    assert not list(o.vault.rglob("*.tmp"))  # atomic writes leave no temp files behind


def test_conflict_copies_are_not_read_or_written(tmp_path):
    root = make_vault(tmp_path)
    (root / "Daily/2026-11-17.sync-conflict-20261127-101010-ABCDEFG.md").write_text("- [ ] 交作业 📅 2026-11-18\n")
    assert [t["text"] for t in vault.scan_tasks(root)].count("交作业") == 1
    assert vault.conflict_files(root) == ["Daily/2026-11-17.sync-conflict-20261127-101010-ABCDEFG.md"]
    with pytest.raises(vault.OpError):
        vault.apply(root, {"op": "complete_task", "path": "Daily/2026-11-17.sync-conflict-20261127-101010-ABCDEFG.md",
                           "raw": "- [ ] 交作业 📅 2026-11-18"})


def test_diary_samples_only_owner_prose(tmp_path):
    root = make_vault(tmp_path)
    vault.apply(root, {"op": "append_diary", "date": "2026-11-17", "text": "这是助手写的一段话，不能当成风格样本。" * 3})
    (root / "Daily/2026-11-18.md").write_text("[[Daily/x|← 昨日]]\n\n## 今日记录\n\n" + "今天去了趟超市，买了点水果，挺累的但还行。" * 3)
    s = vault.diary_samples(root)
    assert [x["date"] for x in s] == ["2026-11-18"]
    assert "超市" in s[0]["text"] and "昨日" not in s[0]["text"]
    assert "助手写的" not in vault.own_writing((root / "Daily/2026-11-17.md").read_text())
    old = "今日记录\n*由助手代写*\n旧助手写的\n今日复盘\n我自己的复盘"
    assert vault.own_writing(old) == "我自己的复盘"
