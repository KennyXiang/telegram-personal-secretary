"""Client for any OpenAI-compatible chat API, with retries and a daily token budget."""
from __future__ import annotations

import asyncio
import logging
import re

import httpx

from core import settings, timeutil
from core.store import Store
from core.i18n import L

log = logging.getLogger(__name__)
DEFAULT_BASE_URL = "https://api.openai.com/v1"
OPTIONAL = ("response_format", "temperature")  # not every compatible server or model accepts these


class LLMError(Exception):
    pass


class BudgetExceeded(LLMError):
    pass


class LLM:
    def __init__(self, store: Store, api_key: str, base_url: str = DEFAULT_BASE_URL,
                 model: str = "", daily_token_limit: int = 1_000_000, timeout: float = 90,
                 vision: bool = False, extra_body: dict | None = None, asr: dict | None = None):
        self.store = store
        self.api_key = api_key
        self._model = model
        self._limit = daily_token_limit
        self.vision = vision                # the model accepts image_url content
        self.extra_body = extra_body or {}  # provider-specific request fields
        self.asr = asr or {}                # {api_key, base_url, model} for voice transcription
        self._unsupported: set[str] = set()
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
        return bool(self.api_key and self.model)

    @property
    def voice_ready(self) -> bool:
        return bool(self.asr.get("api_key") and self.asr.get("model"))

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
             (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0))

    async def chat(self, messages: list[dict], tools: list[dict] | None = None,
                   temperature: float = 0.3, json_mode: bool = False) -> dict:
        """Return the assistant message dict ({role, content, tool_calls?}).
        json_mode asks for a JSON object reply (the prompt must mention JSON)."""
        if not self.configured:
            raise LLMError(L("LLM_API_KEY or the model name is not configured", "未配置 LLM_API_KEY 或模型名"))
        if self.used_today() >= self.daily_token_limit:
            raise BudgetExceeded(L(f"Daily limit of {self.daily_token_limit} tokens reached", f"今日 token 已达上限 {self.daily_token_limit}"))
        body: dict = {"model": self.model, "messages": messages, "temperature": temperature}
        if tools:
            body["tools"] = tools
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        for key in self._unsupported:
            body.pop(key, None)
        body.update(self.extra_body)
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
                self._record(data.get("usage") or {})
                message = data["choices"][0]["message"]
                if json_mode and message.get("content"):  # some models wrap JSON in a code fence
                    message["content"] = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", message["content"])
                return message
            if r.status_code in (400, 422):
                rejected = [k for k in OPTIONAL if k in body and k not in self.extra_body and k in r.text]
                if rejected:  # drop what this model rejects, and remember it
                    log.info("model does not accept %s, retrying without", ", ".join(rejected))
                    self._unsupported.update(rejected)
                    for key in rejected:
                        body.pop(key)
                    continue
            last = f"HTTP {r.status_code}"
            log.warning("LLM call failed (attempt %d): %s", attempt + 1, last)
            if r.status_code < 500 and r.status_code != 429:  # auth / bad request: retry won't help
                break
        raise LLMError(last)

    async def transcribe(self, data: bytes) -> str:
        if not settings.enabled(self.store, "voice") or not self.voice_ready or len(data) > 1048576:
            raise LLMError(L("Voice is off or the recording is too large", "语音未启用或超限"))
        try:
            async with httpx.AsyncClient(timeout=35) as client:
                r = await client.post((self.asr.get("base_url") or DEFAULT_BASE_URL).rstrip("/") + "/audio/transcriptions",
                                      headers={"Authorization": "Bearer " + self.asr["api_key"]},
                                      files={"file": ("voice.ogg", data, "audio/ogg")},
                                      data={"model": self.asr["model"]})
                r.raise_for_status()
                return r.json()["text"].strip()[:3000]
        except (httpx.HTTPError, KeyError, ValueError):
            raise LLMError(L("Speech recognition failed", "语音识别失败")) from None

    async def close(self) -> None:
        await self.http.aclose()
