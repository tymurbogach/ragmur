"""Construcción del examen nuevo en español, sin modelos."""

from typing import Any

from eval.phase1 import fresh_es


def question(kind: str) -> dict[str, Any]:
    return {"id": "q", "kind": kind, "docid": "d0", "golds": ["1987"]}


def hit(docid: str, text: str) -> dict[str, Any]:
    return {"docid": docid, "text": text, "score": 1.0}


HITS = [hit("d0", "origen"), hit("d1", "fue en 1987")] + [hit(f"x{i}", "otra") for i in range(6)]


def test_a_trap_loses_the_source_paragraph_and_the_answer() -> None:
    chunks = fresh_es.select_chunks(question("trap"), HITS)
    assert chunks is not None
    assert [c["docid"] for c in chunks] == ["x0", "x1", "x2", "x3", "x4"]


def test_a_trap_without_five_chunks_left_is_dropped() -> None:
    assert fresh_es.select_chunks(question("trap"), HITS[:6]) is None


def test_an_answerable_case_needs_the_answer_in_its_top_five() -> None:
    assert fresh_es.select_chunks(question("answerable"), HITS) is not None
    assert fresh_es.select_chunks(question("answerable"), HITS[2:]) is None


def test_fresh_questions_exclude_the_scoreboard_sample() -> None:
    everything = [{"id": str(i)} for i in range(40)]
    chosen = fresh_es.fresh_questions(everything, everything[:10], per_kind=5)
    assert {q["id"] for q in chosen}.isdisjoint({str(i) for i in range(10)})
    assert [q["kind"] for q in chosen] == ["trap"] * 5 + ["answerable"] * 5


def test_only_the_warning_changes_between_before_and_after() -> None:
    cases = [
        {"id": "t", "kind": "trap", "golds": ["x"], "chunks": [{"score": 9.0}]},
        {"id": "a", "kind": "answerable", "golds": ["1987"], "chunks": [{"score": 9.0}]},
    ]
    answers: list[dict[str, Any]] = [
        {"id": "t", "answer": "algo", "abstained": False, "blind": 0.999, "blind_seconds": 0.3},
        {"id": "a", "answer": "en 1987", "abstained": False, "blind": 0.1, "blind_seconds": 0.3},
    ]
    result = fresh_es.measure(cases, answers)
    assert result["today"]["traps_unwarned"]["count"] == 1
    assert result["with_check"]["traps_unwarned"]["count"] == 0
    assert result["with_check"]["false_alarms"]["count"] == 0
