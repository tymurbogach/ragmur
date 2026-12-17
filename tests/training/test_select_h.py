"""Runner del ciclo H con filas inventadas y el juez simulado."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

import pytest
from eval.external.memerag import SealedExamError

from ragmur_answer.core.config import LLMSettings
from ragmur_answer.llm.provider import LLMError, LLMRateLimited
from ragmur_answer.verification.judge import Judgement
from training import select_h

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = LLMSettings(_env_file=None, llm_model="test/model")
ROWS = [
    select_h.Row("a", "q1", ("uno",), "Frase A.", True),
    select_h.Row("b", "q1", ("uno",), "Frase B.", False),
    select_h.Row("c", "q2", ("dos",), "Frase C.", True),
]


class Judge:
    def __init__(self, script: Sequence[object]) -> None:
        self.script = list(script)
        self.calls = 0

    async def __call__(
        self, sentence: str, premises: Sequence[str], *, settings: LLMSettings
    ) -> Judgement:
        self.calls += 1
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return Judgement(str(item), legible=True, model="test/model")  # type: ignore[arg-type]


@pytest.fixture(autouse=True)
def isolated(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    async def no_wait(_: float) -> None:
        return None

    monkeypatch.setattr(select_h, "OUT", tmp_path / "out")
    monkeypatch.setattr(select_h, "RESULTS", tmp_path / "results")
    monkeypatch.setattr("training.select_h.asyncio.sleep", no_wait)


async def test_errors_are_retried_and_never_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    judge = Judge(["supported", LLMRateLimited("busy"), LLMError("net"), "unsupported", "weak"])
    monkeypatch.setattr(select_h, "judge_sentence", judge)
    records = await select_h.score(select_h.CANDIDATES["L1"], "A", ROWS, SETTINGS)
    assert judge.calls == 5
    assert [records[i]["verdict"] for i in "abc"] == ["supported", "unsupported", "weak"]
    lines = select_h.cache_path("L1", "A").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["id"] for line in lines] == ["a", "b", "c"]


async def test_a_second_run_only_judges_what_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    failing = Judge(["supported", *[LLMError("down")] * select_h.MAX_FAILURES])
    monkeypatch.setattr(select_h, "judge_sentence", failing)
    candidate = select_h.CANDIDATES["L1"]
    assert list(await select_h.score(candidate, "A", ROWS, SETTINGS)) == ["a"]
    resumed = Judge(["unsupported", "supported"])
    monkeypatch.setattr(select_h, "judge_sentence", resumed)
    assert len(await select_h.score(candidate, "A", ROWS, SETTINGS)) == 3
    assert resumed.calls == 2


async def test_a_changed_input_is_judged_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(select_h, "judge_sentence", Judge(["supported"] * 3))
    await select_h.score(select_h.CANDIDATES["L1"], "A", ROWS, SETTINGS)
    changed = [select_h.Row("a", "q1", ("otro",), "Frase A.", True), *ROWS[1:]]
    assert set(select_h.read_cache("L1", "A", changed)) == {"b", "c"}


def test_both_needs_the_two_verifiers() -> None:
    base = {"a": False, "b": True, "c": True}
    records = {i: {"verdict": "supported"} for i in "abc"}
    alone = select_h.outcomes(ROWS, base, records)
    both = select_h.outcomes(ROWS, base, records, both=True)
    assert [o.candidate for o in alone] == [True, True, True]
    assert [o.candidate for o in both] == [False, True, True]


def _figures(fs: float, **extra: object) -> dict[str, object]:
    return {
        "fs": fs,
        "base_fs": 0.3,
        "recall": 0.8,
        "base_recall": 0.7,
        "legible": 1.0,
        "complete": True,
        "pass_probability": 0.9,
        **extra,
    }


def test_choose_takes_the_lowest_false_support_that_is_eligible() -> None:
    figures = {
        "L1": _figures(0.10),
        "L2": _figures(0.05, pass_probability=0.5),
        "L3": _figures(0.04, legible=0.9),
        "D1": _figures(0.08, recall=0.6),
        "R1": _figures(0.02),
        "R2": _figures(0.01, complete=False),
    }
    assert select_h.choose(figures) == ("L1", "R1")


def test_choose_declares_futility_and_breaks_ties_by_cost() -> None:
    assert select_h.choose({"L1": _figures(0.4)}) == (None, None)
    tie = {"L2": _figures(0.1), "L1": _figures(0.1), "D1": _figures(0.1)}
    assert select_h.choose(tie)[0] == "L1"


def test_half_b_needs_the_exam_flag() -> None:
    with pytest.raises(SealedExamError):
        select_h.load_rows("B")


async def test_exam_refuses_without_a_frozen_selection(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(select_h, "SELECTION", tmp_path / "missing.json")
    with pytest.raises(select_h.RunError):
        await select_h.step_exam()


async def test_exam_refuses_a_second_reading(tmp_path: Path) -> None:
    select_h.RESULTS.mkdir(parents=True)
    (select_h.RESULTS / "exam.json").write_text("{}", encoding="utf-8")
    with pytest.raises(select_h.RunError):
        await select_h.step_exam()


def test_only_the_exam_runner_opens_half_b() -> None:
    """Fuera de los tests, `allow_exam=` de MEMERAG solo está en su cargador y su runner."""
    users = {
        path.relative_to(ROOT).as_posix()
        for folder in ("eval", "training", "services", "scripts")
        for path in (ROOT / folder).rglob("*.py")
        if "tests" not in path.parts
        and "allow_exam=" in (text := path.read_text(encoding="utf-8"))
        and "memerag" in text.lower()
    }
    # `detector.py` es el runner del examen del ciclo F (F03), con puerta escrita antes.
    assert users == {
        "eval/external/memerag.py",
        "eval/phase1/detector.py",
        "training/select_h.py",
    }
