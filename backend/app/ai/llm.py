"""Language models behind one interface. Free services run out or get busy, so several stand in for each other."""

import asyncio
import base64
import re
import time
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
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
FIRST_REPLY_SECONDS = 7  # After this the next model is asked, as it is often quicker.
LONG_REPLY_SECONDS = 25  # The wait when the others are slow as well or used up.
MOST_SLOW = 2  # So many slow models in one question, and the rest get the long wait at once.
COOLDOWN_SECONDS = 45
LONGEST_WAIT_SECONDS = 20  # Free plans count words per minute, so waiting a little often helps.
LONGEST_REST_SECONDS = 1800
SLOW_SECONDS = 60  # A slow model is asked last for so long. It is never left out, because slow is not broken.


FAST_ORDER = ["fast", "groq_fast", "groq_backup", "groq", "cloudflare", "backup", "main", "mistral"]
# Gemini writes better Tamil, and nobody is watching a cursor while it does.
WRITER_ORDER = ["main", "fast", "backup", "groq", "cloudflare", "groq_backup", "mistral", "custom"]
# Only models that solve examination problems well. Measured on problems with known answers: the smaller ones make
# mistakes, and more thinking made the one of Cloudflare slower but not better.
CAREFUL_ORDER = ["groq_careful", "cloudflare_careful", "main"]
# Others than the writers, because a model seldom sees its own mistake.
# Free models that can see. They read a printed question whose formulas or figure the text has lost.
PICTURE_ORDER = ["fast", "groq_eyes", "backup", "main"]
REVIEW_ORDER = ["fast", "groq_backup", "backup", "groq_fast"]
THINKING: dict[str, Any] = {"max_completion_tokens": 4500, "timeout": 90, "reasoning_effort": "medium"}
BRIEFLY = {**THINKING, "reasoning_effort": "low"}
# Groq counts the longest possible reply against the 8000 tokens a minute, and a lesson has a long prompt.
LESSON: dict[str, Any] = {**THINKING, "max_completion_tokens": 4500}
LONGEST_REPLY = 2048  # Without a number Cloudflare stops after 256 tokens, in the middle of the answer.
LESSON_ORDER = ["groq_lesson", "cloudflare_careful", "main", "fast", "groq_backup", "backup", "groq_fast", "custom"]
CAREFUL_REPLY_SECONDS = 30  # They write nothing while they think.
MAIN_ORDER = ["groq", "cloudflare", "fast", "groq_backup", "backup", "main", "groq_fast", "mistral", "custom"]


class LLMUnavailable(Exception):
    """No configured model could answer."""


