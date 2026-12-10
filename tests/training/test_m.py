"""Pruebas del ciclo M sin datos descargados ni modelos."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from eval import inferes
from training import combine_m, finetune_m, prepare_m, prepare_y, select_m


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


def _inferes_rows() -> list[dict[str, str]]:
    return [
        {
            "ID": f"r{i}",
            "Premise": f"Premisa número {i} del tema {topic}.",
            "Hypothesis": f"Hipótesis {i}.",
            "Label": "ent",
            "Topic": topic,
            "Anno_Type": "Manual",
        }
        for i, topic in enumerate(["1", "2", *(["6", "10"] * 6)])
    ]


def test_exam_inferes_solo_temas_6_y_10(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(inferes, "load_rows", lambda path, part: _inferes_rows())
    monkeypatch.setattr(prepare_y, "read_jsonl", lambda path: [])
    monkeypatch.setattr(prepare_m, "OUT_DIR", tmp_path)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"parts": {}, "shared_premises": {}}), encoding="utf-8")
    monkeypatch.setattr(prepare_m, "MANIFEST", manifest)

    part = prepare_m.exam_inferes()

    rows = [json.loads(line) for line in (tmp_path / "exam_inferes.jsonl").open()]
    assert part["pairs"] == 12
    assert {row["topic"] for row in rows} == {"6", "10"}
    assert all(len(row["premises"]) == 5 for row in rows)


def test_exam_inferes_para_si_hay_fuga(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    leaked = {"premises": ["Premisa número 2 del tema 6."]}
    monkeypatch.setattr(inferes, "load_rows", lambda path, part: _inferes_rows())
    monkeypatch.setattr(prepare_y, "read_jsonl", lambda path: [leaked])
    monkeypatch.setattr(prepare_m, "OUT_DIR", tmp_path)

    with pytest.raises(ValueError, match="examen InferES"):
        prepare_m.exam_inferes()
    assert not (tmp_path / "exam_inferes.jsonl").exists()


def test_vetos_del_espanol() -> None:
    old = [_row("unsupported", 0.1, id=f"n{i}") for i in range(20)]
    old += [_row("supported", 0.95, id=f"p{i}") for i in range(20)]
    worse = [r | {"entailment": 0.95} if r["id"] == "n0" else r for r in old]
    current = {"exam_memerag_es": old, "guard_eu": old}

    same = select_m.vetoes(current, current, ("binary", 0.9))
    assert all(v["pass"] for v in same.values())

    result = select_m.vetoes(
        {"exam_memerag_es": worse, "guard_eu": worse}, current, ("binary", 0.9)
    )
    assert not result["exam_memerag_es"]["pass"]
    assert result["guard_eu"]["pass"]
