"""Pruebas del reparto de datos del reentrenamiento, con filas inventadas."""

import pytest

from training import prepare


def _row(index: int, topic: str, premise: str | None = None, anno: str = "Crowd") -> dict[str, str]:
    return {
        "ID": f"id-{index}",
        "Topic": topic,
        "Premise": premise or f"premisa {index}",
        "Hypothesis": f"hipótesis {index}",
        "Label": ("ent", "neutral", "cnt")[index % 3],
        "Anno_Type": anno,
    }


def test_split_separates_topics_and_drops_automated() -> None:
    rows = [_row(i, "1") for i in range(40)] + [_row(100 + i, "6") for i in range(5)]
    rows.append(_row(200, "2", anno="Automated"))
    parts = prepare.split(rows)
    assert len(parts["exam"]) == 5
    assert len(parts["train"]) + len(parts["validation"]) == 40
    assert all(row["Topic"] == "6" for row in parts["exam"])
    assert all(row["Anno_Type"] != "Automated" for rows_ in parts.values() for row in rows_)


def test_same_premise_stays_in_one_half() -> None:
    rows = [_row(i, "3", premise="la misma premisa") for i in range(6)]
    parts = prepare.split(rows)
    assert (len(parts["train"]), len(parts["validation"])) in {(6, 0), (0, 6)}


def test_exam_premise_in_training_fails() -> None:
    rows = [_row(1, "1", premise="compartida"), _row(2, "6", premise="Compartida ")]
    parts = prepare.split(rows)
    with pytest.raises(ValueError, match="examen"):
        prepare.check_disjoint(parts)


def test_describe_has_no_text() -> None:
    parts = prepare.split([_row(i, "1") for i in range(10)])
    text = str(prepare.describe(parts))
    assert "premisa" not in text and "hipótesis" not in text
