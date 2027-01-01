"""Markdown vault with optional external synchronization."""
from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path

from core import timeutil
from core.reports import report
from core.types import NOTIFY_OWNER, STORE_OWN, Command, Skill, Tool
from skills.obsidian import vault
from core.i18n import L

ROOT = Path(__file__).resolve().parent.parent.parent
LIST_MAX = 40


def vault_dir() -> Path:
    if os.environ.get("SECRETARY_VAULT_DIR"):
        return Path(os.environ["SECRETARY_VAULT_DIR"])
    return Path(os.environ.get("SECRETARY_DATA_DIR", ROOT / "data")) / "obsidian" / "vault"


def _day(s: str | None) -> str | None:
    return timeutil.parse(s).date().isoformat() if s else None


class ObsidianSkill(Skill):
    name = "obsidian"
    permissions = {STORE_OWN, NOTIFY_OWNER}

    async def setup(self, ctx) -> None:
        await super().setup(ctx)
        self.vault = vault_dir()
        self.vault.mkdir(parents=True, exist_ok=True)

    # --- state ---------------------------------------------------------------------------
    def sync_note(self) -> str:
        n = len(vault.conflict_files(self.vault))
        return (L(f"⚠️ Obsidian has {n} sync conflict file(s) (*.sync-conflict-*); please merge and delete them in Obsidian", f"⚠️ Obsidian 里有 {n} 个同步冲突文件（*.sync-conflict-*），请在 Obsidian 里合并后删除")
                if n else L("Obsidian: local vault OK", "Obsidian：本地库正常"))

    def _apply(self, op: dict) -> str:
        self._count_at = -100
        return vault.apply(self.vault, op, timeutil.now().date().isoformat())

    def tasks(self) -> list[dict]:
        return vault.scan_tasks(self.vault)

    def open_tasks(self) -> list[dict]:
        return sorted((t for t in self.tasks() if t["status"] == "open"),
                      key=lambda t: (min(t.get("due") or "9999", t.get("scheduled") or "9999"), t["path"]))

    @staticmethod
    def brief(t: dict) -> dict:
        return {k: t[k] for k in ("id", "text", "due", "scheduled", "status", "path") if t.get(k)}

    # --- tools -----------------------------------------------------------------------------
    async def add_task(self, text: str, due: str | None = None, scheduled: str | None = None) -> dict:
        op = {"op": "add_task", "date": timeutil.now().date().isoformat(), "text": text.strip(),
              "due": _day(due), "scheduled": _day(scheduled)}
        try:
            self._apply(op)
        except vault.OpError as e:
            return {"error": str(e)}
        return {"added": {k: op[k] for k in ("text", "due", "scheduled") if op.get(k)},
                "where": f"{vault.DAILY}/{op['date']}.md", "sync": self.sync_note()}

    async def list_tasks(self, scope: str = "open", days: int = 7, query: str | None = None) -> dict:
        today = timeutil.now().date()
        if scope == "done":
            ts = [t for t in self.tasks() if t["status"] == "done"]
            ts.sort(key=lambda t: t.get("done") or "", reverse=True)
        else:
            ts = self.open_tasks()
            if scope == "upcoming":
                end = (today + timedelta(days=days)).isoformat()
                ts = [t for t in ts if min(t.get("due") or "9999", t.get("scheduled") or "9999") <= end]
        if query:
            ts = [t for t in ts if query.lower() in t["text"].lower()]
        out = []
        for t in ts[:LIST_MAX]:
            b = self.brief(t)
            if t["status"] == "open" and t.get("due") and t["due"] < today.isoformat():
                b["overdue"] = True
            out.append(b)
        return {"count": len(ts), "tasks": out, "today": today.isoformat(), "sync": self.sync_note()}

    async def complete_task(self, ids: list[str]) -> dict:
        by_id = {t["id"]: t for t in self.tasks() if t["status"] == "open"}
        done, missing = [], []
        for i in ids:
            t = by_id.get(str(i).lstrip("#"))
            if not t:
                missing.append(i)
                continue
            try:
                self._apply({"op": "complete_task", "path": t["path"], "raw": t["raw"],
                             "done": timeutil.now().date().isoformat()})
            except vault.OpError:  # changed since it was listed
                missing.append(i)
                continue
            done.append(t["text"])
        return {"done": done, "not_found": missing, "sync": self.sync_note()}

    async def write_diary(self, text: str, day: str | None = None) -> dict:
        d = _day(day) or timeutil.now().date().isoformat()
        try:
            self._apply({"op": "append_diary", "date": d, "text": text.strip()})
        except vault.OpError as e:
            return {"error": str(e)}
        return {"written": L(f"{vault.DAILY}/{d}.md (marked \"{vault.mark()}\")", f"{vault.DAILY}/{d}.md（自动标注{vault.mark()}）"), "sync": self.sync_note()}

    async def diary_style(self) -> dict:
        return {"samples": vault.diary_samples(self.vault),
                "hint": L("These are diary passages the user wrote. When ghost-writing, match their tone, sentence shapes, length and word choice (register, punctuation, paragraphs). "
                        "Use the first person, include only what the user told you, add no facts, and do not make it a summary or formal prose.", "这些是用户自己写的日记。代写时模仿用户的语气、句式、长短和用词习惯（口语化程度、标点、段落），"
                        "用第一人称，只写用户告诉你的内容，不添加事实，不要写成总结或公文腔。")}

    async def read_daily(self, day: str | None = None) -> dict:
        d = _day(day) or timeutil.now().date().isoformat()
        p = self.vault / vault.DAILY / f"{d}.md"
        return {"date": d, "exists": p.exists(), "content": p.read_text(encoding="utf-8")[:6000] if p.exists() else "",
                "sync": self.sync_note()}

    async def read_note(self, path: str) -> dict:
        try:
            p = vault.safe_path(self.vault, path)
        except vault.OpError as e:
            return {"error": str(e)}
        if not p.exists():
            return {"error": L(f"note not found: {path}", f"找不到笔记：{path}")}
        return {"path": path, "content": p.read_text(encoding="utf-8")[:8000], "sync": self.sync_note()}

    async def search_notes(self, query: str, limit: int = 20) -> dict:
        return {"hits": vault.search(self.vault, query, min(limit, 50)), "sync": self.sync_note()}

    async def sync_status(self) -> dict:
        return {"sync": self.sync_note(), "conflicts": vault.conflict_files(self.vault),
                "notes": sum(1 for _ in vault.md_files(self.vault))}

    def context(self) -> str:
        today = timeutil.now().date().isoformat()
        import time
        now = time.monotonic()
        if now - getattr(self, "_count_at", -100) < 45:
            return self._count_text
        ts = self.open_tasks()
        due_today = sum(1 for t in ts if today in (t.get("due"), t.get("scheduled")))
        overdue = sum(1 for t in ts if t.get("due") and t["due"] < today)
        self._count_text = (L("## Obsidian (tasks and diary live in the user's vault)\n"
                f"{self.sync_note()}. {len(ts)} open, {due_today} due or planned today, {overdue} overdue.\n"
                "Tasks: add_task / list_tasks / complete_task. Diary and notes the user wrote: read_daily / search_notes / read_note. "
                "Ghost-writing a diary entry: write_diary. You can only add or check off, never change or delete what the user wrote. "
                "Writes are saved to the local vault at once; whether they sync to other devices depends on the user's own setup, so do not promise it.", "## Obsidian（待办和日记都在用户的 Obsidian 库里）\n"
                f"{self.sync_note()}。未完成 {len(ts)} 条，今天到期/计划 {due_today} 条，逾期 {overdue} 条。\n"
                "待办用 add_task / list_tasks / complete_task；用户写的日记和笔记用 read_daily / search_notes / read_note 看；"
                "用户让你代写日记时用 write_diary。只能新增或勾选，不能改动、删除用户写的内容。"
                "写入立即保存到本地库；是否同步到其他设备取决于用户自己的配置，不要承诺。"))

        self._count_at = now
        return self._count_text

    def tools(self) -> list[Tool]:
        day = {"type": "string", "description": "YYYY-MM-DD"}
        return [
            Tool("add_task", L("Add a task to today's Obsidian daily note (automatically marked \"Added by assistant\"). "
                 "Only when the user clearly asks for a task; never add events or deadlines mentioned in email or chat on your own. "
                 "due = deadline (📅), scheduled = day planned to do it (⏳); fill only what the user gave.", "在 Obsidian 今天的日记里新增一条待办（开头自动标注「由助手代写：」）。"
                 "只在用户明确让你加入待办时用；邮件或聊天里提到的活动、截止不要自己加。"
                 "due = 截止日期（📅），scheduled = 计划哪天做（⏳）；只有一种就只填一种，没说就都不填。"),
                 {"type": "object", "properties": {"text": {"type": "string", "description": L("The task, one line", "待办内容，一行")},
                                                   "due": day, "scheduled": day}, "required": ["text"]},
                 self.add_task),
            Tool("list_tasks", L("List tasks in Obsidian. scope: open = all open (default) / upcoming = due or planned within `days` / "
                 "done = recently completed; query filters by text", "查 Obsidian 里的待办。scope：open 全部未完成（默认）/ upcoming 未来 days 天内到期或计划的 / "
                 "done 最近完成的；query 按内容筛选"),
                 {"type": "object", "properties": {"scope": {"type": "string", "enum": ["open", "upcoming", "done"]},
                                                   "days": {"type": "integer"}, "query": {"type": "string"}}},
                 self.list_tasks),
            Tool("complete_task", L("When the user says something is done, check it off in Obsidian (ids from list_tasks)", "用户说某件事做完了时，在 Obsidian 里勾选它（ids 来自 list_tasks）"),
                 {"type": "object", "properties": {"ids": {"type": "array", "items": {"type": "string"}}},
                  "required": ["ids"]}, self.complete_task),
            Tool("write_diary", L("Write a passage into an Obsidian daily note (default today; the first line marks it as added by the assistant). "
                 "Only when the user asks you to write it. Call diary_style first and follow the user's own style; "
                 "polish lightly and add no facts they did not mention.", "把一段日记写进 Obsidian 某天的日记（默认今天，第一行自动标注由助手代写）。"
                 "只在用户让你代写时用。写之前先调用 diary_style 看用户自己的日记，仿照用户的写作风格；"
                 "按用户说的内容轻度润色，不添加用户没说过的事实。"),
                 {"type": "object", "properties": {"text": {"type": "string"}, "day": day}, "required": ["text"]},
                 self.write_diary),
            Tool("diary_style", L("Recent diary passages the user wrote themselves (not yours), as a style reference before ghost-writing", "取用户最近亲笔写的几段日记（不含助手代写的），代写日记前用来模仿用户的风格"),
                 {"type": "object", "properties": {}}, self.diary_style),
            Tool("read_daily", L("Read one day's Obsidian daily note (default today)", "读 Obsidian 某天的日记（默认今天），看用户写了什么"),
                 {"type": "object", "properties": {"day": day}}, self.read_daily),
            Tool("read_note", L("Read one Obsidian note (path from search_notes, e.g. Notes/Example.md)", "读 Obsidian 里的一篇笔记（路径来自 search_notes，如 Notes/示例.md）"),
                 {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
                 self.read_note),
            Tool("search_notes", L("Search all Obsidian notes for a keyword; returns file and line", "在 Obsidian 所有笔记里按关键字搜索，返回所在文件和行"),
                 {"type": "object", "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}},
                  "required": ["query"]}, self.search_notes),
            Tool("obsidian_status", L("Obsidian status: number of notes, sync conflict files", "Obsidian 状态：笔记数、同步冲突文件"), {"type": "object", "properties": {}},
                 self.sync_status),
        ]

    # --- commands -------------------------------------------------------------------------------
    async def cmd_todo(self, args: str) -> str:
        """/todo — open tasks in Obsidian; /todo buy milk — add one quickly
        /todo — Obsidian 里的未完成待办；/todo 买牛奶 — 快速新增一条"""
        if args.strip():
            r = await self.add_task(args)
            if "error" in r:
                return L(f"Not saved: {r['error']}", f"没写进去：{r['error']}")
            return L(f"Saved to Obsidian: {args.strip()}\n{self.sync_note()}", f"已写入 Obsidian：{args.strip()}\n{self.sync_note()}")
        today = timeutil.now().date().isoformat()
        ts = self.open_tasks()
        if not ts:
            return L("No open tasks in Obsidian 🎉\n", "Obsidian 里没有未完成的待办 🎉\n") + self.sync_note()

        def line(t: dict) -> str:
            bits = [(L("⚠️ overdue ", "⚠️逾期 ") if t["due"] < today else "📅 ") + t["due"][5:]] if t.get("due") else []
            if t.get("scheduled"):
                bits.append("⏳ " + t["scheduled"][5:])
            return f"#{t['id']} {t['text']}" + (f"{L(" (", "（")}{", ".join(bits)}{L(")", "）")}" if bits else "")
        dated = [line(t) for t in ts if t.get("due") or t.get("scheduled")][:25]
        undated = [t for t in ts if not (t.get("due") or t.get("scheduled"))]
        out = dated + ([L(f"{len(undated)} more without a date", f"另有 {len(undated)} 条没写日期")] if undated else [])
        return report(out) + L(f"\n\nTo check one off, send /done <id>. {self.sync_note()}", f"\n\n完成发 /done <编号>。{self.sync_note()}")

    async def cmd_done(self, args: str) -> str:
        """/done a3f9c — check off the task with this id (ids are in /todo)
        /done a3f9c — 在 Obsidian 里勾选该编号的待办（编号见 /todo）"""
        ids = args.replace(",", " ").split()
        if not ids:
            return L("Usage: /done a3f9c (ids are in /todo)", "用法：/done a3f9c（编号见 /todo）")
        r = await self.complete_task(ids)
        msg = (L("Checked off: ", "已勾选：") + L(", ", "、").join(r["done"])) if r["done"] else ""
        if r["not_found"]:
            msg += L(f"\nNot found: {', '.join(map(str, r['not_found']))}", f"\n找不到：{', '.join(map(str, r['not_found']))}")
        return msg.strip() + "\n" + self.sync_note()

    async def cmd_diary(self, args: str) -> str:
        """/diary — today's Obsidian diary; /diary 2026-11-17 — another day
        /diary — 看今天 Obsidian 日记；/diary 2026-11-17 — 看某天"""
        r = await self.read_daily(args.strip() or None)
        if not r["exists"]:
            return L(f"No diary for {r['date']} yet.", f"{r['date']} 还没有日记。")
        return (r["content"].strip() or L("(empty)", "（空）"))[:3500]

    def commands(self) -> dict[str, Command]:
        return {"todo": self.cmd_todo, "done": self.cmd_done, "diary": self.cmd_diary}


def create() -> ObsidianSkill:
    return ObsidianSkill()
