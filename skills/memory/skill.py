"""Long-term memory, follow-up tracking and daily conversation summaries (DESIGN.md D10)."""
from __future__ import annotations

import json
import logging
import re
from datetime import timedelta, timezone

from core import timeutil
from core.reports import report
from core.types import LLM_CALL, NOTIFY_OWNER, STORE_OWN, Command, Job, Skill, Tool
from core.i18n import L

log = logging.getLogger(__name__)
PINNED_BUDGET = 2500      # max characters of pinned memories injected per turn
SUMMARY_DAYS = 3          # recent daily summaries injected per turn
BULK_CONFIRM = 3
ARCHIVE_DAYS = 30          # archived memories are deleted after this
CATEGORIES = ["profile", "preference", "study", "health", "people", "project", "interest", "temporary", "feedback", "other"]
KINDS = {"general": "一般", "subscription": "订阅", "delivery": "物流", "refund": "退款", "document": "证件",
         "anniversary": "纪念日", "birthday": "生日", "application": "申请"}
STATUS = lambda: {"open": L("in progress", "进行中"), "waiting": L("waiting", "等待中"), "closed": L("closed", "已结束")}

SUMMARY_PROMPT = lambda: L("""Condense today's conversation between the user and the assistant below into one English paragraph (at most 150 words) for later recall.
Cover what was discussed, what was decided, which tasks or reminders were recorded, and new circumstances or feelings the user mentioned (only what they said explicitly).
Do not invent anything and leave out verification codes, passwords and links. Output only the summary.""", """把下面用户和助手今天的对话压缩成一段中文摘要（≤300 字），供以后回忆。
写清楚：聊了哪些事、做了什么决定、记了哪些待办或提醒、用户提到的新情况或心情（只写用户明确说过的）。
不要编造，不要写验证码、密码、链接。只输出摘要正文。""")

REVIEW_PROMPT = lambda: L("""You maintain the user's long-term memory. The goal is to keep it accurate and short. Today is {today}.
Below are all active memories (JSON). Suggest changes conservatively:
- merge: several entries about the same thing or highly repetitive; combine them into one more complete entry (keep every detail that is still valid).
- archive: clearly outdated, finished or expired things (an appointment that is over, a deadline that has passed, a cancelled plan).
  Never archive lasting facts (identity, preferences, family, habits, long-term goals), even if unused for a long time. When in doubt, leave it.
- expire: time-bound, not over yet, but without an expiry date: give YYYY-MM-DD.
- unpin: if pinned entries together exceed {budget} characters, unpin the least used ones.
Keep each entry in the language it is written in. If nothing should change, return empty lists. Output only JSON:
{{"merge": [{{"ids": [1, 2], "content": "..."}}], "archive": [{{"id": 3, "reason": "..."}}],
  "expire": [{{"id": 4, "date": "YYYY-MM-DD"}}], "unpin": [5]}}""", """你在整理用户的长期记忆，目标是保持记忆准确、精简、省 token。今天是 {today}。
下面是全部有效记忆（JSON）。请保守地给出整理建议：
- merge：说的是同一件事或高度重复的几条，合并成一条更完整的新内容（保留所有仍有效的细节）。
- archive：明显已过时、已完成、有时效且已过期的事（例如某次预约已经结束、某个截止日已过、计划已取消）。
  长期稳定的事实（身份、偏好、家人、习惯、长期目标）即使很久没用也不要归档。拿不准就不动。
- expire：有时效但还没过期、却没写失效日期的，给出 YYYY-MM-DD。
- unpin：被 pin 的内容总长超过 {budget} 字时，挑最不常用的取消 pin。
没有要改的就返回空列表。只输出 JSON：
{{"merge": [{{"ids": [1, 2], "content": "..."}}], "archive": [{{"id": 3, "reason": "..."}}],
  "expire": [{{"id": 4, "date": "YYYY-MM-DD"}}], "unpin": [5]}}""")


def kind_label(kind: str) -> str:
    return L(kind, KINDS.get(kind, kind))


def _grams(s: str) -> set[str]:
    """Words for alphabetic text, character pairs for Chinese."""
    s = s.lower()
    return set(re.findall(r"[a-z0-9]{3,}", s)) | {s[i:i + 2] for i in range(len(s) - 1) if "\u4e00" <= s[i] <= "\u9fff"}


def _now_db() -> str:
    return timeutil.to_db(timeutil.now())


