"""Funciones puras de la nota del marcador antes/después."""

from typing import Any

import pytest

from eval.phase1 import final_score as fs


def answer(case_id: str, text: str | None, cited: bool = False) -> dict[str, Any]:
    return {
        "id": case_id,
        "abstained": text is None,
        "cited_relevant": cited,
        "seconds": 1.0,
        "answer": text,
    }


def test_mlqa_outcome_ignores_citation_marks() -> None:
    questions = [{"id": "a", "golds": ["2"]}, {"id": "b", "golds": ["1987"]}]
    rows = [answer("a", "Fue en mayo [2]."), answer("b", "En 1987 [1].")]
    out = fs.mlqa_outcomes(questions, rows, "es")
    assert not out["a"]["correct"]
    assert out["b"]["correct"]


def test_english_articles_do_not_break_containment() -> None:
    questions = [{"id": "a", "golds": ["the Thames"]}]
    out = fs.mlqa_outcomes(questions, [answer("a", "It crosses Thames [1].")], "en")
    assert out["a"]["correct"]


def test_abstention_is_not_correct() -> None:
    out = fs.mlqa_outcomes([{"id": "a", "golds": ["1987"]}], [answer("a", None)], "es")
    assert out["a"] == {
        "answered": False,
        "correct": False,
        "lenient": False,
        "f1": 0.0,
        "seconds": 1.0,
    }


def test_missing_answers_stop_the_scoring() -> None:
    with pytest.raises(SystemExit):
        fs.mlqa_outcomes([{"id": "a", "golds": ["x"]}], [], "es")


def test_an_abstained_trap_is_neither_warned_nor_unwarned() -> None:
    cases = [{"id": "t", "kind": "trap"}, {"id": "u", "kind": "trap"}]
    rows = [answer("t", None), answer("u", "algo [1]")]
    out = fs.nomiracl_outcomes(cases, rows, lambda case: False)
    assert not out["t"]["warned"] and not out["t"]["unwarned"]
    assert out["u"]["unwarned"]
    summary = fs.summarize_nomiracl(out)
    assert summary["traps_unwarned"]["count"] == 1
    assert summary["traps_unwarned"]["n"] == 2


def test_false_alarms_count_only_good_answers() -> None:
    cases = [{"id": i, "kind": "answerable"} for i in ("a", "b", "c")]
    rows = [answer("a", "x [1]", True), answer("b", "y [1]", False), answer("c", None)]
    out = fs.nomiracl_outcomes(cases, rows, lambda case: True)
    assert fs.summarize_nomiracl(out)["false_alarms"] == fs.share(1, 1)


def test_the_cut_warner_uses_the_best_score() -> None:
    warned = fs.cut_warner(0.75)
    assert warned({"chunks": [{"score": -2.0}, {"score": 0.5}]})
    assert not warned({"chunks": [{"score": -2.0}, {"score": 0.9}]})


def test_paired_flags_count_changes_in_both_directions() -> None:
    before = {"1": {"k": True}, "2": {"k": False}, "3": {"k": False}}
    after = {"1": {"k": False}, "2": {"k": True}, "3": {"k": True}}
    result = fs.paired_flag(before, after, "k", ["1", "2", "3"])
    assert (result["turned_on"], result["turned_off"]) == (2, 1)
    assert (result["before"], result["after"]) == (1, 2)


def test_compare_refuses_different_cases() -> None:
    with pytest.raises(SystemExit):
        fs.compare_outcomes("es-mlqa", {"a": {}}, {"b": {}})
