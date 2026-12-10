"""Pruebas del ciclo M sin datos descargados ni modelos."""

from __future__ import annotations

from typing import Any

import pytest

from training import combine_m, finetune_m, select_m


def _row(label: str, entailment: float, contradiction: float = 0.0, **extra: Any) -> dict[str, Any]:
    return {
        "id": extra.get("id", f"{label}-{entailment}-{contradiction}"),
        "label": label,
        "group": extra.get("group", "g"),
        "entailment": entailment,
        "contradiction": contradiction,
        "per_premise": extra.get("per_premise", [(entailment, contradiction)]),
    }


def test_best_ignora_la_contradiccion_de_otro_fragmento() -> None:
    row = _row("supported", 0.95, 0.9, per_premise=[(0.95, 0.01), (0.02, 0.9)])

    assert combine_m.d7(row, 0.9) == "contradicted"
    assert combine_m.best(row, 0.9) == "supported"


def test_threshold_for_respeta_el_maximo() -> None:
    rows = [_row("unsupported", v / 100) for v in range(0, 100, 5)]
    rows += [_row("supported", 0.99)]

    value = combine_m.threshold_for(rows, combine_m.d7, 0.05)

    assert combine_m.figures(rows, combine_m.d7, value)["false_support"] <= 0.05
    assert combine_m.figures(rows, combine_m.d7, value - 1e-6)["false_support"] > 0.05


def test_binary_nunca_contradice() -> None:
    assert select_m.binary(_row("supported", 0.2, 0.99), 0.5) == "unsupported"


def test_compare_exige_las_mismas_frases() -> None:
    rows = [_row("supported", 0.9, id="a"), _row("unsupported", 0.1, id="b")]
    with pytest.raises(ValueError, match="mismas frases"):
        select_m.compare({"x": rows}, {"x": rows[::-1]}, ("d7", 0.5), ("d7", 0.5), {"x": 0.1}, "es")


def test_compare_aprueba_una_mejora_clara() -> None:
    old = [_row("supported", 0.4, id=f"p{i}", group=str(i)) for i in range(30)]
    old += [_row("unsupported", 0.1, id=f"n{i}", group=str(i)) for i in range(30)]
    new = [r | {"entailment": 0.95} if r["label"] == "supported" else r for r in old]

    result = select_m.compare({"x": new}, {"x": old}, ("d7", 0.9), ("d7", 0.9), {"x": 0.1}, "es")

    assert result["checks"]["pass"]
    assert result["gain_95"][0] > 0


def test_dos_clases() -> None:
    assert finetune_m.binary_indices({0: "entailment", 1: "not_entailment"}) == (0, 1)
    with pytest.raises(ValueError, match="dos clases"):
        finetune_m.binary_indices({0: "entailment", 1: "neutral", 2: "contradiction"})
    items = [{"label": "supported"}, {"label": "contradicted"}, {"label": "not_supported"}]
    assert [i["target"] for i in finetune_m.to_binary(items, 0, 1)] == [0, 1, 1]
