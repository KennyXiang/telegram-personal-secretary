"""Obsidian vault: read tasks/notes, and apply the few write operations the assistant may make.

The vault may be synced by an external tool: skip Syncthing conflict copies when reading, and write
atomically so a sync never picks up a half-written note.
Write rules: never change text the owner wrote. The only writes are
appending a task / a diary paragraph to a daily note (created from the template if there is one), both
starting with "Added by assistant", and checking off one exact task line the owner said is done.
"""
from __future__ import annotations

import hashlib
import os
import re
from datetime import date
from pathlib import Path
from core.i18n import L

DAILY = "Daily"                    # daily notes are Daily/YYYY-MM-DD.md
TEMPLATE = "Templates/Daily.md"    # used for new daily notes when the file exists
SKIP_PREFIXES = ("Templates/",)    # never read or written
# Written in the current language; both languages are always recognised when reading.
MARKS = ("Added by assistant", "由助手代写")
TASKS_HEADINGS = ("## Tasks", "## 待办")
DIARY_HEADINGS = ("## Diary", "## 日记")
SECTION_NAMES = {h[3:] for h in TASKS_HEADINGS + DIARY_HEADINGS}
CONFLICT = ".sync-conflict-"  # Syncthing's copy when two devices changed the same note

TASK_RE = re.compile(r"^(\s*)[-*+] \[(.)\] (.*)$")
DATE_RE = re.compile(r"(📅|⏳|🛫|✅|❌|➕)️?\s*(\d{4}-\d{2}-\d{2})")
NOISE_RE = re.compile(r"[🔺⏫🔼🔽⏬]️?|🔁[^📅⏳🛫✅❌➕]*")
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
FIELDS = {"📅": "due", "⏳": "scheduled", "🛫": "start", "✅": "done", "❌": "cancelled"}


def mark() -> str:
    return L(*MARKS)


class OpError(Exception):
    pass


# --- reading -------------------------------------------------------------------------
def md_files(root: Path):
    for p in sorted(root.rglob("*.md")):
        rel = p.relative_to(root).as_posix()
        if any(part.startswith(".") for part in rel.split("/")) or rel.startswith(SKIP_PREFIXES) or CONFLICT in p.name:
            continue
        yield rel, p


def conflict_files(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob(f"*{CONFLICT}*.md")
                  if not any(part.startswith(".") for part in p.relative_to(root).parts))


def task_id(path: str, raw: str) -> str:
    return hashlib.sha1(f"{path}\n{raw.strip()}".encode()).hexdigest()[:5]


def parse_tasks(rel: str, text: str) -> list[dict]:
    out, fenced = [], False
    for n, line in enumerate(text.split("\n")):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        m = None if fenced else TASK_RE.match(line)
        if not m:
            continue
        body = m.group(3)
        dates = {FIELDS[e]: d for e, d in DATE_RE.findall(body) if e in FIELDS}
        desc = re.sub(r"\s+", " ", NOISE_RE.sub("", DATE_RE.sub("", body))).strip()
        if not desc:
            continue
        ch = m.group(2)
        status = "done" if ch in "xX" else "cancelled" if ch == "-" else "open"
        out.append({"id": task_id(rel, line), "path": rel, "line": n + 1, "raw": line, "status": status,
                    "text": desc, **dates})
    return out


def scan_tasks(root: Path) -> list[dict]:
    tasks = []
    for rel, p in md_files(root):
        tasks += parse_tasks(rel, p.read_text(encoding="utf-8", errors="replace"))
    return tasks


def own_writing(text: str) -> str:
    """Prose the owner wrote in a diary: no headings, tasks, links, code, or assistant-written blocks."""
    out, fenced, ours = [], False, False
    for line in text.split("\n"):
        s = line.strip()
        if s.startswith(("```", "~~~")):
            fenced = not fenced
            continue
        bare = s.strip("*_#> ").strip()
        if s.startswith("#") or bare in SECTION_NAMES:  # headings, with or without Markdown marks
            ours = False
            continue
        if bare in MARKS:
            ours = True
            continue
        if fenced or ours or not s or TASK_RE.match(line) or s.startswith(("[[", "<!--", ">")):
            continue
        out.append(s)
    return "\n".join(out)


def diary_samples(root: Path, max_chars: int = 2000, per_entry: int = 600) -> list[dict]:
    """Recent diary passages in the owner's own words, newest first — a style reference for ghost-writing."""
    out, total = [], 0
    for p in sorted((root / DAILY).glob("*.md"), reverse=True):
        t = own_writing(p.read_text(encoding="utf-8", errors="replace"))
        if len(t) < 40:
            continue
        out.append({"date": p.stem, "text": t[:per_entry]})
        total += min(len(t), per_entry)
        if total >= max_chars:
            break
    return out


