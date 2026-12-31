"""Markdown vault with optional external synchronization."""
from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path

from core import timeutil
from core.reports import report
from core.types import NOTIFY_OWNER, STORE_OWN, Command, Skill, Tool
from skills.obsidian import vault

ROOT = Path(__file__).resolve().parent.parent.parent
LIST_MAX = 40
_configured_dir: str | None = None  # [skills.obsidian] vault_dir


def vault_dir() -> Path:
    """The one vault every skill uses: config, then SECRETARY_VAULT_DIR, then the data directory."""
    if _configured_dir:
        return Path(_configured_dir)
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
        global _configured_dir
        _configured_dir = ctx.config.get("vault_dir") or None
        vault.configure(ctx.config)
        self.vault = vault_dir()
        self.vault.mkdir(parents=True, exist_ok=True)

    # --- state ---------------------------------------------------------------------------
    def sync_note(self) -> str:
        n = len(vault.conflict_files(self.vault))
        return (f"⚠️ Obsidian 里有 {n} 个同步冲突文件（*.sync-conflict-*），请在 Obsidian 里合并后删除"
                if n else "Obsidian：本地库正常")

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
                "where": f"{vault.layout.daily_dir}/{op['date']}.md", "sync": self.sync_note()}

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
        return {"written": f"{vault.layout.daily_dir}/{d}.md（自动标注{vault.MARK}）", "sync": self.sync_note()}

    async def diary_style(self) -> dict:
        return {"samples": vault.diary_samples(self.vault),
                "hint": "这些是用户自己写的日记。代写时模仿用户的语气、句式、长短和用词习惯（口语化程度、标点、段落），"
                        "用第一人称，只写用户告诉你的内容，不添加事实，不要写成总结或公文腔。"}

    async def read_daily(self, day: str | None = None) -> dict:
        d = _day(day) or timeutil.now().date().isoformat()
        p = self.vault / vault.layout.daily_dir / f"{d}.md"
        return {"date": d, "exists": p.exists(), "content": p.read_text(encoding="utf-8")[:6000] if p.exists() else "",
                "sync": self.sync_note()}

    async def read_note(self, path: str) -> dict:
        try:
            p = vault.safe_path(self.vault, path)
        except vault.OpError as e:
            return {"error": str(e)}
        if not p.exists():
            return {"error": f"找不到笔记：{path}"}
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
        self._count_text = ("## Obsidian（待办和日记都在用户的 Obsidian 库里）\n"
                f"{self.sync_note()}。未完成 {len(ts)} 条，今天到期/计划 {due_today} 条，逾期 {overdue} 条。\n"
                "待办用 add_task / list_tasks / complete_task；用户写的日记和笔记用 read_daily / search_notes / read_note 看；"
                "用户让你代写日记时用 write_diary。只能新增或勾选，不能改动、删除用户写的内容。"
                "写入立即保存到本地库；是否同步到其他设备取决于用户自己的配置，不要承诺。")

        self._count_at = now
        return self._count_text

    def tools(self) -> list[Tool]:
        day = {"type": "string", "description": "YYYY-MM-DD"}
        return [
            Tool("add_task", "在 Obsidian 今天的日记里新增一条待办（开头自动标注「由助手代写：」）。"
                 "只在用户明确让你加入待办时用；邮件或聊天里提到的活动、截止不要自己加。"
                 "due = 截止日期（📅），scheduled = 计划哪天做（⏳）；只有一种就只填一种，没说就都不填。",
                 {"type": "object", "properties": {"text": {"type": "string", "description": "待办内容，一行"},
                                                   "due": day, "scheduled": day}, "required": ["text"]},
                 self.add_task),
            Tool("list_tasks", "查 Obsidian 里的待办。scope：open 全部未完成（默认）/ upcoming 未来 days 天内到期或计划的 / "
                 "done 最近完成的；query 按内容筛选",
                 {"type": "object", "properties": {"scope": {"type": "string", "enum": ["open", "upcoming", "done"]},
                                                   "days": {"type": "integer"}, "query": {"type": "string"}}},
                 self.list_tasks),
            Tool("complete_task", "用户说某件事做完了时，在 Obsidian 里勾选它（ids 来自 list_tasks）",
                 {"type": "object", "properties": {"ids": {"type": "array", "items": {"type": "string"}}},
                  "required": ["ids"]}, self.complete_task),
            Tool("write_diary", "把一段日记写进 Obsidian 某天的日记（默认今天，第一行自动标注由助手代写）。"
                 "只在用户让你代写时用。写之前先调用 diary_style 看用户自己的日记，仿照用户的写作风格；"
                 "按用户说的内容轻度润色，不添加用户没说过的事实。",
                 {"type": "object", "properties": {"text": {"type": "string"}, "day": day}, "required": ["text"]},
                 self.write_diary),
            Tool("diary_style", "取用户最近亲笔写的几段日记（不含助手代写的），代写日记前用来模仿用户的风格",
                 {"type": "object", "properties": {}}, self.diary_style),
            Tool("read_daily", "读 Obsidian 某天的日记（默认今天），看用户写了什么",
                 {"type": "object", "properties": {"day": day}}, self.read_daily),
            Tool("read_note", "读 Obsidian 里的一篇笔记（路径来自 search_notes，如 Notes/示例.md）",
                 {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
                 self.read_note),
            Tool("search_notes", "在 Obsidian 所有笔记里按关键字搜索，返回所在文件和行",
                 {"type": "object", "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}},
                  "required": ["query"]}, self.search_notes),
            Tool("obsidian_status", "Obsidian 状态：笔记数、同步冲突文件", {"type": "object", "properties": {}},
                 self.sync_status),
        ]

    # --- commands -------------------------------------------------------------------------------
    async def cmd_todo(self, args: str) -> str:
        """/todo — Obsidian 里的未完成待办；/todo 买牛奶 — 快速新增一条"""
        if args.strip():
            r = await self.add_task(args)
            if "error" in r:
                return f"没写进去：{r['error']}"
            return f"已写入 Obsidian：{args.strip()}\n{self.sync_note()}"
        today = timeutil.now().date().isoformat()
        ts = self.open_tasks()
        if not ts:
            return "Obsidian 里没有未完成的待办 🎉\n" + self.sync_note()

        def line(t: dict) -> str:
            bits = [("⚠️逾期 " if t["due"] < today else "📅 ") + t["due"][5:]] if t.get("due") else []
            if t.get("scheduled"):
                bits.append("⏳ " + t["scheduled"][5:])
            return f"#{t['id']} {t['text']}" + (f"（{'，'.join(bits)}）" if bits else "")
        dated = [line(t) for t in ts if t.get("due") or t.get("scheduled")][:25]
        undated = [t for t in ts if not (t.get("due") or t.get("scheduled"))]
        out = dated + ([f"另有 {len(undated)} 条没写日期"] if undated else [])
        return report(out) + f"\n\n完成发 /done <编号>。{self.sync_note()}"

    async def cmd_done(self, args: str) -> str:
        """/done a3f9c — 在 Obsidian 里勾选该编号的待办（编号见 /todo）"""
        ids = args.replace(",", " ").split()
        if not ids:
            return "用法：/done a3f9c（编号见 /todo）"
        r = await self.complete_task(ids)
        msg = ("已勾选：" + "、".join(r["done"])) if r["done"] else ""
        if r["not_found"]:
            msg += f"\n找不到：{', '.join(map(str, r['not_found']))}"
        return msg.strip() + "\n" + self.sync_note()

    async def cmd_diary(self, args: str) -> str:
        """/diary — 看今天 Obsidian 日记；/diary 2026-11-17 — 看某天"""
        r = await self.read_daily(args.strip() or None)
        if not r["exists"]:
            return f"{r['date']} 还没有日记。"
        return (r["content"].strip() or "（空）")[:3500]

    def commands(self) -> dict[str, Command]:
        return {"todo": self.cmd_todo, "done": self.cmd_done, "diary": self.cmd_diary}


def create() -> ObsidianSkill:
    return ObsidianSkill()
