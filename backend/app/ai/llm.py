"""Language models behind one interface. Free services run out or get busy, so several stand in for each other."""

import asyncio
import re
import time
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Any, TypeVar

import structlog
from pydantic import BaseModel, ValidationError

from app.core.config import get_settings

log = structlog.get_logger()
T = TypeVar("T", bound=BaseModel)
TIMEOUT_SECONDS = 45  # For a whole answer.
GROQ_URL = "https://api.groq.com/openai/v1"
CLOUDFLARE_URL = "https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1"
MISTRAL_URL = "https://api.mistral.ai/v1"
LOCAL_REPLY_SECONDS = 100  # A model on a laptop reads the sources for about 40 seconds before it writes.
FIRST_REPLY_SECONDS = 7  # A model that is slower than this is busy; the next one is asked.
COOLDOWN_SECONDS = 45
LONGEST_WAIT_SECONDS = 20  # Free plans count words per minute, so waiting a little often helps.
LONGEST_REST_SECONDS = 1800
SLOW_COOLDOWN_SECONDS = 300  # A model that hangs costs the reader time, so it rests longer.


FAST_ORDER = ["fast", "groq_fast", "groq_backup", "groq", "cloudflare", "backup", "main", "mistral"]
# Gemini writes better Tamil, and nobody is watching a cursor while it does.
WRITER_ORDER = ["main", "fast", "backup", "groq", "cloudflare", "groq_backup", "mistral", "custom"]
MAIN_ORDER = ["groq", "cloudflare", "fast", "groq_backup", "backup", "main", "groq_fast", "mistral", "custom"]


class LLMUnavailable(Exception):
    """No configured model could answer."""


class LLMProvider(ABC):
    name: str
    patience: float | None = None  # How long its first words may take, when that differs from the others.

    @abstractmethod
    async def generate_json(
        self, system_prompt: str, user_prompt: str, response_schema: type[T], temperature: float = 0.0
    ) -> T: ...

    @abstractmethod
    def stream_text(self, system_prompt: str, user_prompt: str, temperature: float = 0.1) -> AsyncIterator[str]: ...

    async def generate_text(self, system_prompt: str, user_prompt: str, temperature: float = 0.1) -> str:
        return "".join([part async for part in self.stream_text(system_prompt, user_prompt, temperature)])


class GeminiProvider(LLMProvider):
    def __init__(self, api_key: str, model: str) -> None:
        from google import genai
        from google.genai import types

        self.name, self.model, self._types = model, model, types
        options = types.HttpOptions(timeout=TIMEOUT_SECONDS * 1000)
        self._client = genai.Client(api_key=api_key, http_options=options)

    def _config(self, system_prompt: str, temperature: float, **more: Any) -> Any:
        thinking = self._types.ThinkingConfig(thinking_level=self._types.ThinkingLevel.LOW)
        return self._types.GenerateContentConfig(
            system_instruction=system_prompt, temperature=temperature, thinking_config=thinking, **more
        )

    async def generate_json(
        self, system_prompt: str, user_prompt: str, response_schema: type[T], temperature: float = 0.0
    ) -> T:
        config = self._config(
            system_prompt,
            temperature,
            response_mime_type="application/json",
            response_json_schema=response_schema.model_json_schema(),
        )
        response = await self._client.aio.models.generate_content(model=self.model, contents=user_prompt, config=config)
        return response_schema.model_validate_json(response.text or "")

    async def stream_text(self, system_prompt: str, user_prompt: str, temperature: float = 0.1) -> AsyncIterator[str]:
        config = self._config(system_prompt, temperature)
        stream = await self._client.aio.models.generate_content_stream(
            model=self.model, contents=user_prompt, config=config
        )
        async for part in stream:
            if part.text:
                yield part.text


class OpenAICompatProvider(LLMProvider):
    """Groq, Ollama and anything else that speaks the same protocol."""

    def __init__(
        self, base_url: str, api_key: str, model: str, timeout: float = TIMEOUT_SECONDS, **options: Any
    ) -> None:
        from openai import AsyncOpenAI

        self.name, self.model, self.options = model, model, options
        self._client = AsyncOpenAI(base_url=base_url, api_key=api_key or "not-needed", timeout=timeout, max_retries=0)

    @staticmethod
    def _messages(system_prompt: str, user_prompt: str) -> Any:
        return [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}]

    async def generate_json(
        self, system_prompt: str, user_prompt: str, response_schema: type[T], temperature: float = 0.0
    ) -> T:
        schema: Any = {
            "type": "json_schema",
            "json_schema": {"name": "result", "schema": response_schema.model_json_schema()},
        }
        response = await self._client.chat.completions.create(
            model=self.model,
            messages=self._messages(system_prompt, user_prompt),
            temperature=temperature,
            response_format=schema,
            **self.options,
        )
        return response_schema.model_validate_json(response.choices[0].message.content or "")

    async def stream_text(self, system_prompt: str, user_prompt: str, temperature: float = 0.1) -> AsyncIterator[str]:
        stream = await self._client.chat.completions.create(
            model=self.model,
            messages=self._messages(system_prompt, user_prompt),
            temperature=temperature,
            stream=True,
            **self.options,
        )
        async for part in stream:
            if part.choices and (text := part.choices[0].delta.content):
                yield text


