"""Redactor de reserva y tope de tiempo total de la redacción."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from ragmur_answer.client.core import Chunk
from ragmur_answer.core.config import LLMSettings, Settings
from ragmur_answer.generation import generator
from ragmur_answer.llm.provider import (
    Completion,
    LLMAuthError,
    LLMError,
    LLMQuotaExceeded,
    LLMTimeout,
)
from ragmur_answer.llm.runtime import LLMRuntime

CHUNKS = [Chunk("c", "d", "f.pdf", {}, "El plazo es de 48 horas.", 0.9)]
PRIMARY = LLMSettings(_env_file=None, llm_model="ollama_chat/big", llm_api_base="http://o")
SPARE = LLMSettings(_env_file=None, llm_model="ollama_chat/small", llm_api_base="http://o")


def fake(monkeypatch: pytest.MonkeyPatch, primary: Exception | float | None) -> list[str]:
    """Simula el LLM: el principal falla, tarda o contesta; la reserva contesta."""
    calls: list[str] = []

    async def complete(messages: Any, *, settings: LLMSettings, **kwargs: Any) -> Completion:
        model = str(settings.llm_model)
        calls.append(model)
        if model == PRIMARY.llm_model:
            if isinstance(primary, Exception):
                raise primary
            if isinstance(primary, float):
                await asyncio.sleep(primary)
        return Completion("48 horas [1].", model, 1, 1, 1.0, 1)

    monkeypatch.setattr(generator, "complete", complete)
    return calls


async def write(fallback: LLMSettings | None, total: float = 1.0, reserve: float = 0.5) -> str:
    result = await generator.generate_within(
        "¿Plazo?",
        CHUNKS,
        settings=PRIMARY,
        fallback=fallback,
        max_context_chars=500,
        total_seconds=total,
        fallback_seconds=reserve,
    )
    return result.completion.model


async def test_a_healthy_primary_answers_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = fake(monkeypatch, None)
    assert await write(SPARE) == "ollama_chat/big"
    assert calls == ["ollama_chat/big"]


@pytest.mark.parametrize("error", [LLMTimeout("x"), LLMError("x")])
async def test_a_failing_primary_hands_over(
    error: LLMError, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = fake(monkeypatch, error)
    assert await write(SPARE) == "ollama_chat/small"
    assert calls == ["ollama_chat/big", "ollama_chat/small"]


@pytest.mark.parametrize("error", [LLMAuthError("x"), LLMQuotaExceeded("x")])
async def test_credential_and_quota_errors_do_not_hand_over(
    error: LLMError, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = fake(monkeypatch, error)
    with pytest.raises(type(error)):
        await write(SPARE)
    assert calls == ["ollama_chat/big"]


async def test_a_hanging_primary_leaves_time_for_the_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake(monkeypatch, 10.0)
    assert await write(SPARE, total=0.4, reserve=0.3) == "ollama_chat/small"


async def test_without_fallback_the_total_deadline_is_a_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake(monkeypatch, 10.0)
    with pytest.raises(LLMTimeout):
        await write(None, total=0.1)


def settings(**values: Any) -> Settings:
    return Settings(
        _env_file=None,
        llm_model="ollama_chat/big",
        llm_api_base="http://o",
        llm_allowed_models=["ollama_chat/small", "openai/remote"],
        llm_model_bases={"ollama_chat/small": "http://o"},
        **values,
    )


def test_runtime_builds_the_fallback_without_retries() -> None:
    runtime = LLMRuntime(settings(llm_fallback_model="ollama_chat/small"))
    spare = runtime.fallback(runtime.current())
    assert spare is not None
    assert (spare.llm_model, spare.llm_api_base) == ("ollama_chat/small", "http://o")
    assert spare.llm_max_retries == 0
    assert spare.llm_timeout_seconds == 30


def test_runtime_has_no_fallback_when_it_is_the_active_model() -> None:
    runtime = LLMRuntime(settings(llm_fallback_model="ollama_chat/small"))
    runtime.swap("ollama_chat/small")
    assert runtime.fallback(runtime.current()) is None


def test_runtime_has_no_fallback_by_default() -> None:
    runtime = LLMRuntime(settings())
    assert runtime.fallback(runtime.current()) is None


def test_a_fallback_outside_the_allowed_list_is_rejected() -> None:
    with pytest.raises(ValueError, match="LLM_FALLBACK_MODEL"):
        settings(llm_fallback_model="ollama_chat/unknown")


def test_a_fallback_that_sends_documents_elsewhere_is_rejected() -> None:
    with pytest.raises(ValueError, match="same provider and address"):
        settings(llm_fallback_model="openai/remote")


def test_the_reserve_must_fit_inside_the_total() -> None:
    with pytest.raises(ValueError, match="ANSWER_GENERATION_TIMEOUT_SECONDS"):
        settings(llm_fallback_model="ollama_chat/small", answer_generation_timeout_seconds=20)
