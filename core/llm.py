"""DeepSeek (OpenAI-compatible) chat client with retries and a daily token budget."""
from __future__ import annotations

import asyncio
import logging

import httpx

from core import settings, timeutil
from core.store import Store

log = logging.getLogger(__name__)


class LLMError(Exception):
    pass


class BudgetExceeded(LLMError):
    pass


class LLM:
    def __init__(self, store: Store, api_key: str, base_url: str = "https://api.deepseek.com",
                 model: str = "deepseek-flash", daily_token_limit: int = 1_000_000, timeout: float = 90):
        self.store = store
        self.api_key = api_key
        self._model = model
        self._limit = daily_token_limit
        self.http = httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=timeout,
                                      headers={"Authorization": f"Bearer {api_key}"})

    @property
    def model(self) -> str:
        return settings.get(self.store, "llm.model", self._model)

    @property
    def daily_token_limit(self) -> int:
        return int(settings.get(self.store, "llm.daily_token_limit", self._limit))

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def used_today(self) -> int:
        r = self.store.one("SELECT prompt_tokens+completion_tokens AS t FROM llm_usage WHERE day=?",
                           (timeutil.now().date().isoformat(),))
        return r["t"] if r else 0

    def _record(self, usage: dict) -> None:
        self.store.execute(
            "INSERT INTO llm_usage(day,prompt_tokens,completion_tokens,cache_hit_tokens,calls) VALUES(?,?,?,?,1) "
            "ON CONFLICT(day) DO UPDATE SET prompt_tokens=prompt_tokens+excluded.prompt_tokens, "
            "completion_tokens=completion_tokens+excluded.completion_tokens, "
            "cache_hit_tokens=cache_hit_tokens+excluded.cache_hit_tokens, calls=calls+1",
            (timeutil.now().date().isoformat(), usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0),
             usage.get("prompt_cache_hit_tokens", 0)))

    async def chat(self, messages: list[dict], tools: list[dict] | None = None,
                   temperature: float = 0.3, json_mode: bool = False) -> dict:
        """Return the assistant message dict ({role, content, tool_calls?}).
        json_mode asks for a JSON object reply (the prompt must mention JSON)."""
        if not self.configured:
            raise LLMError("DEEPSEEK_API_KEY 未配置")
        if self.used_today() >= self.daily_token_limit:
            raise BudgetExceeded(f"今日 token 已达上限 {self.daily_token_limit}")
        body: dict = {"model": self.model, "messages": messages, "temperature": temperature}
        if json_mode and self.model == "deepseek-flash":
            body["thinking"] = {"type":"disabled"}
        if tools:
            body["tools"] = tools
            if tools[0].get("type", "").startswith("deepseek_"):
                body.update(thinking={"type":"disabled"}, max_tokens=650)
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        last = ""
        for attempt in range(3):
            if attempt:
                await asyncio.sleep(2 ** attempt * 2)
            try:
                r = await self.http.post("/chat/completions", json=body)
            except httpx.HTTPError as e:
                last = f"{type(e).__name__}: {e}"
                log.warning("LLM call failed (attempt %d): %s", attempt + 1, last)
                continue
            if r.status_code == 200:
                data = r.json()
                self._record(data.get("usage", {}))
                return data["choices"][0]["message"]
            last = f"HTTP {r.status_code}"
            log.warning("LLM call failed (attempt %d): %s", attempt + 1, last)
            if r.status_code < 500 and r.status_code != 429:  # auth / bad request: retry won't help
                break
        raise LLMError(last)

    async def transcribe(self, data: bytes) -> str:
        import os
        key = os.getenv("SECRETARY_ASR_KEY")
        if not settings.enabled(self.store, "voice") or not key or len(data) > 1048576:
            raise LLMError("语音未启用或超限")
        try:
            async with httpx.AsyncClient(timeout=35) as client:
                r = await client.post("https://api.openai.com/v1/audio/transcriptions",
                                      headers={"Authorization": "Bearer " + key},
                                      files={"file": ("voice.ogg", data, "audio/ogg")},
                                      data={"model": "gpt-4o-mini-transcribe"})
                r.raise_for_status()
                return r.json()["text"].strip()[:3000]
        except (httpx.HTTPError, KeyError, ValueError):
            raise LLMError("语音识别失败") from None

    async def close(self) -> None:
        await self.http.aclose()
