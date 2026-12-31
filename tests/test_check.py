import imaplib

import httpx

from core import check
from tests.test_core import run


def patch_http(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(**kw, transport=httpx.MockTransport(handler)))


def test_llm_needs_tool_calls(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "k-secret")
    msg = {"role": "assistant", "content": "ok"}
    patch_http(monkeypatch, lambda r: httpx.Response(200, json={"choices": [{"message": msg}]}))
    cfg = {"llm": {"model": "m", "base_url": "https://llm.example/v1"}}
    assert run(check.check_llm(cfg))[0] == check.BAD
    msg["tool_calls"] = [{"id": "1", "function": {"name": "ping", "arguments": "{}"}}]
    assert run(check.check_llm(cfg))[0] == check.OK
    assert "model" in run(check.check_llm({}))[2]


def test_telegram_never_shows_token(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "12:secret")
    monkeypatch.setenv("TELEGRAM_OWNER_ID", "7")

    def down(request):
        raise httpx.ConnectError(f"failed {request.url}")
    patch_http(monkeypatch, down)
    r = run(check.check_telegram())
    assert r[0] == check.BAD and "secret" not in str(r)


def test_mailbox(monkeypatch):
    a = {"name": "x", "host": "h", "user_env": "T_USER", "pass_env": "T_PASS"}
    assert check.check_mailbox(a)[0] == check.SKIP
    monkeypatch.setenv("T_USER", "me")
    assert "T_PASS" in check.check_mailbox(a)[2]
    monkeypatch.setenv("T_PASS", "pw-secret")

    class Box:
        def __init__(self, *a, **k): pass
        def login(self, u, p): raise imaplib.IMAP4.error(f"bad {p}")
        def logout(self): pass
    monkeypatch.setattr(imaplib, "IMAP4_SSL", Box)
    r = check.check_mailbox(a)
    assert r[0] == check.BAD and "pw-secret" not in str(r)
