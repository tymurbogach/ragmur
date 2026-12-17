"""Lectura del veredicto del revisor y cuenta de avisos, sin modelo."""

from typing import Any

import pytest

from eval.phase1 import check


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("SI", True),
        ("Sí.", True),
        ("NO", False),
        ("«no»", False),
        ("yes", True),
        ("El plazo no supera las 48 horas.\nSI", True),
        ("NINGUNA\nNO", False),
        ("quizá", None),
        ("", None),
    ],
)
def test_parse_verdict(text: str, expected: bool | None) -> None:
    assert check.parse_verdict(text) is expected


def test_the_blind_prompt_never_sees_the_answer() -> None:
    case = {"question": "¿Plazo?", "chunks": [{"text": "uno"}]}
    assert "48 horas" not in check.user_message("blind", case, "48 horas [1].")
    assert "48 horas" in check.user_message("exact", case, "48 horas [1].")


def answer(case_id: str, cited: bool = False) -> dict[str, Any]:
    return {"id": case_id, "abstained": False, "cited_relevant": cited, "answer": "x"}


def test_measure_adds_the_check_to_the_search_score_warning() -> None:
    strong = [{"score": 5.0}]
    cases = [
        {"id": "t1", "kind": "trap", "chunks": strong},
        {"id": "t2", "kind": "trap", "chunks": [{"score": -3.0}]},
        {"id": "t3", "kind": "trap", "chunks": strong},
        {"id": "a1", "kind": "answerable", "chunks": strong},
    ]
    answers = [answer("t1"), answer("t2"), answer("t3"), answer("a1", cited=True)]
    checks: list[dict[str, Any]] = [
        {"id": "t1", "approved": False, "seconds": 0.3},
        {"id": "t2", "approved": True, "seconds": 0.3},
        {"id": "t3", "approved": None, "seconds": 0.3},
        {"id": "a1", "approved": True, "seconds": 0.3},
    ]
    result = check.measure(cases, answers, checks)
    assert result["today"]["traps_unwarned"]["count"] == 2
    assert result["with_check"]["traps_unwarned"]["count"] == 1
    assert result["with_check"]["false_alarms"]["count"] == 0
    assert result["relative_drop_percent"] == 50.0


def test_measure_refuses_a_partial_run() -> None:
    cases = [{"id": "t1", "kind": "trap", "chunks": [{"score": 5.0}]}]
    with pytest.raises(SystemExit):
        check.measure(cases, [answer("t1")], [{"id": "otro", "approved": True, "seconds": 0.1}])
