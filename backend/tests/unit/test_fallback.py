"""Free models fail often. The reader should not notice."""

import asyncio

import pytest

from app.ai import llm
from app.ai.llm import FallbackLLM, LLMProvider, LLMUnavailable
from app.schemas.chat import Plan


class Busy(Exception):
    status_code = 429

    def __init__(self, after: str) -> None:
        self.response = type("Response", (), {"headers": {"retry-after": after}})()


class Model(LLMProvider):
    def __init__(self, name: str, *results) -> None:
        self.name, self.results, self.calls = name, list(results), 0

    def _next(self):
        self.calls += 1
        result = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if isinstance(result, Exception):
            raise result
        return result

    async def generate_json(self, system_prompt, user_prompt, response_schema, temperature=0.0):
        return Plan(question=self._next(), reply="Hello")

    async def stream_text(self, system_prompt, user_prompt, temperature=0.1):
        result = self._next()
        for part in result if isinstance(result, list) else [result]:
            if isinstance(part, Exception):
                raise part
            yield part


async def test_the_next_model_takes_over_and_the_failed_one_rests():
    first, second, resting = Model("a", Busy("60")), Model("b", "ok"), {}
    chain = FallbackLLM([first, second], resting)
    assert (await chain.generate_json("", "", Plan)).question == "ok"
    assert await chain.generate_text("", "") == "ok"
    assert (first.calls, second.calls) == (1, 2)


async def test_a_short_wait_is_better_than_no_answer(monkeypatch):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(llm.asyncio, "sleep", sleep)
    model = Model("a", Busy("5"), "ok")
    assert await FallbackLLM([model], {}).generate_text("", "") == "ok"
    assert 4 < waits[0] <= 5


class Slow(Model):
    """Its first words take a while. "seconds" can be changed between two questions."""

    def __init__(self, name: str, seconds: float) -> None:
        super().__init__(name, name)
        self.seconds = seconds

    async def stream_text(self, system_prompt, user_prompt, temperature=0.1):
        self.calls += 1
        await asyncio.sleep(self.seconds)
        yield self.name


async def test_slow_models_are_never_put_to_sleep(monkeypatch):
    monkeypatch.setattr(llm, "LONG_REPLY_SECONDS", 1)
    models, resting = [Slow("a", 0.1), Slow("b", 0.1), Slow("c", 0.1)], {}
    chain = FallbackLLM(models, resting, patience=0.02)
    for _ in range(4):  # All are slow, and every question still gets its answer.
        assert await chain.generate_text("", "") in ("a", "b", "c")
    assert all(name.startswith("slow:") for name in resting)
    # Once all are known to be slow, the first one asked gets the time it needs.
    assert sum(model.calls for model in models) == 3 + 2 + 1 + 1


async def test_a_single_slow_model_gets_the_long_wait(monkeypatch):
    monkeypatch.setattr(llm, "LONG_REPLY_SECONDS", 1)
    model = Slow("a", 0.1)
    assert await FallbackLLM([model], {}, patience=0.02).generate_text("", "") == "a"
    assert model.calls == 1
    used_up = Model("b", Busy("900"))
    assert await FallbackLLM([Slow("a", 0.1), used_up], {}, patience=0.02).generate_text("", "") == "a"


async def test_a_slow_model_is_asked_after_the_quick_ones_for_a_while(monkeypatch):
    slow, quick, resting = Slow("a", 0.1), Model("b", "ok"), {}
    chain = FallbackLLM([slow, quick], resting, patience=0.02)
    assert [await chain.generate_text("", "") for _ in range(3)] == ["ok"] * 3
    assert slow.calls == 1  # Only the first reader waited for it.
    resting["slow:a"] = 0
    slow.seconds = 0
    assert await chain.generate_text("", "") == "a"


async def test_a_long_wait_is_reported():
    with pytest.raises(LLMUnavailable):
        await FallbackLLM([Model("a", Busy("90"))], {}).generate_text("", "")
    with pytest.raises(LLMUnavailable):
        await FallbackLLM([], {}).generate_text("", "")


