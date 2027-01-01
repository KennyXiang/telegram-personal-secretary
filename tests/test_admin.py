import asyncio
import socket

import httpx

from core import settings
from core.app import App


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_admin(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRETARY_DATA_DIR", str(tmp_path))
    port = free_port()
    cfg = {"app": {"language": "zh"}, "admin": {"enabled": True, "port": port}, "skills": {"enabled": ["todo", "obsidian", "memory", "briefing", "chat"]}}

    async def main():
        app = App(cfg, dry_run=True)
        await app.setup()
        base = f"http://127.0.0.1:{port}"
        H = {"X-Secretary": "1"}

        def calls():
            with httpx.Client(base_url=base, timeout=10) as c:
                assert "Telegram Personal Secretary" in c.get("/").text
                assert c.get("/api/overview", headers={"Host": "evil.com"}).status_code == 403
                assert c.post("/api/tool/add_task", json={"text": "x"}).status_code == 403  # no X-Secretary
                o = c.get("/api/overview").json()
                assert "todo.fire_reminders" in [j["name"] for j in o["jobs"]]
                assert c.post("/api/tool/add_task", json={"text": "买牛奶"}, headers=H).json()["added"]["text"] == "买牛奶"
                assert c.post("/api/tool/list_tasks", json={}, headers=H).json()["tasks"][0]["text"] == "由助手代写：买牛奶"
                assert c.post("/api/tool/obsidian_status", json={}, headers=H).json()["conflicts"] == []
                c.post("/api/tool/remember", json={"content": "喜欢阅读", "pinned": True}, headers=H)
                keys = {s["key"]: s for s in c.get("/api/settings").json()}
                assert "persona" in keys and keys["cron.briefing.morning"]["default"] == "0 8 * * *"
                assert c.put("/api/settings", json={"cron.briefing.morning": "nope"}, headers=H).status_code == 400
                c.put("/api/settings", json={"cron.briefing.morning": "30 7 * * *", "persona": "只说一句话",
                                            "llm.daily_token_limit": "5000"}, headers=H)
                c.put("/api/settings", json={"llm.daily_token_limit": ""}, headers=H)  # back to default
                assert c.get("/api/nope").status_code == 404
            return True

        assert await asyncio.to_thread(calls)
        assert app.scheduler.jobs["briefing.morning"].cron == "30 7 * * *"
        assert app.llm.daily_token_limit == 1_000_000
        sp = app.brain.system_prompt()
        assert "只说一句话" in sp and "喜欢阅读" in sp and "{persona}" not in sp
        assert settings.get(app.store, "cron.briefing.morning") == "30 7 * * *"
        app.admin.stop()

    asyncio.run(main())
