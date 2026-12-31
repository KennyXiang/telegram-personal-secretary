import json

import httpx
import pytest

from core.llm import LLM, LLMError
from tests.test_core import env, run  # noqa: F401


def client(store, handler, **kw):
    llm = LLM(store, "key", "https://llm.example/v1/", "some-model", **kw)
    llm.http = httpx.AsyncClient(base_url="https://llm.example/v1", transport=httpx.MockTransport(handler),
                                 headers=llm.http.headers)
    return llm


def ok(content, usage=None):
    return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": content}}], "usage": usage})


def test_standard_request_and_usage(env):
    seen = []

    def handler(req):
        assert req.url.path == "/v1/chat/completions" and req.headers["authorization"] == "Bearer key"
        seen.append(json.loads(req.content))
        return ok("hi", {"prompt_tokens": 7, "completion_tokens": 3, "prompt_tokens_details": {"cached_tokens": 4}})
    llm = client(env[0], handler, extra_body={"seed": 1})
    assert run(llm.chat([{"role": "user", "content": "x"}]))["content"] == "hi"
    assert set(seen[0]) == {"model", "messages", "temperature", "seed"} and seen[0]["model"] == "some-model"
    assert llm.used_today() == 10 and env[0].one("SELECT cache_hit_tokens c FROM llm_usage")["c"] == 4


def test_rejected_options_are_dropped_and_remembered(env, monkeypatch):
    async def no_wait(_):
        pass
    monkeypatch.setattr("core.llm.asyncio.sleep", no_wait)
    seen = []

    def handler(req):
        body = json.loads(req.content)
        seen.append(set(body))
        for key in ("temperature", "response_format"):
            if key in body:
                return httpx.Response(400, json={"error": {"message": f"Unsupported parameter: {key}"}})
        return ok("```json\n{\"a\": 1}\n```")
    llm = client(env[0], handler)
    for _ in range(2):
        assert json.loads(run(llm.chat([{"role": "user", "content": "json"}], json_mode=True))["content"]) == {"a": 1}
    assert len(seen) == 4 and seen[-1] == {"model", "messages"}


def test_needs_key_and_model(env):
    for llm in (LLM(env[0], "", model="m"), LLM(env[0], "key")):
        assert not llm.configured
        with pytest.raises(LLMError):
            run(llm.chat([]))
