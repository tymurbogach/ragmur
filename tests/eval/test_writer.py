"""Funciones puras de la comparación de redactores."""

import pytest

from eval.phase1 import writer


def rows(*correct: float, f1: float = 0.5, seconds: float = 1.0) -> dict[str, dict[str, float]]:
    return {f"q{i}": {"correct": c, "f1": f1, "seconds": seconds} for i, c in enumerate(correct)}


def test_score_counts_an_abstention_as_zero_and_ignores_citations() -> None:
    scored = writer.score(
        [
            {"id": "a", "abstained": False, "answer": "Nació en 1987 [1].", "seconds": 0.4},
            {"id": "b", "abstained": True, "answer": None, "seconds": 0.2},
        ],
        {"a": "1987", "b": "1990"},
    )
    assert scored["a"]["correct"] == 1 and scored["a"]["f1"] > 0
    assert scored["b"] == {"correct": 0.0, "f1": 0.0, "seconds": 0.2}


def test_all_gates_pass_with_a_clear_gain() -> None:
    result = writer.compare(rows(*[0.0] * 40), rows(*[1.0] * 40), (100, 95, 600), (87, 80, 245))
    assert result["passed"] is True


@pytest.mark.parametrize(
    ("new", "missing", "trap", "failing"),
    [
        (rows(*[1.0] * 40, f1=0.4), (100, 100, 600), (87, 87, 245), "f1"),
        (rows(*[1.0] * 40), (100, 81, 600), (87, 87, 245), "missing"),
        (rows(*[1.0] * 40), (100, 100, 600), (87, 88, 245), "traps"),
        (rows(*[1.0] * 40, seconds=2.1), (100, 100, 600), (87, 87, 245), "latency"),
        (rows(*[0.0] * 40), (100, 100, 600), (87, 87, 245), "accuracy"),
    ],
)
def test_each_gate_fails_on_its_own(
    new: dict[str, dict[str, float]],
    missing: tuple[int, int, int],
    trap: tuple[int, int, int],
    failing: str,
) -> None:
    result = writer.compare(rows(*[0.0] * 40), new, missing, trap)
    assert [name for name, ok in result["checks"].items() if not ok] == [failing]


def test_refuses_to_compare_different_questions() -> None:
    with pytest.raises(ValueError, match="mismas preguntas"):
        writer.compare(rows(1.0), rows(1.0, 1.0), (1, 1, 1), (1, 1, 1))
