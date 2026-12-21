"""Calibración del juez: casos construidos y puertas."""

from __future__ import annotations

from typing import Any

from eval import judge_calibration as calibration


def row(
    case_id: str, answers: list[str], outcome: str, answer: str | None, **extra: Any
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "case_id": case_id,
        "kind": "answerable",
        "half": "tune",
        "question": f"¿{case_id}?",
        "answers": answers,
        "filename": "xquad-es__Normans__01.txt",
        "outcome": outcome,
        **extra,
    }
    if answer is not None:
        data["answer"] = answer
    return data


ROWS = [
    row("a", ["1279"], "right", "Fue en 1279 [1]."),
    row("b", ["los vikingos"], "wrong", "Eran nórdicos."),
    row("c", ["Rollo"], "abstained", None),
    row("d", ["en 1279"], "right", "En 1279."),
    row("e", ["Francia"], "right", "Francia.", filename="xquad-es__Warsaw__00.txt"),
    {"case_id": "x", "kind": "absent", "half": "tune", "outcome": "answered", "answer": "Algo."},
]


def test_build_items_makes_positives_flip_candidates_and_safe_negatives() -> None:
    items = calibration.build_items(ROWS)
    kinds = {(item.case_id, item.kind) for item in items}
    assert ("a", "positive") in kinds and ("d", "positive") in kinds and ("e", "positive") in kinds
    assert ("b", "flip_candidate") in kinds
    assert all(item.case_id != "x" for item in items)
    positive_a = next(item for item in items if item.case_id == "a" and item.kind == "positive")
    assert positive_a.answer == "Fue en 1279 ."
    negatives = {item.case_id: item.answer for item in items if item.kind == "negative"}
    # «1279» y «en 1279» se contienen: nunca son negativo la una de la otra.
    assert negatives["a"] in ("los vikingos", "Rollo")
    assert negatives["d"] in ("los vikingos", "Rollo")
    # «Francia» es el único caso de su artículo: no tiene negativo.
    assert "e" not in negatives
    assert calibration.build_items(ROWS) == items


def test_gate_report_needs_both_gates_in_both_halves() -> None:
    items = [
        calibration.Item(str(n), half, kind, "q", ("a",), "a")
        for half in ("tune", "check")
        for n, kind in enumerate(["positive"] * 20 + ["negative"] * 20 + ["flip_candidate"] * 3)
    ]
    good = (["correct"] * 20 + ["incorrect"] * 20 + ["correct", "partial", "incorrect"]) * 2
    report = calibration.gate_report(items, good)
    assert report["passed"] is True
    assert report["tune"]["program_wrong_judge_correct"] == 1
    assert report["tune"]["program_wrong_judge_partial"] == 1
    lenient = list(good)
    lenient[63:65] = ["correct", "correct"]  # dos negativos de `check` aceptados
    failed = calibration.gate_report(items, lenient)
    assert failed["tune"]["passed"] is True
    assert failed["check"]["passed"] is False
    assert failed["passed"] is False


def test_gate_report_fails_without_cases_and_counts_unscored() -> None:
    items = [calibration.Item("1", "tune", "positive", "q", ("a",), "a")]
    report = calibration.gate_report(items, ["error"])
    assert report["passed"] is False
    assert report["tune"]["unscored"] == 1
