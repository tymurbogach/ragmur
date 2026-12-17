"""Funciones puras de la medición NoMIRACL."""

from __future__ import annotations

import sys
from typing import Any

import pytest

from eval.phase1 import nomiracl

CORPUS = {
    "1#0": {"title": "Toronto", "text": "Ciudad de Canadá."},
    "2#0": {"title": "Metro", "text": "El billete cuesta tres dólares."},
}
TOPICS = ["q1\t¿Cuánto cuesta el billete?\n"]


def test_build_cases_joins_question_judgements_and_passages() -> None:
    qrels = ["q1 Q0 1#0 0", "q1 Q0 2#0 1"]
    (case,) = nomiracl.build_cases("answerable", TOPICS, qrels, CORPUS)
    assert case["question"] == "¿Cuánto cuesta el billete?"
    assert [(p["docid"], p["label"]) for p in case["passages"]] == [("1#0", 0), ("2#0", 1)]


def test_build_cases_rejects_a_trap_with_a_relevant_passage() -> None:
    with pytest.raises(ValueError, match="no corresponden"):
        nomiracl.build_cases("trap", TOPICS, ["q1 Q0 2#0 1"], CORPUS)


def test_answerable_needs_a_relevant_chunk_after_ranking() -> None:
    assert not nomiracl.usable({"kind": "answerable", "chunks": [{"label": 0}]})
    assert nomiracl.usable({"kind": "answerable", "chunks": [{"label": 0}, {"label": 1}]})
    assert nomiracl.usable({"kind": "trap", "chunks": [{"label": 0}]})


def row(identifier: str, kind: str, abstained: bool, cited: bool = False) -> dict[str, Any]:
    return {
        "id": identifier,
        "kind": kind,
        "abstained": abstained,
        "cited_relevant": cited,
        "seconds": 1.0,
    }


def test_summary_separates_traps_from_answerable_questions() -> None:
    answers = [
        row("t1", "trap", abstained=False),
        row("t2", "trap", abstained=False),
        row("t3", "trap", abstained=True),
        row("t4", "trap", abstained=False),
        row("a1", "answerable", abstained=False, cited=True),
        row("a2", "answerable", abstained=True),
    ]
    verdicts = {
        "t1": {"status": "ok", "verdicts": ["supported", "supported"]},
        "t2": {"status": "ok", "verdicts": ["supported", "weak"]},
        "t4": {"status": "rejected", "verdicts": []},
        "a1": {"status": "ok", "verdicts": ["unsupported"]},
    }
    summary = nomiracl.summarize(answers, verdicts)
    assert summary["trap"]["answered"]["count"] == 3
    verifier = summary["trap"]["verifier"]
    assert verifier["all_supported"]["count"] == 1
    assert verifier["all_supported_or_weak"]["count"] == 2
    assert verifier["rejected"]["count"] == 1
    assert summary["answerable"]["answered_citing_relevant"]["percent"] == 50.0


def test_summary_refuses_partial_verdicts() -> None:
    answers = [row("t1", "trap", abstained=False), row("t2", "trap", abstained=False)]
    with pytest.raises(ValueError, match="faltan veredictos"):
        nomiracl.summarize(answers, {"t1": {"status": "ok", "verdicts": ["supported"]}})


def test_test_split_stays_sealed_without_the_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["nomiracl", "prepare", "--split", "test"])
    with pytest.raises(SystemExit, match="sellado"):
        nomiracl.main()


def test_cut_abstains_only_below_the_best_chunk_score() -> None:
    answers = [
        row("low", "answerable", abstained=False, cited=True),
        row("edge", "answerable", abstained=False, cited=True),
    ]
    ranked = [
        {"id": "low", "chunks": [{"score": -2.0}, {"score": 0.7}]},
        {"id": "edge", "chunks": [{"score": 0.75}, {"score": -3.0}]},
    ]
    low, edge = nomiracl.apply_cut(answers, ranked, 0.75)
    assert low["abstained"] and not low["cited_relevant"]
    assert edge == answers[1]


def test_warning_rates_count_only_the_answers_that_reach_the_user() -> None:
    from eval.phase1.nomiracl import warning_rates

    def ranked(case_id: str, score: float) -> dict[str, object]:
        return {"id": case_id, "chunks": [{"score": score}, {"score": -9.0}]}

    def answer(case_id: str, kind: str, abstained: bool, cited: bool) -> dict[str, object]:
        return {"id": case_id, "kind": kind, "abstained": abstained, "cited_relevant": cited}

    rates = warning_rates(
        [
            answer("weak-trap", "trap", False, False),
            answer("strong-trap", "trap", False, False),
            answer("silent-trap", "trap", True, False),
            answer("good", "answerable", False, True),
            answer("wrong-citation", "answerable", False, False),
        ],
        [
            ranked("weak-trap", 0.1),
            ranked("strong-trap", 3.0),
            ranked("silent-trap", 0.1),
            ranked("good", 0.75),
            ranked("wrong-citation", 0.1),
        ],
        0.75,
    )
    assert (rates["trap"]["warned"], rates["trap"]["answered"]) == (1, 2)
    good = rates["answerable_citing_relevant"]
    assert (good["warned"], good["answered"]) == (0, 1)
