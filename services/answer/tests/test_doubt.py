"""Probabilidad de NO y prompts del revisor, sin modelo."""

from __future__ import annotations

import math
from types import SimpleNamespace
from typing import Any

import pytest

from ragmur_answer.client.core import Chunk
from ragmur_answer.core.config import LLMSettings, Settings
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


SPANISH = "¿Cuál es el plazo de entrega para los pedidos de la tienda?"
ENGLISH = "What is the delivery time for the orders from the shop?"


def service_settings(**values: Any) -> Settings:
    defaults: dict[str, Any] = {
        "answer_doubt_signal": "blind",
        "answer_doubt_threshold_es": 0.8,
        "answer_doubt_threshold_en": 0.6,
        "answer_doubt_model": SETTINGS.llm_model,
    }
    return Settings(_env_file=None, **(defaults | values))


async def check_with(
    monkeypatch: pytest.MonkeyPatch,
    question: str,
    outcome: float | Exception,
    **values: Any,
) -> bool | None:
    async def fake_probability(messages: Any, *, settings: Any) -> float:
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(doubt, "probability_of_no", fake_probability)
    chunks = [Chunk("c", "d", "f", {}, "", 1.0)]
    return await doubt.is_doubtful(
        question, chunks, "a", settings=service_settings(**values), llm_settings=SETTINGS
    )


@pytest.mark.parametrize(
    ("question", "score", "expected"),
    [(SPANISH, 0.7, False), (SPANISH, 0.9, True), (ENGLISH, 0.7, True), (ENGLISH, 0.5, False)],
)
async def test_each_language_has_its_own_threshold(
    question: str, score: float, expected: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert await check_with(monkeypatch, question, score) is expected


async def test_a_failed_check_leaves_the_answer_without_a_verdict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert await check_with(monkeypatch, SPANISH, LLMError("down")) is None


async def test_a_language_without_threshold_is_not_checked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = await check_with(monkeypatch, ENGLISH, 0.99, answer_doubt_threshold_en=None)
    assert result is None


async def test_the_check_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    assert await check_with(monkeypatch, SPANISH, 0.99, answer_doubt_signal="off") is None


@pytest.mark.parametrize("flagged", [True, False])
async def test_the_answer_endpoint_reports_the_verdict(
    flagged: bool, client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_is_doubtful(*args: Any, **kwargs: Any) -> bool:
        return flagged

    monkeypatch.setattr("ragmur_answer.api.routes.is_doubtful", fake_is_doubtful)
    app_settings = client._transport.app.state.resources.settings
    monkeypatch.setattr(app_settings, "answer_doubt_signal", "blind")
    response = await client.post(
        "/v1/answer", json={"query": SPANISH}, headers={"X-API-Key": "rgm_test_key"}
    )
    assert response.status_code == 200
    assert response.json()["doubtful"] is flagged
    assert "check" in response.json()["timings_ms"]


async def test_another_model_is_not_checked_with_these_thresholds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = await check_with(monkeypatch, SPANISH, 0.99, answer_doubt_model="ollama_chat/other")
    assert result is None


def test_thresholds_must_name_their_model() -> None:
    with pytest.raises(ValueError, match="ANSWER_DOUBT_MODEL"):
        service_settings(answer_doubt_model=None)
    assert service_settings(answer_doubt_signal="off", answer_doubt_model=None)