def _rest_seconds(error: Exception) -> float:
    if isinstance(error, TimeoutError):
        return SLOW_COOLDOWN_SECONDS
    if getattr(error, "status_code", None) in (401, 402, 403):
        return LONGEST_REST_SECONDS  # A key or plan that is refused won't work a minute later.
    # Gemini names the wait only in its message. For a used up daily allowance that is hours, not a minute.
    if delay := re.search(r"'retryDelay': '(\d+)(?:\.\d+)?s'", str(error)):
        return min(int(delay[1]) + 1, LONGEST_REST_SECONDS)
    headers = getattr(getattr(error, "response", None), "headers", None) or {}
    try:
        return min(float(headers.get("retry-after", COOLDOWN_SECONDS)), SLOW_COOLDOWN_SECONDS)
    except (TypeError, ValueError):
        return COOLDOWN_SECONDS


class FallbackLLM(LLMProvider):
    """Tries each model in turn. One that failed rests for as long as it asked for, or about a minute."""

    def __init__(
        self, providers: list[LLMProvider], resting: dict[str, float], patience: float = FIRST_REPLY_SECONDS
    ) -> None:
        self.name, self.providers, self._resting, self._patience = "fallback", providers, resting, patience

    async def _turns(self) -> AsyncIterator[LLMProvider]:
        """Every model that is ready, then the first one to become ready again, if that is soon."""
        for provider in self.providers:
            if self._resting.get(provider.name, 0) <= time.monotonic():
                yield provider
        if self.providers:
            soonest = min(self.providers, key=lambda provider: self._resting.get(provider.name, 0))
            wait = self._resting.get(soonest.name, 0) - time.monotonic()
            if wait <= LONGEST_WAIT_SECONDS:
                await asyncio.sleep(max(wait, 0))
                yield soonest

    def _failed(self, provider: LLMProvider, error: Exception) -> None:
        code = getattr(error, "code", None) or getattr(error, "status_code", None)
        # A badly formed reply says nothing about the next request.
        rest = 0 if isinstance(error, ValidationError) else _rest_seconds(error)
        self._resting[provider.name] = time.monotonic() + rest
        log.warning("llm_failed", model=provider.name, error=type(error).__name__, status=code, rest=round(rest))

    async def generate_json(
        self, system_prompt: str, user_prompt: str, response_schema: type[T], temperature: float = 0.0
    ) -> T:
        async for provider in self._turns():
            try:
                async with asyncio.timeout(provider.patience or self._patience):
                    return await provider.generate_json(system_prompt, user_prompt, response_schema, temperature)
            except Exception as error:
                self._failed(provider, error)
        raise LLMUnavailable

    async def stream_text(self, system_prompt: str, user_prompt: str, temperature: float = 0.1) -> AsyncIterator[str]:
        async for provider in self._turns():
            started = False
            try:
                stream = provider.stream_text(system_prompt, user_prompt, temperature)
                async with asyncio.timeout(provider.patience or self._patience):
                    first = await anext(stream, None)
                if first is None:
                    raise ValueError("empty reply")
                started = True
                yield first
                async for part in stream:
                    yield part
                return
            except Exception as error:
                self._failed(provider, error)
                if started:  # Another model would start the answer again.
                    raise LLMUnavailable from error
        raise LLMUnavailable


@lru_cache
def _providers() -> tuple[dict[str, LLMProvider], dict[str, float]]:
    settings, found = get_settings(), {}
    if key := settings.gemini_api_key.get_secret_value():
        found["main"] = GeminiProvider(key, settings.llm_model)
        found["fast"] = GeminiProvider(key, settings.llm_fast_model)
        found["backup"] = GeminiProvider(key, settings.llm_backup_model)
    providers: dict[str, LLMProvider] = dict(found)
    if key := settings.groq_api_key.get_secret_value():
        providers["groq"] = OpenAICompatProvider(GROQ_URL, key, settings.groq_model, reasoning_effort="low")
        providers["groq_fast"] = OpenAICompatProvider(GROQ_URL, key, settings.groq_fast_model, reasoning_effort="low")
        providers["groq_backup"] = OpenAICompatProvider(GROQ_URL, key, settings.groq_backup_model)
    if (key := settings.cloudflare_api_token.get_secret_value()) and settings.cloudflare_account_id:
        address = CLOUDFLARE_URL.format(account=settings.cloudflare_account_id)
        providers["cloudflare"] = OpenAICompatProvider(address, key, settings.cloudflare_model, reasoning_effort="low")
    if key := settings.mistral_api_key.get_secret_value():
        providers["mistral"] = OpenAICompatProvider(MISTRAL_URL, key, settings.mistral_model)
    if settings.llm_base_url:
        providers["custom"] = OpenAICompatProvider(
            settings.llm_base_url,
            settings.llm_api_key.get_secret_value(),
            settings.llm_local_model or settings.llm_model,
            timeout=LOCAL_REPLY_SECONDS,
            reasoning_effort="none",
        )
        providers["custom"].patience = LOCAL_REPLY_SECONDS
    return providers, {}


def get_llm(fast: bool = False, *, writer: bool = False, patience: float = FIRST_REPLY_SECONDS) -> LLMProvider:
    order = WRITER_ORDER if writer else FAST_ORDER if fast else MAIN_ORDER
    if get_settings().llm_provider == "openai_compat":
        order = ["custom", *(name for name in order if name != "custom")]
    providers, resting = _providers()
    return FallbackLLM([providers[name] for name in order if name in providers], resting, patience)
