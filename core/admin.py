"""Admin web UI (DESIGN.md D12). stdlib http.server in a background thread; every request is executed
as a coroutine on the main event loop, so all DB access stays on one thread.

Reach it only through an SSH tunnel: docker publishes the port on the server's 127.0.0.1 only.
Defense in depth against other websites in the owner's browser (CSRF / DNS rebinding):
- the Host header must be localhost/127.0.0.1
- every non-GET request must carry the header "X-Secretary: 1" (a cross-site page cannot set it without
  a CORS preflight, which we never approve)

Edits go through the skills' own tools (POST /api/tool/<name>) so validation and the audit log are shared.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlparse

from croniter import croniter

from core import settings, timeutil
from core.i18n import L, language

if TYPE_CHECKING:
    from core.app import App

log = logging.getLogger(__name__)
HTML = Path(__file__).with_name("admin.html")
ALLOWED_HOSTS = {"localhost", "127.0.0.1"}


def page() -> str:
    """admin.html holds every text as ⟦English¦中文⟧; keep the side for the current language."""
    side = 2 if language() == "zh" else 1
    return re.sub(r"⟦([^¦⟧]*)¦([^⟧]*)⟧", lambda m: m[side], HTML.read_text(encoding="utf-8"))


class HttpError(Exception):
    def __init__(self, code: int, msg: str):
        super().__init__(msg)
        self.code = code


class Admin:
    def __init__(self, app: "App", host: str, port: int):
        self.app = app
        self.host, self.port = host, port
        self.loop: asyncio.AbstractEventLoop | None = None
        self.server: ThreadingHTTPServer | None = None

    # --- lifecycle ---------------------------------------------------------------
    def start(self) -> None:
        self.loop = asyncio.get_running_loop()
        admin = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):  # keep request lines out of the INFO log
                log.debug("admin %s", fmt % args)

            def do_GET(self):
                admin.handle(self, "GET")

            def do_POST(self):
                admin.handle(self, "POST")

            def do_PUT(self):
                admin.handle(self, "PUT")

            def do_DELETE(self):
                admin.handle(self, "DELETE")

        self.server = ThreadingHTTPServer((self.host, self.port), Handler)
        threading.Thread(target=self.server.serve_forever, name="admin", daemon=True).start()
        log.info("admin UI on %s:%d (tunnel only)", self.host, self.port)

    def stop(self) -> None:
        if self.server:
            self.server.shutdown()

    # --- request plumbing ------------------------------------------------------------
    def handle(self, req: BaseHTTPRequestHandler, method: str) -> None:
        try:
            host = (req.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            if host not in ALLOWED_HOSTS:
                raise HttpError(403, "forbidden host")
            if method != "GET" and req.headers.get("X-Secretary") != "1":
                raise HttpError(403, "missing X-Secretary header")
            url = urlparse(req.path)
            if method == "GET" and url.path in ("/", "/index.html"):
                return self._send(req, 200, page().encode(), "text/html; charset=utf-8")
            length = int(req.headers.get("Content-Length") or 0)
            body = json.loads(req.rfile.read(length) or b"{}") if length else {}
            fut = asyncio.run_coroutine_threadsafe(
                self.route(method, url.path, {k: v[0] for k, v in parse_qs(url.query).items()}, body), self.loop)
            result = fut.result(timeout=120)
            self._send(req, 200, json.dumps(result, ensure_ascii=False, default=str).encode(), "application/json")
        except HttpError as e:
            self._send(req, e.code, json.dumps({"error": str(e)}).encode(), "application/json")
        except (ValueError, KeyError, TypeError) as e:
            self._send(req, 400, json.dumps({"error": str(e)}, ensure_ascii=False).encode(), "application/json")
        except Exception as e:  # noqa: BLE001
            log.exception("admin request failed")
            self._send(req, 500, json.dumps({"error": str(e)}, ensure_ascii=False).encode(), "application/json")

    @staticmethod
    def _send(req: BaseHTTPRequestHandler, code: int, data: bytes, ctype: str) -> None:
        req.send_response(code)
        req.send_header("Content-Type", ctype)
        req.send_header("Content-Length", str(len(data)))
        req.send_header("Cache-Control", "no-store")
        req.send_header("X-Frame-Options", "DENY")
        req.end_headers()
        req.wfile.write(data)

    async def route(self, method: str, path: str, query: dict, body: dict) -> Any:
        parts = [p for p in path.split("/") if p][1:]  # drop "api"
        if not path.startswith("/api/") or not parts:
            raise HttpError(404, "not found")
        head, rest = parts[0], parts[1:]
        if method == "GET" and head == "overview":
            return self.overview()
        if method == "POST" and head == "tool" and rest:
            return json.loads(await self.app.tools.call(rest[0], body))
        if head == "decisions" and method == "GET":
            return self.app.store.all("SELECT at, kind, reason FROM decisions ORDER BY id DESC LIMIT 80")
        if head == "freeze" and method == "POST":
            self.app.store.execute("UPDATE memories SET frozen=? WHERE id=?", (int(bool(body["value"])), int(body["id"])))
            return {"ok": True}
        if head == "settings":
            return self.get_settings() if method == "GET" else self.put_settings(body)
        if head == "summaries":
            if method == "DELETE" and rest:
                self.app.store.execute("DELETE FROM daily_summaries WHERE day=?", (rest[0],))
                return {"deleted": rest[0]}
            return self.app.store.all("SELECT day, summary FROM daily_summaries ORDER BY day DESC LIMIT 60")
        if method == "GET" and head == "audit":
            return self.app.store.all("SELECT ts, skill, tool, ok, args, result FROM audit ORDER BY id DESC LIMIT ?",
                                      (int(query.get("limit", 50)),))
        raise HttpError(404, "not found")

    # --- views -------------------------------------------------------------------------
    def overview(self) -> dict:
        from core.app import rss_mib
        a, s = self.app, self.app.store
        jobs = {r["name"]: r for r in s.all("SELECT * FROM jobs_state")}
        return {
            "uptime_s": int(time.time() - a.started),
            "rss_mib": round(rss_mib(), 1),
            "model": a.llm.model,
            "token_limit": a.llm.daily_token_limit,
            "token_today": a.llm.used_today(),
            "usage": s.all("SELECT * FROM llm_usage ORDER BY day DESC LIMIT 30"),
            "skills": [x.name for x in a.skills],
            "channels": [c.name for c in a.channels],
            "tools": a.tools.names(),
            "jobs": [{"name": j.name, "cron": j.cron,
                      "next": timeutil.fmt(a.scheduler._next.get(j.name)),
                      "last_run": timeutil.fmt(jobs.get(j.name, {}).get("last_run")),
                      "ok": jobs.get(j.name, {}).get("last_ok"),
                      "error": jobs.get(j.name, {}).get("last_error")} for j in a.scheduler.jobs.values()],
            "now": timeutil.fmt(timeutil.now()),
        }

    def _defaults(self) -> dict[str, Any]:
        from core.brain import persona_file
        a = self.app
        d: dict[str, Any] = {**settings.DEFAULTS,
            "persona": persona_file().read_text(encoding="utf-8") if persona_file().exists() else "",
            "language": a.default_language, "llm.model": a.llm._model, "llm.daily_token_limit": a.llm._limit}
        for skill in a.skills:
            d.update(skill.setting_defaults())
        d.update({f"cron.{n}": c for n, c in a.cron_defaults.items()})
        return d

    def get_settings(self) -> list[dict]:
        defaults = self._defaults()
        return [{"key": k, "label": settings.label(k), "type": typ, "help": settings.help_text(k), "default": defaults[k],
                 "value": settings.get(self.app.store, k, defaults[k])}
                for k, (_, typ, _) in settings.SETTINGS.items() if k in defaults]

    def put_settings(self, body: dict) -> list[dict]:
        defaults = self._defaults()
        for key, value in body.items():
            if key not in defaults:
                raise ValueError(L(f"unknown or disabled setting: {key}", f"未知或未启用的设置: {key}"))
            typ = settings.SETTINGS[key][1]
            if value in (None, ""):
                value = None
            elif typ in ("int", "float"):
                value = int(value) if typ == "int" else float(value)
                if value <= 0:
                    raise ValueError(L("must be a positive number", "必须是正数"))
            elif typ == "bool":
                value = bool(value)
            elif typ == "list":
                value = [v.strip() for v in (value if isinstance(value, list) else str(value).splitlines()) if v.strip()]
            elif typ == "cron" and not croniter.is_valid(str(value)):
                raise ValueError(L(f"invalid cron expression: {value}", f"cron 表达式无效: {value}"))
            if key == "language":
                self.app.switch_language(value)
                continue
            if typ == "cron":
                self.app.scheduler.set_cron(key[len("cron."):], value or defaults[key])
            settings.put(self.app.store, key, value)
        return self.get_settings()
