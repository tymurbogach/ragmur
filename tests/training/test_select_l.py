"""Tests sintéticos de las decisiones del ciclo L (sin datos reales)."""

from __future__ import annotations

from typing import Any

import pytest

from training import select_l

HIGH, LOW = 0.95, 0.10  # B1 apoya / no apoya


def pair(
    label: str, b1: float, md: float, gold: str | None = None, rid: str = "x"
) -> tuple[dict[str, Any], dict[str, Any]]:
    base = {"id": rid, "label": label, "group": rid, "contradiction": 0.0}
    if gold:
        base["gold"] = gold
    return base | {"entailment": b1}, base | {"entailment": md}


def test_double_key_needs_both_models() -> None:
    b, m = pair("supported", HIGH, 0.04)
    assert select_l.accepted(b, m, None)
    assert select_l.accepted(b, m, 0.02)
    assert not select_l.accepted(b, m, 0.05)
    low_b, low_m = pair("supported", LOW, 0.99)
    assert not select_l.accepted(low_b, low_m, 0.01)


def test_join_refuses_different_rows_or_labels() -> None:
    b, m = pair("supported", HIGH, 0.5, rid="1")
    with pytest.raises(ValueError, match="mismas filas"):
        select_l.join([b], [m | {"id": "2"}])
    with pytest.raises(ValueError, match="etiqueta"):
        select_l.join([b], [m | {"label": "unsupported"}])


def _sets(target: list[Any], guard_pos_md: float) -> dict[str, list[Any]]:
    guard = [pair("supported", HIGH, guard_pos_md, rid=str(i)) for i in range(100)]
    sets = {name: list(guard) for name in select_l.GUARDS}
    sets[select_l.TARGET] = target + guard
    return sets


def test_choose_picks_strongest_feasible_veto_and_lowest_neutral_fs() -> None:
    # 10 neutrales aceptadas por B1; mDeBERTa les da 0.004: un veto >= 0.005 las quita.
    target = [pair("unsupported", HIGH, 0.004, "neutral", f"n{i}") for i in range(10)]
    decision = select_l.choose(_sets(target, guard_pos_md=0.9))
    assert decision["veto"] == 0.005  # menor v con el FS neutral mínimo (0)
    assert decision["target_drop"] == pytest.approx(1.0)
    assert not decision["futile"]


def test_choose_is_futile_when_no_veto_keeps_recall() -> None:
    target = [pair("unsupported", HIGH, 0.0001, "neutral", f"n{i}") for i in range(10)]
    # Los positivos de guarda tienen implicación 0.0005: cualquier v de la rejilla los veta.
    decision = select_l.choose(_sets(target, guard_pos_md=0.0005))
    assert decision["veto"] is None
    assert decision["futile"]


def test_adoption_requires_neutral_drop_and_bounded_recall_loss() -> None:
    neutrals = [pair("unsupported", HIGH, 0.001, "neutral", f"n{i}") for i in range(20)]
    neutrals += [pair("unsupported", LOW, 0.9, "neutral", f"m{i}") for i in range(80)]
    positives = [pair("supported", HIGH, 0.9, "entailment", f"p{i}") for i in range(100)]
    result = select_l.adoption(neutrals + positives, veto=0.01)
    assert result["neutral_rows_vetoed"] == 20
    assert result["neutral_fs_drop"] == pytest.approx(0.20)
    assert result["mcnemar_p"] < 0.05
    assert result["adopt"]
    lossy = [pair("supported", HIGH, 0.001, "entailment", f"q{i}") for i in range(10)]
    worse = select_l.adoption(neutrals + positives + lossy, veto=0.01)
    assert not worse["b_recall"]
    assert not worse["adopt"]


def test_figures_report_neutral_false_support() -> None:
    rows = [pair("unsupported", HIGH, 0.001, "neutral", "a"), pair("supported", HIGH, 0.9, rid="b")]
    out = select_l.figures(rows, 0.01)
    assert out["neutral_false_support"] == 0.0
    assert out["recall"] == 1.0