def search(root: Path, query: str, limit: int = 20) -> list[dict]:
    q, hits = query.lower(), []
    for rel, p in md_files(root):
        for n, line in enumerate(p.read_text(encoding="utf-8", errors="replace").split("\n")):
            if q in line.lower() or q in rel.lower():
                hits.append({"path": rel, "line": n + 1, "text": line.strip()[:200]})
                if len(hits) >= limit:
                    return hits
    return hits


# --- writing (against the live vault) ----------------------------------------------------
def safe_path(root: Path, rel: str) -> Path:
    parts = rel.split("/")
    if (not rel.endswith(".md") or rel.startswith("/") or any(p in ("", ".", "..") or p.startswith(".") for p in parts)
            or rel.startswith(SKIP_PREFIXES) or CONFLICT in rel):
        raise OpError(L(f"path not allowed: {rel}", f"不允许的路径：{rel}"))
    p = (root / rel).resolve()
    if root.resolve() not in p.parents:
        raise OpError(L(f"path not allowed: {rel}", f"不允许的路径：{rel}"))
    return p


def _day(s) -> str:
    if not isinstance(s, str) or not DAY_RE.match(s):
        raise OpError(L(f"invalid date: {s}", f"日期格式不对：{s}"))
    date.fromisoformat(s)
    return s


def daily_text(root: Path, day: str) -> str:
    tpl = root / TEMPLATE
    if tpl.exists():
        s = re.sub(r"<%\*.*?%>", "", tpl.read_text(encoding="utf-8"), count=1, flags=re.S)
        s = s.replace("<% tp.file.title %>", day)
        if "<%" not in s:
            return s
    return f"{L(*DIARY_HEADINGS)}\n\n\n{L(*TASKS_HEADINGS)}\n"


def insert_in_section(text: str, headings: tuple[str, str], block: str, tight: bool) -> str:
    """Add `block` at the end of the section with this heading in either language (appending the section if missing)."""
    lines = text.split("\n")
    heading = L(*headings)
    idx = next((i for i, l in enumerate(lines) if l.strip() in headings), None)
    if idx is None:
        return text.rstrip("\n") + f"\n\n{heading}\n\n{block}\n"
    end = next((i for i in range(idx + 1, len(lines)) if re.match(r"#{1,2} ", lines[i])), len(lines))
    last = next((i for i in range(end - 1, idx, -1) if lines[i].strip()), None)
    if last is None:
        new, at = ["", *block.split("\n")], idx + 1
    else:
        new, at = ([] if tight and lines[last].lstrip().startswith(("- [", "<!--")) else [""]) + block.split("\n"), last + 1
    if at < len(lines) and lines[at].strip():
        new.append("")
    return "\n".join(lines[:at] + new + lines[at:])


def _one_line(s) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    s = re.sub(r"^[-*+] \[.\]\s*", "", s)
    if not s:
        raise OpError(L("text is empty", "内容为空"))
    return s


def _write(p: Path, text: str) -> None:
    """Write via a temp file + rename, so Syncthing (or Obsidian) never reads a half-written note."""
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.secretary.tmp")  # dot-name: Syncthing/Obsidian ignore it meanwhile
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)


def apply(root: Path, op: dict, today: str | None = None) -> str:
    """Apply one whitelisted operation to the vault. Returns the vault-relative path it changed."""
    kind = op.get("op")
    if kind in ("add_task", "append_diary"):
        day = _day(op.get("date"))
        rel = f"{DAILY}/{day}.md"
        p = safe_path(root, rel)
        text = p.read_text(encoding="utf-8") if p.exists() else daily_text(root, day)
        if kind == "add_task":
            line = f"- [ ] {mark()}{L(': ', '：')}{_one_line(op.get('text'))}"
            if op.get("scheduled"):
                line += f" ⏳ {_day(op['scheduled'])}"
            if op.get("due"):
                line += f" 📅 {_day(op['due'])}"
            text = insert_in_section(text, TASKS_HEADINGS, line, tight=True)
        else:
            body = str(op.get("text") or "").strip()
            if not body:
                raise OpError(L("text is empty", "内容为空"))
            text = insert_in_section(text, DIARY_HEADINGS, f"{mark()}\n\n{body}", tight=False)
        _write(p, text)
        return rel
    if kind == "complete_task":
        rel, raw = op.get("path", ""), op.get("raw", "")
        p = safe_path(root, rel)
        if not p.exists():
            raise OpError(L(f"file does not exist: {rel}", f"文件不存在：{rel}"))
        lines = p.read_text(encoding="utf-8").split("\n")
        for i, l in enumerate(lines):
            if l.strip() == raw.strip() and TASK_RE.match(l) and TASK_RE.match(l).group(2) == " ":
                lines[i] = l.replace("[ ]", "[x]", 1).rstrip() + f" ✅ {_day(op.get('done') or today)}"
                _write(p, "\n".join(lines))
                return rel
        raise OpError(L("open task not found (it may have been changed or checked off)", "找不到这条未完成任务（可能已被改动或已勾选）"))
    raise OpError(L(f"unknown operation: {kind}", f"未知操作：{kind}"))