async def test_an_answer_that_breaks_off_is_not_continued_by_another_model():
    second = Model("b", "other")
    parts = []
    with pytest.raises(LLMUnavailable):
        async for part in FallbackLLM([Model("a", ["half", Busy("1")]), second], {}).stream_text("", ""):
            parts.append(part)
    assert parts == ["half"]
    assert second.calls == 0


@pytest.mark.parametrize(("delay", "rest"), [("4905s", 1800), ("12.5s", 13)])
def test_the_wait_named_in_a_gemini_message_is_kept(delay, rest):
    from app.ai.llm import _rest_seconds

    assert _rest_seconds(RuntimeError(f"429 {{'details': [{{'retryDelay': '{delay}'}}]}}")) == rest


def test_mistral_stands_in_after_the_others(monkeypatch):
    from pydantic import SecretStr

    from app.ai import llm

    settings = llm.get_settings().model_copy(
        update={name: SecretStr("x") for name in ("gemini_api_key", "groq_api_key", "mistral_api_key")}
        | {"llm_base_url": ""}
    )
    monkeypatch.setattr(llm, "get_settings", lambda: settings)
    llm._providers.cache_clear()
    try:
        assert llm.get_llm().providers[-1].name == settings.mistral_model
    finally:
        llm._providers.cache_clear()


def test_a_refused_plan_rests_for_long():
    from app.ai.llm import LONGEST_REST_SECONDS, _rest_seconds

    refused = RuntimeError("You need a subscription to access this API.")
    refused.status_code = 402  # type: ignore[attr-defined]
    assert _rest_seconds(refused) == LONGEST_REST_SECONDS


def test_a_local_model_writes_last_and_does_not_plan(monkeypatch):
    from pydantic import SecretStr

    from app.ai import llm

    update = {"groq_api_key": SecretStr("x"), "llm_base_url": "http://local/v1", "llm_local_model": "gemma4:e4b"}
    settings = llm.get_settings().model_copy(update=update)
    monkeypatch.setattr(llm, "get_settings", lambda: settings)
    llm._providers.cache_clear()
    try:
        last = llm.get_llm().providers[-1]
        assert (last.name, last.patience) == ("gemma4:e4b", llm.LOCAL_REPLY_SECONDS)
        assert "gemma4:e4b" not in [provider.name for provider in llm.get_llm(fast=True).providers]
    finally:
        llm._providers.cache_clear()


def test_cloudflare_follows_groq_when_both_values_are_set(monkeypatch):
    from pydantic import SecretStr

    from app.ai import llm

    update = {"groq_api_key": SecretStr("x"), "cloudflare_api_token": SecretStr("x"), "cloudflare_account_id": "abc"}
    settings = llm.get_settings().model_copy(update=update)
    monkeypatch.setattr(llm, "get_settings", lambda: settings)
    llm._providers.cache_clear()
    try:
        assert [provider.name for provider in llm.get_llm().providers][:2] == [
            settings.groq_model,
            settings.cloudflare_model,
        ]
    finally:
        llm._providers.cache_clear()


def test_an_answer_about_a_fee_says_when_no_amount_is_printed():
    from uuid import uuid4

    from app.services.chat_service import _lacks_the_amount
    from app.services.search_service import Evidence

    rules = [Evidence(uuid4(), "Hostel rules", 3, None, "Fees must be paid by the due date.", None)]
    priced = [Evidence(uuid4(), "Fees", 1, None, "Revaluation: Rs. 500 for each course", None)]
    assert _lacks_the_amount("hostel fees", "Pay by the due date [1].", rules)
    assert not _lacks_the_amount("revaluation fees", "Pay at the office [1].", priced)
    assert not _lacks_the_amount("how do i pay hostel fees", "Pay by the due date [1].", rules)
    assert not _lacks_the_amount("hostel fees", "The amount isn't listed [1].", rules)