def compact_schema(model: type[BaseModel]) -> dict[str, Any]:
    """The shape of a reply in few words. It is sent with every question and counts against the free allowance.

    Fields that may be null are simply left out by the models, which also makes their replies short."""

    def cut(node: Any) -> Any:
        if isinstance(node, list):
            return [cut(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "anyOf" in node:
            kinds = [item for item in node["anyOf"] if item.get("type") != "null"]
            if len(kinds) == 1:
                return cut({**{key: value for key, value in node.items() if key != "anyOf"}, **kinds[0]})
        kept = {key: value for key, value in node.items() if key not in ("title", "default", "description")}
        if isinstance(node.get("properties"), dict):  # A field may itself be called "title".
            kept["properties"] = {name: cut(value) for name, value in node["properties"].items()}
        return {key: value if key == "properties" else cut(value) for key, value in kept.items()}

    return dict(cut(model.model_json_schema()))


class LLMProvider(ABC):
    name: str
    patience: float | None = None  # How long its first words may take, when that differs from the others.

    @abstractmethod
    async def generate_json(
        self, system_prompt: str, user_prompt: str, response_schema: type[T], temperature: float = 0.0
    ) -> T: ...

    @abstractmethod
    def stream_text(self, system_prompt: str, user_prompt: str, temperature: float = 0.1) -> AsyncIterator[str]: ...

    async def read_pictures(
        self, system_prompt: str, user_prompt: str, pictures: Sequence[bytes], response_schema: type[T]
    ) -> T:
        """PNG pictures and a request about them."""
        raise NotImplementedError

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
        return await self._json(system_prompt, user_prompt, response_schema, temperature)

    async def read_pictures(
        self, system_prompt: str, user_prompt: str, pictures: Sequence[bytes], response_schema: type[T]
    ) -> T:
        shown = [self._types.Part.from_bytes(data=picture, mime_type="image/png") for picture in pictures]
        return await self._json(system_prompt, [*shown, user_prompt], response_schema, 0.0)

    async def _json(self, system_prompt: str, contents: Any, response_schema: type[T], temperature: float) -> T:
        config = self._config(
            system_prompt,
            temperature,
            response_mime_type="application/json",
            response_json_schema=response_schema.model_json_schema(),
        )
        response = await self._client.aio.models.generate_content(model=self.model, contents=contents, config=config)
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
    def _messages(system_prompt: str, user_prompt: Any) -> Any:
        return [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}]

    async def generate_json(
        self, system_prompt: str, user_prompt: str, response_schema: type[T], temperature: float = 0.0
    ) -> T:
        return await self._json(system_prompt, user_prompt, response_schema, temperature)

    async def read_pictures(
        self, system_prompt: str, user_prompt: str, pictures: Sequence[bytes], response_schema: type[T]
    ) -> T:
        shown = [f"data:image/png;base64,{base64.b64encode(picture).decode()}" for picture in pictures]
        content = [{"type": "image_url", "image_url": {"url": address}} for address in shown]
        return await self._json(system_prompt, [*content, {"type": "text", "text": user_prompt}], response_schema, 0.0)

    async def _json(self, system_prompt: str, content: Any, response_schema: type[T], temperature: float) -> T:
        schema: Any = {
            "type": "json_schema",
            "json_schema": {"name": "result", "schema": compact_schema(response_schema)},
        }
        longest = getattr(response_schema, "LONGEST_REPLY", self.options.get("max_completion_tokens", LONGEST_REPLY))
        response = await self._client.chat.completions.create(
            model=self.model,
            messages=self._messages(system_prompt, content),
            temperature=temperature,
            response_format=schema,
            **{**self.options, "max_completion_tokens": longest},
        )
        return response_schema.model_validate_json(response.choices[0].message.content or "")

    async def stream_text(self, system_prompt: str, user_prompt: str, temperature: float = 0.1) -> AsyncIterator[str]:
        stream = await self._client.chat.completions.create(
            model=self.model,
            messages=self._messages(system_prompt, user_prompt),
            temperature=temperature,
            stream=True,
            **{"max_completion_tokens": LONGEST_REPLY, **self.options},
        )
        async for part in stream:
            if part.choices and (text := part.choices[0].delta.content):
                yield text
            if part.choices and part.choices[0].finish_reason == "length":
                raise ValueError("the reply was cut off")


def _rest_seconds(error: Exception) -> float:
    if getattr(error, "status_code", None) in (401, 402, 403):
        return LONGEST_REST_SECONDS  # A key or plan that is refused won't work a minute later.
    # Gemini names the wait only in its message. For a used up daily allowance that is hours, not a minute.
    if delay := re.search(r"'retryDelay': '(\d+)(?:\.\d+)?s'", str(error)):
        return min(int(delay[1]) + 1, LONGEST_REST_SECONDS)
    headers = getattr(getattr(error, "response", None), "headers", None) or {}
    try:
        return min(float(headers.get("retry-after", COOLDOWN_SECONDS)), LONGEST_REST_SECONDS)
    except (TypeError, ValueError):
        return COOLDOWN_SECONDS


class FallbackLLM(LLMProvider):
    """Tries each model in turn. One that is used up rests for as long as it asked for, or about a minute."""

    def __init__(
        self, providers: list[LLMProvider], resting: dict[str, float], patience: float = FIRST_REPLY_SECONDS
    ) -> None:
        self.name, self.providers, self._resting, self._patience = "fallback", providers, resting, patience

    def _ready_at(self, provider: LLMProvider) -> float:
        return self._resting.get(provider.name, 0)

    async def _turns(self, late: list[str]) -> AsyncIterator[tuple[LLMProvider, float]]:
        """The models to ask, and how long to wait for each. "late" names those that were slow for this question."""
        now, long = time.monotonic(), max(self._patience, LONG_REPLY_SECONDS)
        ready = [provider for provider in self.providers if self._ready_at(provider) <= now]
        slow = {provider.name for provider in ready if self._resting.get(f"slow:{provider.name}", 0) > now}
        ready.sort(key=lambda provider: provider.name in slow)
        for provider in ready:
            # Nobody quicker is left to ask instead.
            waits = provider is ready[-1] or provider.name in slow or len(late) >= MOST_SLOW
            yield provider, provider.patience or (long if waits else self._patience)
        if again := next((provider for provider in ready if provider.name in late), None):
            yield again, again.patience or long
        # A used up one that is free again soon.
        used_up = [provider for provider in self.providers if provider.name not in late]
        if used_up:
            soonest = min(used_up, key=self._ready_at)
            wait = self._ready_at(soonest) - time.monotonic()
            if wait <= LONGEST_WAIT_SECONDS:
                await asyncio.sleep(max(wait, 0))
                yield soonest, soonest.patience or long

    def _failed(self, provider: LLMProvider, error: Exception, late: list[str]) -> None:
        code = getattr(error, "code", None) or getattr(error, "status_code", None)
        if isinstance(error, TimeoutError):
            late.append(provider.name)
            self._resting[f"slow:{provider.name}"] = time.monotonic() + SLOW_SECONDS
            log.warning("llm_slow", model=provider.name)
            return
        # A badly formed reply says nothing about the next request.
        rest = 0 if isinstance(error, ValidationError) else _rest_seconds(error)
        self._resting[provider.name] = time.monotonic() + rest
        log.warning("llm_failed", model=provider.name, error=type(error).__name__, status=code, rest=round(rest))

    async def generate_json(
        self, system_prompt: str, user_prompt: str, response_schema: type[T], temperature: float = 0.0
    ) -> T:
        return await self._first(
            lambda provider: provider.generate_json(system_prompt, user_prompt, response_schema, temperature)
        )

    async def read_pictures(
        self, system_prompt: str, user_prompt: str, pictures: Sequence[bytes], response_schema: type[T]
    ) -> T:
        return await self._first(
            lambda provider: provider.read_pictures(system_prompt, user_prompt, pictures, response_schema)
        )

    async def _first(self, ask: Callable[[LLMProvider], Awaitable[T]]) -> T:
        late: list[str] = []
        async for provider, patience in self._turns(late):
            try:
                async with asyncio.timeout(patience):
                    return await ask(provider)
            except Exception as error:
                self._failed(provider, error, late)
        raise LLMUnavailable

    async def generate_text(self, system_prompt: str, user_prompt: str, temperature: float = 0.1) -> str:
        """Nobody has read a part of it yet, so another model can start again when one breaks off."""
        late: list[str] = []
        async for provider, patience in self._turns(late):
            try:
                stream = provider.stream_text(system_prompt, user_prompt, temperature)
                async with asyncio.timeout(patience):
                    text = await anext(stream, "")
                async for part in stream:
                    text += part
                if text.strip():
                    return text
                raise ValueError("empty reply")
            except Exception as error:
                self._failed(provider, error, late)
        raise LLMUnavailable

    async def stream_text(self, system_prompt: str, user_prompt: str, temperature: float = 0.1) -> AsyncIterator[str]:
        late: list[str] = []
        async for provider, patience in self._turns(late):
            started = False
            try:
                stream = provider.stream_text(system_prompt, user_prompt, temperature)
                async with asyncio.timeout(patience):
                    first = await anext(stream, None)
                if first is None:
                    raise ValueError("empty reply")
                started = True
                yield first
                async for part in stream:
                    yield part
                return
            except Exception as error:
                self._failed(provider, error, late)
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
        providers["groq_careful"] = OpenAICompatProvider(GROQ_URL, key, settings.groq_model, **THINKING)
        providers["groq_lesson"] = OpenAICompatProvider(GROQ_URL, key, settings.groq_model, **LESSON)
        providers["groq_fast"] = OpenAICompatProvider(GROQ_URL, key, settings.groq_fast_model, reasoning_effort="low")
        providers["groq_backup"] = OpenAICompatProvider(GROQ_URL, key, settings.groq_backup_model)
        # Without thinking first, which used up the reply before it had copied a word.
        providers["groq_eyes"] = OpenAICompatProvider(
            GROQ_URL, key, settings.groq_backup_model, reasoning_effort="none"
        )
    if (key := settings.cloudflare_api_token.get_secret_value()) and settings.cloudflare_account_id:
        address = CLOUDFLARE_URL.format(account=settings.cloudflare_account_id)
        providers["cloudflare"] = OpenAICompatProvider(address, key, settings.cloudflare_model, reasoning_effort="low")
        providers["cloudflare_careful"] = OpenAICompatProvider(address, key, settings.cloudflare_model, **BRIEFLY)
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


def get_llm(
    fast: bool = False,
    *,
    writer: bool = False,
    careful: bool = False,
    review: bool = False,
    lesson: bool = False,
    pictures: bool = False,
    patience: float = FIRST_REPLY_SECONDS,
) -> LLMProvider:
    order = (
        PICTURE_ORDER
        if pictures
        else LESSON_ORDER
        if lesson
        else REVIEW_ORDER
        if review
        else CAREFUL_ORDER
        if careful
        else WRITER_ORDER
        if writer
        else FAST_ORDER
        if fast
        else MAIN_ORDER
    )
    patience = max(patience, CAREFUL_REPLY_SECONDS) if careful or lesson else patience
    if get_settings().llm_provider == "openai_compat" and not pictures:
        order = ["custom", *(name for name in order if name != "custom")]
    providers, resting = _providers()
    return FallbackLLM([providers[name] for name in order if name in providers], resting, patience)
