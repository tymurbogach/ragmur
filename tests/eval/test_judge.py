"""Juez LLM: lectura de la etiqueta, errores del proveedor y claves."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from pathlib import Path

import pytest

from eval import judge
from ragmur_answer.core.config import LLMSettings
from ragmur_answer.llm import provider

SETTINGS = LLMSettings(_env_file=None, llm_model="groq/test", llm_api_key="k")


def completion(text: str) -> provider.Completion:
    return provider.Completion(text, "groq/test", 10, 5, 1.0, 1)


@pytest.mark.parametrize(
    ("text", "verdict", "reason"),
    [
        ('{"verdict": "correct", "reason": "Dice 1279."}', "correct", "Dice 1279."),
        ('```json\n{"verdict": "Partial", "reason": "Falta."}\n```', "partial", "Falta."),
        ('Pienso...\n{"verdict": "incorrect", "reason": "Otra."}', "incorrect", "Otra."),
        ("correct.", "correct", ""),
        ('{"verdict": "maybe"}', "invalid", ""),
        ("{not json", "invalid", ""),
        ("", "invalid", ""),
    ],
)
def test_parse_verdict(text: str, verdict: str, reason: str) -> None:
    assert judge.parse_verdict(text) == (verdict, reason)


def test_grade_sends_question_references_and_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Sequence[provider.ChatMessage]] = []

    async def fake(messages: Sequence[provider.ChatMessage], **_: object) -> provider.Completion:
        seen.append(messages)
        return completion('{"verdict": "correct", "reason": "ok"}')

    monkeypatch.setattr("ragmur_answer.llm.provider.complete", fake)
    references = ("1279", "en 1279")
    grade = asyncio.run(judge.grade("¿Año?", references, "Fue en 1279.", settings=SETTINGS))
    assert grade.verdict == "correct"
    assert seen[0][0].role == "system"
    user = seen[0][1].content
    assert "¿Año?" in user and "- 1279\n- en 1279" in user and "Fue en 1279." in user


@pytest.mark.parametrize(
    "error",
    [
        provider.LLMRateLimited("quota", retry_after=None),
        provider.LLMTimeout("slow"),
        provider.LLMAuthError("bad key"),
    ],
)
def test_grade_turns_provider_errors_into_error_verdicts(
    monkeypatch: pytest.MonkeyPatch, error: provider.LLMError
) -> None:
    async def fake(*_: object, **__: object) -> provider.Completion:
        raise error

    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr("ragmur_answer.llm.provider.complete", fake)
    monkeypatch.setattr("eval.judge.asyncio.sleep", no_sleep)
    grade = asyncio.run(judge.grade("q", ("a",), "b", settings=SETTINGS))
    assert grade.verdict == "error"
    assert grade.reason == type(error).__name__


def test_grade_many_keeps_order_and_limits_concurrency(monkeypatch: pytest.MonkeyPatch) -> None:
    running = 0
    peak = 0

    async def fake(messages: Sequence[provider.ChatMessage], **_: object) -> provider.Completion:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.01)
        running -= 1
        label = "correct" if "System answer:\nyes" in messages[1].content else "incorrect"
        return completion(f'{{"verdict": "{label}", "reason": ""}}')

    monkeypatch.setattr("ragmur_answer.llm.provider.complete", fake)
    items = [("q", ("a",), "yes" if index % 2 == 0 else "no") for index in range(9)]
    grades = asyncio.run(judge.grade_many(items, settings=SETTINGS, concurrency=3))
    assert [grade.verdict for grade in grades] == ["correct", "incorrect"] * 4 + ["correct"]
    assert peak <= 3


def test_judge_settings_fail_early_without_a_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(judge, "OPENCODE_DB", tmp_path / "missing.db")
    monkeypatch.setattr(judge, "REPO_ENV", tmp_path / "missing.env")
    for judge_id in ("gpt-oss", "deepseek-flash"):
        with pytest.raises(judge.JudgeConfigError, match=judge_id):
            judge.judge_settings(judge.JUDGES[judge_id])


def test_judge_settings_read_the_key_without_showing_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env = tmp_path / ".env"
    env.write_text("LLM_API_KEY=secret-go\n", encoding="utf-8")
    monkeypatch.setattr(judge, "REPO_ENV", env)
    settings = judge.judge_settings(judge.JUDGES["deepseek-flash"])
    assert settings.llm_api_base == judge.OPENCODE_GO_BASE
    assert settings.llm_api_key is not None
    assert settings.llm_api_key.get_secret_value() == "secret-go"
    assert "secret-go" not in repr(settings)


def test_no_judge_is_a_local_model() -> None:
    assert all(not item.model.startswith("ollama") for item in judge.JUDGES.values())
    assert len({item.family for item in judge.JUDGES.values()}) >= 2


def test_grade_waits_and_retries_after_rate_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"count": 0}
    waits: list[float] = []

    async def fake(*_: object, **__: object) -> provider.Completion:
        calls["count"] += 1
        if calls["count"] < 3:
            raise provider.LLMRateLimited("quota", retry_after=None)
        return completion('{"verdict": "correct", "reason": ""}')

    async def no_sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr("ragmur_answer.llm.provider.complete", fake)
    monkeypatch.setattr("eval.judge.asyncio.sleep", no_sleep)
    grade = asyncio.run(judge.grade("q", ("a",), "a", settings=SETTINGS))
    assert grade.verdict == "correct"
    assert waits == list(judge.RATE_LIMIT_WAITS[:2])


def test_grade_gives_up_after_the_last_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake(*_: object, **__: object) -> provider.Completion:
        raise provider.LLMRateLimited("quota", retry_after=None)

    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr("ragmur_answer.llm.provider.complete", fake)
    monkeypatch.setattr("eval.judge.asyncio.sleep", no_sleep)
    grade = asyncio.run(judge.grade("q", ("a",), "a", settings=SETTINGS))
    assert grade == judge.Grade("error", "LLMRateLimited", grade.seconds)


def test_grade_many_stops_after_repeated_quota_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"count": 0}

    async def fake_grade(*_: object, **__: object) -> judge.Grade:
        calls["count"] += 1
        return judge.Grade("error", "LLMRateLimited", 1.0)

    monkeypatch.setattr(judge, "grade", fake_grade)
    grades = asyncio.run(
        judge.grade_many([("q", ("a",), "a")] * 10, settings=SETTINGS, concurrency=1)
    )
    assert calls["count"] == judge.QUOTA_STRIKES
    assert [grade.reason for grade in grades].count("skipped: quota") == 10 - judge.QUOTA_STRIKES


def test_complete_patiently_passes_the_think_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[object] = []

    async def fake(*_: object, **kwargs: object) -> provider.Completion:
        seen.append(kwargs.get("think"))
        return provider.Completion("{}", "m", 1, 1, 0.1, 1)

    monkeypatch.setattr("ragmur_answer.llm.provider.complete", fake)
    for think in (False, None):
        settings = LLMSettings(_env_file=None, llm_model="ollama_chat/x", llm_think=think)
        asyncio.run(judge.complete_patiently([], settings=settings))
    assert seen == [False, None]