def _sql_utc(dt) -> str:
    """messages.created_at uses SQLite datetime('now'): 'YYYY-MM-DD HH:MM:SS' in UTC."""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class MemorySkill(Skill):
    name = "memory"
    permissions = {STORE_OWN, LLM_CALL, NOTIFY_OWNER}

    async def setup(self, ctx) -> None:
        await super().setup(ctx)
        ctx.events.on("mail.new", self.on_mail)

    # --- memories --------------------------------------------------------------
    def _mem(self, id: int) -> dict | None:
        m = self.ctx.store.one("SELECT id, content, category, pinned, expires_at, archived_at, archive_reason "
                               "FROM memories WHERE id=?", (id,))
        if m:
            m["expires"] = timeutil.fmt(m.pop("expires_at"))[:10] or None
        return m

    def _similar(self, content: str, exclude: int) -> list[dict]:
        """mem0-style dedupe hint without embeddings: active memories sharing many words (or character pairs in Chinese)."""
        grams = _grams(content)
        out = []
        for m in self.ctx.store.all("SELECT id, content FROM memories WHERE archived_at IS NULL AND id!=?", (exclude,)):
            other = _grams(m["content"])
            if grams and other and len(grams & other) / min(len(grams), len(other)) >= 0.5:
                out.append(m)
        return out[:3]

    async def remember(self, content: str, category: str = "other", pinned: bool = False,
                       expires: str | None = None) -> dict:
        content = content.strip()
        if category == "temporary":
            pinned = False
            expires = expires or str(timeutil.now().date() + timedelta(days=7))
        if category == "feedback":
            pinned = True
        dup = self.ctx.store.one("SELECT id, content FROM memories WHERE content=? AND archived_at IS NULL", (content,))
        if dup:
            return {"exists": dup}
        now = _now_db()
        cur = self.ctx.store.execute(
            "INSERT INTO memories(content,category,pinned,expires_at,created_at,updated_at) VALUES(?,?,?,?,?,?)",
            (content, category if category in CATEGORIES else "other", int(bool(pinned)),
             timeutil.to_db(timeutil.parse(expires)) if expires else None, now, now))
        out: dict = {"remembered": self._mem(cur.lastrowid)}
        if similar := self._similar(content, cur.lastrowid):
            out["similar"] = similar
            out["hint"] = L("These older memories may be about the same thing. If this is an update, change the old one with update_memory and forget the new one; do not keep both", "这些旧记忆可能说的是同一件事：若是更新，请用 update_memory 改旧的并 forget 这条新的，不要两条并存")
        return out

    async def recall(self, query: str = "", category: str | None = None, limit: int = 20,
                     archived: bool = False) -> dict:
        sql = "SELECT id, content, category, pinned, expires_at, archived_at, archive_reason, frozen FROM memories WHERE "
        sql += "archived_at IS NOT NULL" if archived else "archived_at IS NULL"
        args: list = []
        words = [w for w in query.replace("，", " ").replace(",", " ").split() if w]
        if words:
            sql += " AND (" + " OR ".join("content LIKE ?" for _ in words) + ")"
            args += [f"%{w}%" for w in words]
        if category:
            sql += " AND category=?"
            args.append(category)
        rows = self.ctx.store.all(sql + " ORDER BY pinned DESC, updated_at DESC LIMIT ?", (*args, limit))
        for r in rows:
            r["expires"] = timeutil.fmt(r.pop("expires_at"))[:10] or None
            if not archived:
                r.pop("archived_at"), r.pop("archive_reason")
        return {"count": len(rows), "memories": rows}

    async def update_memory(self, id: int, content: str | None = None, category: str | None = None,
                            pinned: bool | None = None, expires: str | None = None, clear_expires: bool = False,
                            restore: bool = False) -> dict:
        m = self._mem(id)
        if not m:
            return {"error": L(f"memory {id} does not exist", f"记忆 {id} 不存在")}
        if self.ctx.store.one("SELECT frozen FROM memories WHERE id=?", (id,))["frozen"]:
            return {"error": L("This memory is frozen; unfreeze it in the dashboard first", "已冻结，请先在后台解冻")}
        row = self.ctx.store.one("SELECT expires_at FROM memories WHERE id=?", (id,))
        exp = None if clear_expires else (timeutil.to_db(timeutil.parse(expires)) if expires else row["expires_at"])
        self.ctx.store.execute(
            "UPDATE memories SET content=?, category=?, pinned=?, expires_at=?, updated_at=? WHERE id=?",
            (content or m["content"], category if category in CATEGORIES else m["category"],
             m["pinned"] if pinned is None else int(pinned), exp, _now_db(), id))
        if restore:
            self.ctx.store.execute("UPDATE memories SET archived_at=NULL, archive_reason=NULL WHERE id=?", (id,))
        return {"updated": self._mem(id)}

    def _archive(self, id: int, reason: str) -> None:
        self.ctx.store.execute("UPDATE memories SET archived_at=?, archive_reason=?, pinned=0 WHERE id=? "
                               "AND archived_at IS NULL", (_now_db(), reason, id))

    async def forget(self, ids: list[int], confirm: bool = False, permanent: bool = False) -> dict:
        """Archive (recoverable for ARCHIVE_DAYS) unless permanent=True."""
        rows = [m for i in ids if (m := self._mem(i))]
        if any(self.ctx.store.one("SELECT frozen FROM memories WHERE id=?", (m["id"],))["frozen"] for m in rows):
            return {"error": L("Contains a frozen memory; unfreeze it first", "含冻结记忆，请先解冻")}
        if len(rows) > BULK_CONFIRM and not confirm:
            return {"needs_confirmation": True, "will_forget": rows}
        for m in rows:
            if permanent:
                self.ctx.store.execute("DELETE FROM memories WHERE id=?", (m["id"],))
            else:
                self._archive(m["id"], L("user asked to forget it", "用户要求忘掉"))
        return {"forgotten": [m["id"] for m in rows], "recoverable_days": 0 if permanent else ARCHIVE_DAYS}

    # --- tracks ----------------------------------------------------------------
    def _track(self, id: int, notes: int = 5) -> dict | None:
        t = self.ctx.store.one("SELECT * FROM tracks WHERE id=?", (id,))
        if not t:
            return None
        out = {"id": t["id"], "title": t["title"], "status": t["status"], "keywords": json.loads(t["keywords"])}
        out.update(kind=t["kind"], deadline=t["deadline"], reviews=t["reviews"])
        if t["next_check_at"] and t["status"] != "closed":
            out["next_check"] = timeutil.fmt(t["next_check_at"])
        out["notes"] = [{"at": timeutil.fmt(n["created_at"]), "source": n["source"], "note": n["note"]}
                        for n in reversed(self.ctx.store.all(
                            "SELECT * FROM track_notes WHERE track_id=? ORDER BY id DESC LIMIT ?", (id, notes)))]
        return out

    def _note(self, track_id: int, note: str, source: str) -> None:
        now = _now_db()
        self.ctx.store.execute("INSERT INTO track_notes(track_id,note,source,created_at) VALUES(?,?,?,?)",
                               (track_id, note.strip(), source, now))
        self.ctx.store.execute("UPDATE tracks SET updated_at=? WHERE id=?", (now, track_id))

    async def track(self, title: str, keywords: list[str] | None = None, status: str = "open",
                    next_check: str | None = None, note: str | None = None,
                    kind: str = "general", deadline: str | None = None) -> dict:
        now = _now_db()
        due = str(timeutil.parse(deadline).date()) if deadline else None
        if not next_check and not due:
            next_check = str(timeutil.now().date() + timedelta(days=3 if kind in ("delivery", "refund") else 7))
        cur = self.ctx.store.execute(
            "INSERT INTO tracks(title,status,keywords,next_check_at,created_at,updated_at,kind,deadline) VALUES(?,?,?,?,?,?,?,?)",
            (title.strip(), status if status in ("open", "waiting") else "open",
             json.dumps([k for k in (keywords or []) if k.strip()], ensure_ascii=False),
             timeutil.to_db(timeutil.parse(next_check)) if next_check else None, now, now, kind if kind in KINDS else "general", due))
        if note:
            self._note(cur.lastrowid, note, "owner")
        return {"tracking": self._track(cur.lastrowid)}

    async def update_track(self, id: int, note: str | None = None, status: str | None = None,
                           next_check: str | None = None, keywords: list[str] | None = None,
                           clear_next_check: bool = False, deadline: str | None = None) -> dict:
        t = self.ctx.store.one("SELECT * FROM tracks WHERE id=?", (id,))
        if not t:
            return {"error": L(f"follow-up {id} does not exist", f"跟进事项 {id} 不存在")}
        if deadline is not None:
            day = str(timeutil.parse(deadline).date()) if deadline else None
            self.ctx.store.execute("UPDATE tracks SET deadline=? WHERE id=?", (day,id))
        if note:
            self._note(id, note, "owner")
        if status in ("open", "waiting", "closed"):
            self.ctx.store.execute("UPDATE tracks SET status=?, closed_at=? WHERE id=?",
                                   (status, _now_db() if status == "closed" else None, id))
        if deadline is not None and not next_check:
            clear_next_check = True
        if next_check or clear_next_check:
            self.ctx.store.execute("UPDATE tracks SET next_check_at=? WHERE id=?",
                                   (None if clear_next_check else timeutil.to_db(timeutil.parse(next_check)), id))
        if keywords is not None:
            self.ctx.store.execute("UPDATE tracks SET keywords=? WHERE id=?",
                                   (json.dumps(keywords, ensure_ascii=False), id))
        self.ctx.store.execute("UPDATE tracks SET updated_at=?, revision=revision+1,reviews=0 WHERE id=?", (_now_db(), id))
        return {"updated": self._track(id)}

    async def list_tracks(self, include_closed: bool = False) -> dict:
        where = "" if include_closed else "WHERE status!='closed'"
        ids = [r["id"] for r in self.ctx.store.all(f"SELECT id FROM tracks {where} ORDER BY id")]
        return {"count": len(ids), "tracks": [self._track(i, notes=3) for i in ids]}

    async def on_mail(self, mails: list[dict]) -> dict[int, str]:
        """mail.new handler: match new mail against open tracks by keyword, log it, return annotations."""
        tracks = self.ctx.store.all("SELECT id, title, keywords,kind,deadline,next_check_at FROM tracks WHERE status!='closed'")
        out: dict[int, str] = {}
        for m in mails:
            hay = f"{m.get('from_addr', '')} {m.get('subject', '')} {m.get('summary', '')}".lower()
            matches = []
            for t in tracks:
                kws = [k.lower().strip() for k in json.loads(t["keywords"]) if len(k.strip()) >= 2
                       and k.lower().strip() not in ("物流","退款","快递","申请","application","delivery","package","refund","shipping","order","gmail.com")]
                score = sum(len(k) for k in set(kws) if k in hay)
                if score:
                    matches.append((score,t))
            matches.sort(key=lambda pair:-pair[0])
            if not matches or (len(matches)>1 and matches[0][0] == matches[1][0]):
                continue
            t = matches[0][1]
            self._note(t["id"], f"[{m.get('account')}] {m.get('summary') or m.get('subject')}", "mail")
            self.ctx.store.execute("UPDATE mails SET track_id=? WHERE id=?", (t["id"], m["id"]))
            self.ctx.store.execute("UPDATE tracks SET revision=revision+1,reviews=0 WHERE id=?", (t["id"],))
            out[m["id"]] = t["title"]
        return out

    # --- daily summaries ---------------------------------------------------------
    async def summarize_day(self) -> None:
        now = timeutil.now()
        start = now.replace(hour=0, minute=0, second=0)
        rows = self.ctx.store.all(
            "SELECT role, content FROM messages WHERE created_at >= ? AND created_at < ? ORDER BY id",
            (_sql_utc(start), _sql_utc(start + timedelta(days=1))))
        if not rows:
            return
        convo = "\n".join(L(f"{'User' if r['role'] == 'user' else 'Assistant'}: {r['content'][:600]}", f"{'用户' if r['role'] == 'user' else '助手'}：{r['content'][:600]}") for r in rows)[-12000:]
        out = await self.ctx.llm.chat([{"role": "system", "content": SUMMARY_PROMPT()},
                                       {"role": "user", "content": convo}], temperature=0.2)
        summary = (out.get("content") or "").strip()
        if summary:
            self.ctx.store.execute(
                "INSERT INTO daily_summaries(day,summary,created_at) VALUES(?,?,?) "
                "ON CONFLICT(day) DO UPDATE SET summary=excluded.summary, created_at=excluded.created_at",
                (start.date().isoformat(), summary, _now_db()))

    # --- lifecycle (D13) -----------------------------------------------------------
    async def maintenance(self) -> None:
        """Nightly, no LLM: archive expired memories; drop old archives, closed tracks and summaries."""
        s, now = self.ctx.store, timeutil.now()
        ago = lambda days: timeutil.to_db(now - timedelta(days=days))  # noqa: E731
        s.execute("UPDATE memories SET archived_at=?, archive_reason=?, pinned=0 "
                  "WHERE frozen=0 AND archived_at IS NULL AND expires_at IS NOT NULL AND expires_at <= ?", (_now_db(), L("expired", "已过失效日期"), _now_db()))
        s.execute("DELETE FROM memories WHERE frozen=0 AND archived_at IS NOT NULL AND archived_at < ?", (ago(ARCHIVE_DAYS),))
        s.execute("DELETE FROM tracks WHERE status='closed' AND closed_at < ?", (ago(30),))
        s.execute("DELETE FROM daily_summaries WHERE day < ?", ((now.date() - timedelta(days=60)).isoformat(),))

    async def review(self) -> dict:
        """Weekly reflection (Generative Agents / mem0 style): merge duplicates, archive stale facts.
        Conservative and reversible — everything removed is archived, never deleted."""
        mems = self.ctx.store.all("SELECT id, content, category, pinned, expires_at, created_at FROM memories "
                                  "WHERE archived_at IS NULL AND frozen=0 AND category NOT IN ('feedback','temporary') ORDER BY id LIMIT 200")
        if len(mems) < 2:
            return {}
        payload = [{"id": m["id"], "content": m["content"], "category": m["category"], "pinned": bool(m["pinned"]),
                    "expires": timeutil.fmt(m["expires_at"])[:10] or None, "since": m["created_at"][:10]} for m in mems]
        out = await self.ctx.llm.chat([
            {"role": "system", "content": REVIEW_PROMPT().format(today=timeutil.now().date(), budget=PINNED_BUDGET)},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}], temperature=0.1, json_mode=True)
        try:
            plan = json.loads(out.get("content") or "{}")
        except ValueError:
            log.warning("memory review output unparsable")
            return {}
        locked = {r["id"] for r in self.ctx.store.all("SELECT id FROM memories WHERE frozen=1 OR archived_at IS NOT NULL")}
        valid = {m["id"]: m for m in mems if m["id"] not in locked}
        done = {"merged": 0, "archived": 0, "expiring": 0, "unpinned": 0}
        for g in plan.get("merge", []):
            ids = list(dict.fromkeys(i for i in g.get("ids", []) if i in valid))
            if len(ids) != len(g.get("ids", [])) or len(ids) < 2 or not str(g.get("content", "")).strip():
                continue
            new = await self.remember(g["content"], valid[ids[0]]["category"], any(valid[i]["pinned"] for i in ids))
            new_id = (new.get("remembered") or new.get("exists") or {}).get("id")
            for i in ids:
                if i != new_id:
                    self._archive(i, L(f"merged into #{new_id}", f"合并到 #{new_id}"))
                    valid.pop(i)
            done["merged"] += 1
        for a in plan.get("archive", []):
            if a.get("id") in valid:
                self._archive(a["id"], L(f"weekly review: {a.get('reason', 'outdated')}", f"每周整理：{a.get('reason', '已过时')}")[:200])
                valid.pop(a["id"])
                done["archived"] += 1
        for e in plan.get("expire", []):
            if e.get("id") in valid and e.get("date"):
                try:
                    await self.update_memory(e["id"], expires=e["date"])
                    done["expiring"] += 1
                except ValueError:
                    pass
        for i in plan.get("unpin", []):
            if i in valid and valid[i]["pinned"]:
                await self.update_memory(i, pinned=False)
                done["unpinned"] += 1
        if done["merged"] or done["archived"]:
            parts = [L(f"merged {done['merged']} group(s) of duplicates", f"合并了 {done['merged']} 组重复的") if done["merged"] else "",
                     L(f"archived {done['archived']} outdated", f"归档了 {done['archived']} 条过时的") if done["archived"] else ""]
            await self.ctx.notify.proactive("review", L(f"🧹 I tidied up my memory: {', '.join(p for p in parts if p)}. "
                                  f"You can restore them in the dashboard within {ARCHIVE_DAYS} days.", f"🧹 我整理了一下记忆：{'，'.join(p for p in parts if p)}。"
                                  f"{ARCHIVE_DAYS} 天内可以在管理后台恢复。"), str(timeutil.now().date()))
        return done

    # --- prompt context ------------------------------------------------------------
    def context(self) -> str:
        s = self.ctx.store
        parts = []
        pinned = s.all("SELECT id, content FROM memories WHERE pinned=1 AND archived_at IS NULL ORDER BY (category='feedback') DESC, category, id LIMIT 100")
        lines, used = [], 0
        for m in pinned:
            line = f"- [{m['id']}] {m['content']}"
            if used + len(line) > PINNED_BUDGET:
                break
            lines.append(line)
            used += len(line)
        others = s.one("SELECT COUNT(*) n FROM memories WHERE archived_at IS NULL")["n"] - len(lines)
        if lines or others:
            parts.append(L("## About the user (core memories)\n", "## 关于用户的记忆（核心）\n") + "\n".join(lines)
                         + (L(f"\n{others} more memories; look them up with recall when needed.", f"\n另有 {others} 条记忆，需要时用 recall 查。") if others else ""))
        tracks = s.all("SELECT id, title, status, next_check_at FROM tracks WHERE status!='closed' ORDER BY updated_at DESC LIMIT 24")
        if tracks:
            parts.append(L("## Active follow-ups\n", "## 跟进中的事项\n") + "\n".join(
                f"- [{t['id']}] {t['title']} ({STATUS()[t['status']]}"
                + (L(f", next check {timeutil.fmt(t['next_check_at'])}", f"，下次查看 {timeutil.fmt(t['next_check_at'])}") if t["next_check_at"] else "") + ")"
                for t in tracks))
        days = s.all("SELECT day, summary FROM daily_summaries ORDER BY day DESC LIMIT ?", (SUMMARY_DAYS,))
        if days:
            parts.append(L("## Summaries of the last few days\n", "## 最近几天的对话摘要\n") + "\n".join(f"{d['day']}: {d['summary']}" for d in reversed(days)))
        return "\n\n".join(parts)

    # --- wiring --------------------------------------------------------------------
    def tools(self) -> list[Tool]:
        when = L("YYYY-MM-DD HH:MM or YYYY-MM-DD (user's time zone)", "YYYY-MM-DD HH:MM 或 YYYY-MM-DD（用户时区）")
        return [
            Tool("remember",
                 L("Remember a lasting fact or preference about the user (not a task). Set pinned=true for core facts that should be in every conversation; "
                 "leave details unpinned and look them up with recall. Never store verification codes, passwords, ID numbers or bank accounts.", "记住关于用户的稳定信息或偏好（不是待办）。核心、常用的信息设 pinned=true，会出现在每次对话里；"
                 "细节类信息不 pin，需要时用 recall 查。不要记验证码、密码、证件号、银行账号。"),
                 {"type": "object", "properties": {
                     "content": {"type": "string", "description": L("One complete fact that makes sense on its own", "一句完整、可独立理解的事实")},
                     "category": {"type": "string", "enum": CATEGORIES},
                     "pinned": {"type": "boolean"},
                     "expires": {"type": "string", "description": L("Expiry date YYYY-MM-DD for time-bound facts (e.g. \"appointment next Wednesday\"), archived automatically afterwards; leave out for lasting facts", "有时效的事实填失效日期 YYYY-MM-DD（如「下周三有预约」），到期自动归档；长期事实不填")}},
                  "required": ["content"]}, self.remember),
            Tool("recall", L("Search memories by keywords (space separated, any match) or category; archived=true searches the archive", "按关键词（空格分隔，任一命中）或类别查记忆；archived=true 查已归档的"),
                 {"type": "object", "properties": {"query": {"type": "string"},
                                                   "category": {"type": "string", "enum": CATEGORIES},
                                                   "archived": {"type": "boolean"}}},
                 self.recall),
            Tool("update_memory", L("Change a memory's text, category, pin or expiry date; restore=true brings back an archived one", "修改一条记忆的内容、类别、是否 pin、失效日期；restore=true 恢复已归档的"),
                 {"type": "object", "properties": {
                     "id": {"type": "integer"}, "content": {"type": "string"},
                     "category": {"type": "string", "enum": CATEGORIES}, "pinned": {"type": "boolean"},
                     "expires": {"type": "string", "description": "YYYY-MM-DD"}, "clear_expires": {"type": "boolean"},
                     "restore": {"type": "boolean"}}, "required": ["id"]}, self.update_memory),
            Tool("forget", L(f"Forget memories (archived, recoverable for {ARCHIVE_DAYS} days). More than {BULK_CONFIRM} needs the user's confirmation, then pass confirm=true; "
                           "use permanent=true only if the user clearly asks for complete deletion", f"忘掉记忆（归档，{ARCHIVE_DAYS} 天内可恢复）。超过 {BULK_CONFIRM} 条需要用户确认后传 confirm=true；"
                           "用户明确要求彻底删除才用 permanent=true"),
                 {"type": "object", "properties": {"ids": {"type": "array", "items": {"type": "integer"}},
                                                   "confirm": {"type": "boolean"}, "permanent": {"type": "boolean"}},
                  "required": ["ids"]}, self.forget),
            Tool("track",
                 L("Start following something whose outcome matters over time (a claim, an application, a refund, a reply), not a one-off task. "
                 "keywords match related new email automatically: use specific words (organization, mail domain, project), not generic ones.", "开始跟进一件需要持续关注结果的事（如申诉、申请、退款、等回复），不是一次性待办。"
                 "keywords 用于自动匹配相关新邮件，填具体的词（机构名、邮箱域名、项目名），不要填太泛的词。"),
                 {"type": "object", "properties": {
                     "title": {"type": "string"},
                     "kind": {"type":"string","enum":list(KINDS)},
                     "deadline": {"type":"string","description":L("A definite date YYYY-MM-DD, announced ahead in the morning brief; do not guess", "明确日期 YYYY-MM-DD，用于早报提前提示；不推测")},
                     "keywords": {"type": "array", "items": {"type": "string"}},
                     "status": {"type": "string", "enum": ["open", "waiting"],
                                "description": L("waiting = waiting for someone's reply or a result", "waiting=在等别人回复/结果")},
                     "next_check": {"type": "string", "description": L(f"When to look at it next, {when}", f"下次需要查看的时间 {when}")},
                     "note": {"type": "string", "description": L("Current state", "当前进展")}}, "required": ["title"]}, self.track),
            Tool("update_track", L("Add progress to a follow-up, change its status (closed = finished), next check or keywords", "给跟进事项补充进展、改状态（closed=结束）、改下次查看时间或关键词"),
                 {"type": "object", "properties": {
                     "id": {"type": "integer"}, "note": {"type": "string"},
                     "status": {"type": "string", "enum": ["open", "waiting", "closed"]},
                     "deadline":{"type":"string"}, "next_check": {"type": "string"}, "clear_next_check": {"type": "boolean"},
                     "keywords": {"type": "array", "items": {"type": "string"}}}, "required": ["id"]},
                 self.update_track),
            Tool("list_tracks", L("List follow-ups with recent progress", "列出跟进事项及最近进展"),
                 {"type": "object", "properties": {"include_closed": {"type": "boolean"}}}, self.list_tracks),
        ]

    def jobs(self) -> list[Job]:
        c = self.ctx.config
        return [Job("memory.daily_summary", c.get("summary_cron", "55 23 * * *"), self.summarize_day),
                Job("memory.maintenance", c.get("maintenance_cron", "30 3 * * *"), self.maintenance),
                Job("memory.review", c.get("review_cron", "0 4 * * 0"), self.review)]

    async def cmd_memory(self, args: str) -> str:
        """/memory [keyword] — all memories (📌 = in every conversation), or search
        /memory [关键词] — 查看全部记忆（📌=每次对话都会带上），或按关键词搜索"""
        rows = (await self.recall(args, limit=200))["memories"]
        if not rows:
            return L("No memories yet.", "还没有记忆。") if not args else L("No matching memories.", "没找到相关记忆。")
        return report(f"{'📌' if r['pinned'] else '•'} [{r['id']}] {r['content']}" for r in rows)

    async def cmd_track(self, _: str) -> str:
        """/track — active follow-ups and their latest progress
        /track — 查看跟进中的事项和最近进展"""
        tracks = (await self.list_tracks())["tracks"]
        if not tracks:
            return L("No active follow-ups.", "没有跟进中的事项。")
        out = []
        for t in tracks:
            head = f"[{t['id']}] {t['title']} ({STATUS()[t['status']]}" + (
                L(f", next check {t['next_check']}", f"，下次查看 {t['next_check']}") if t.get("next_check") else "") + ")"
            if t.get("deadline"):
                head += f" · {kind_label(t['kind'])} {t['deadline']}"
            out.append(head + "".join(f"\n   {n['at'][5:16]} {n['note']}" for n in t["notes"][-2:]))
        return report(out)

    def commands(self) -> dict[str, Command]:
        return {"memory": self.cmd_memory, "track": self.cmd_track}


def create() -> MemorySkill:
    return MemorySkill()
