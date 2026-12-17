"""Probabilidad de NO y prompts del revisor, sin modelo."""

from __future__ import annotations

import math
from types import SimpleNamespace
from typing import Any

import pytest

from ragmur_answer.client.core import Chunk
from ragmur_answer.core.config import LLMSettings
from ragmur_answer.generation import doubt
from ragmur_answer.llm.provider import (
    ChatMessage,
    LLMConfigError,
    LLMError,
    probability_of_no,
)

SETTINGS = LLMSettings(_env_file=None, llm_model="ollama_chat/m", llm_api_base="http://o:11434")
MESSAGES = [ChatMessage("user", "¿Sí o no?")]


def fake(monkeypatch: pytest.MonkeyPatch, tokens: dict[str, float]) -> dict[str, Any]:
    seen: dict[str, Any] = {}

    async def acompletion(**kwargs: Any) -> Any:
        seen.update(kwargs)
        top = [SimpleNamespace(token=t, logprob=math.log(p)) for t, p in tokens.items()]
        content = [SimpleNamespace(top_logprobs=top)]
        choice = SimpleNamespace(logprobs=SimpleNamespace(content=content))
        return SimpleNamespace(choices=[choice])

    monkeypatch.setattr("ragmur_answer.llm.provider.litellm.acompletion", acompletion)
    return seen


async def test_the_probability_compares_only_yes_and_no(monkeypatch: pytest.MonkeyPatch) -> None:
    fake(monkeypatch, {"NO": 0.3, "SI": 0.1, "Quizá": 0.6})
    assert await probability_of_no(MESSAGES, settings=SETTINGS) == pytest.approx(0.75)


async def test_accents_case_and_split_tokens_count_as_yes(monkeypatch: pytest.MonkeyPatch) -> None:
    fake(monkeypatch, {"Sí": 0.4, "S": 0.4, "no": 0.2})
    assert await probability_of_no(MESSAGES, settings=SETTINGS) == pytest.approx(0.2)


async def test_the_call_goes_to_the_same_ollama(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = fake(monkeypatch, {"NO": 1.0})
    await probability_of_no(MESSAGES, settings=SETTINGS)
    assert seen["model"] == "openai/m"
    assert seen["api_base"] == "http://o:11434/v1"
    assert seen["extra_body"] == {"reasoning_effort": "none"}


async def test_neither_yes_nor_no_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    fake(monkeypatch, {"Quizá": 1.0})
    with pytest.raises(LLMError):
        await probability_of_no(MESSAGES, settings=SETTINGS)


@pytest.mark.parametrize(
    "settings",
    [
        LLMSettings(_env_file=None, llm_model="openai/gpt", llm_api_base="http://x"),
        LLMSettings(_env_file=None, llm_model="ollama_chat/m"),
    ],
)
async def test_other_destinations_are_refused_before_any_call(
    settings: LLMSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = fake(monkeypatch, {"NO": 1.0})
    with pytest.raises(LLMConfigError):
        await probability_of_no(MESSAGES, settings=settings)
    assert not seen


def test_only_the_exact_prompt_sees_the_answer() -> None:
    exact = doubt.messages("exact", "¿Plazo?", ["uno"], "48 horas [1].")
    blind = doubt.messages("blind", "¿Plazo?", ["uno"], "48 horas [1].")
    assert exact[1].content.endswith("Respuesta propuesta: 48 horas .")
    assert "48 horas" not in blind[1].content


async def test_both_is_the_mean_of_the_two_prompts(monkeypatch: pytest.MonkeyPatch) -> None:
    values = iter([0.2, 0.6])

    async def fake_probability(messages: Any, *, settings: Any) -> float:
        return next(values)

    monkeypatch.setattr(doubt, "probability_of_no", fake_probability)
    chunks = [Chunk("c", "d", "f", {}, "texto", 1.0)]
    score = await doubt.doubt("both", "q", chunks, "a", settings=SETTINGS)
    assert score == pytest.approx(0.4)
