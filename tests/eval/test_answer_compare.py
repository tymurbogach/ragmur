"""Pruebas de las piezas puras de la comparación de LLMs, sin ningún modelo."""

from typing import Any

from eval.reader.run import CachedCase, CachedFragment

from eval import answer_compare as compare


def _cached(case_id: str, *texts: str) -> CachedCase:
    fragments = tuple(CachedFragment(str(i), text) for i, text in enumerate(texts))
    return CachedCase(case_id, "¿Cuándo?", fragments)


def test_build_cases_makes_a_pair_and_removes_every_gold_fragment() -> None:
    cached = [_cached("a", "Fue en 1815.", "Nada útil.", "En 1815 otra vez.")]
    cases = compare.build_cases(cached, {"a": ["1815"]}, seed=1)
    by_kind = {case.kind: case for case in cases}
    assert by_kind["answerable"].fragments == ("Fue en 1815.", "Nada útil.", "En 1815 otra vez.")
    assert by_kind["missing"].fragments == ("Nada útil.",)


def test_build_cases_skips_what_cannot_be_built() -> None:
    cached = [
        _cached("sin_oro_en_fragmentos", "Nada."),
        _cached("todo_es_oro", "1815."),
        _cached("fuera_de_dev", "1815.", "Nada."),
    ]
    golds = {"sin_oro_en_fragmentos": ["1815"], "todo_es_oro": ["1815"]}
    cases = compare.build_cases(cached, golds, seed=1)
    assert sorted((c.case_id, c.kind) for c in cases) == [
        ("sin_oro_en_fragmentos", "missing"),
        ("todo_es_oro", "answerable"),
    ]


def test_score_correct_answer_with_the_right_citation() -> None:
    case = compare.Case("a", "answerable", "q", ("1815",), ("Nada.", "Fue en 1815."))
    result = compare.score(case, "Ocurrió en el año 1815 [2].", ["Fue en 1815."])
    assert result == {"abstained": False, "correct": True, "cited_right": True, "cited": True}


def test_score_does_not_take_the_citation_number_as_the_answer() -> None:
    case = compare.Case("a", "answerable", "q", ("2",), ("Hay 2.",))
    result = compare.score(case, "Hay tres [2].", [])
    assert result["correct"] is False


def test_score_abstention() -> None:
    case = compare.Case("a", "missing", "q", ("1815",), ("Nada.",))
    result = compare.score(case, None, [])
    assert result == {"abstained": True, "correct": False, "cited_right": False, "cited": False}


def test_summarize_separates_the_two_kinds_and_errors() -> None:
    ok = {"abstained": False, "correct": True, "cited_right": True, "cited": True}
    no = {"abstained": True, "correct": False, "cited_right": False, "cited": False}
    records: list[dict[str, Any]] = [
        {"kind": "answerable", "error": None, "latency_ms": 100.0, **ok},
        {"kind": "answerable", "error": None, "latency_ms": 300.0, **no},
        {"kind": "missing", "error": None, "latency_ms": 200.0, **no},
        {"kind": "missing", "error": "LLMError"},
    ]
    summary = compare.summarize(records)
    assert summary["answerable"]["correct"]["successes"] == 1
    assert summary["answerable"]["abstained"]["total"] == 2
    assert summary["missing"]["abstained"]["successes"] == 1
    assert summary["missing"]["abstained"]["total"] == 1
    assert summary["errors"] == 1
    assert summary["latency_ms"]["p50"] == 200.0
