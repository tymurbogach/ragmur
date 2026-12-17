"""Elección del listón del revisor, sin modelo."""

from typing import Any

from eval.phase1 import doubt


def answer(case_id: str, cited: bool = False) -> dict[str, Any]:
    return {"id": case_id, "abstained": False, "cited_relevant": cited, "answer": "x"}


def case(case_id: str, kind: str) -> dict[str, Any]:
    return {"id": case_id, "kind": kind, "chunks": [{"score": 5.0}]}


CASES = [case("t1", "trap"), case("t2", "trap"), case("a1", "ok"), case("a2", "ok")]
ANSWERS = [answer("t1"), answer("t2"), answer("a1", True), answer("a2", True)]
SCORES: dict[str, dict[str, float | None]] = {
    "t1": {"exact": 0.99, "blind": 0.9},
    "t2": {"exact": 0.60, "blind": 0.8},
    "a1": {"exact": 0.70, "blind": 0.1},
    "a2": {"exact": 0.05, "blind": None},
}


def test_the_threshold_stops_before_the_first_false_alarm_it_cannot_afford() -> None:
    assert doubt.best_setting(CASES, ANSWERS, SCORES, "exact", [0.75], 0.0) == (0.75, 0.99)


def test_a_looser_budget_catches_more_traps() -> None:
    assert doubt.best_setting(CASES, ANSWERS, SCORES, "exact", [0.75], 50.0) == (0.75, 0.60)


def test_an_unreadable_verdict_counts_as_no_doubt() -> None:
    assert doubt.signal_value(SCORES["a2"], "blind") == 0.0
    assert doubt.signal_value(SCORES["a2"], "both") == 0.025


def test_the_search_score_warning_stays_on() -> None:
    warned = doubt.warner(SCORES, "exact", 0.99)
    assert warned({"id": "a2", "chunks": [{"score": -3.0}]})
    assert not warned({"id": "a2", "chunks": [{"score": 5.0}]})
