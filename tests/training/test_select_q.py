"""Tests de las decisiones del ciclo Q con filas puntuadas inventadas."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from training import select_q as q

DEPLOYED = (q.B1_SUPPORTED, q.B1_WEAK)


def row(
    number: int, label: str, entailment: float, group: str | None = None, **meta: Any
) -> dict[str, Any]:
    return {
        "id": f"r{number}",
        "label": label,
        "group": group or f"g{number}",
        "entailment": entailment,
        "contradiction": 0.0,
        "rejected": False,
        "per_premise": [(entailment, 0.0)],
        **meta,
    }


def block(start: int, label: str, scores: list[float], **meta: Any) -> list[dict[str, Any]]:
    return [row(start + i, label, s, **meta) for i, s in enumerate(scores)]


# --- Umbrales -----------------------------------------------------------------------------


def test_thresholds_pick_lowest_value_meeting_both_targets() -> None:
    # SEAHORSE: 10 negativos; con FS <= 10 % puede aceptarse 1 (el de 0,7).
    seahorse = block(0, "unsupported", [0.1] * 8 + [0.7, 0.9]) + block(20, "supported", [0.95])
    # InferES: 20 negativos; con FS <= 5 % puede aceptarse 1 (el de 0,6).
    inferes = block(40, "unsupported", [0.1] * 18 + [0.6, 0.8]) + block(70, "supported", [0.95])
    supported, weak = q.thresholds({"dev_seahorse": seahorse, "dev_inferes": inferes})
    # SEAHORSE pide > 0,7 y InferES > 0,6: gana el más exigente, redondeado hacia arriba.
    assert supported == pytest.approx(0.70001)
    assert supported >= 0.7
    # weak (FS <= 25 %): SEAHORSE acepta 2 de 10, InferES 5 de 20; el umbral es > 0,1.
    assert weak == pytest.approx(0.10001)


def test_thresholds_never_put_weak_above_support() -> None:
    rows = block(0, "unsupported", [0.5] * 10) + block(20, "supported", [0.9])
    supported, weak = q.thresholds({"dev_seahorse": rows, "dev_inferes": rows})
    assert weak <= supported


# --- float16 ------------------------------------------------------------------------------


def _pair(scores32: list[float], deltas: list[float]) -> tuple[list[Any], list[Any]]:
    fp32 = block(0, "unsupported", scores32)
    fp16 = [r | {"entailment": r["entailment"] + d} for r, d in zip(fp32, deltas, strict=True)]
    return fp16, fp32


def test_fp16_passes_when_identical_and_faster() -> None:
    fp16, fp32 = _pair([0.1] * 300, [0.001] * 300)
    result = q.fp16_set(fp16, fp32, p95_fp16=70.0, p95_fp32=100.0)
    assert result["pass"]


def test_fp16_single_net_flip_to_supported_rejects() -> None:
    fp16, fp32 = _pair([0.1] * 299 + [0.80115], [0.0] * 299 + [0.00002])
    result = q.fp16_set(fp16, fp32, p95_fp16=50.0, p95_fp32=100.0)
    assert result["checks"]["agreement"]
    assert not result["checks"]["false_support_not_higher"]
    assert not result["pass"]


def test_fp16_large_delta_or_small_gain_rejects() -> None:
    fp16, fp32 = _pair([0.1] * 100, [0.0] * 97 + [0.05] * 3)
    assert not q.fp16_set(fp16, fp32, 50.0, 100.0)["checks"]["p99_delta"]
    fp16, fp32 = _pair([0.1] * 100, [0.0] * 100)
    assert not q.fp16_set(fp16, fp32, 85.0, 100.0)["checks"]["latency_gain"]


def test_fp16_low_agreement_rejects() -> None:
    fp16, fp32 = _pair([0.6] * 100, [0.0] * 99 + [-0.2])
    assert not q.fp16_set(fp16, fp32, 50.0, 100.0)["checks"]["agreement"]


# --- Inutilidad ---------------------------------------------------------------------------


def _built(date_fs: int, quantity_fs: int) -> list[dict[str, Any]]:
    dates = block(0, "unsupported", [0.99] * date_fs + [0.1] * (100 - date_fs), type="date")
    numbers = block(
        200, "unsupported", [0.99] * quantity_fs + [0.1] * (100 - quantity_fs), type="quantity"
    )
    return dates + numbers


@pytest.mark.parametrize(
    ("date_fs", "quantity_fs", "train"),
    [(15, 10, True), (14, 50, False), (50, 9, False), (30, 30, True)],
)
def test_futility_by_type(date_fs: int, quantity_fs: int, train: bool) -> None:
    assert q.futility(_built(date_fs, quantity_fs))["train_q1"] is train


# --- Puerta -------------------------------------------------------------------------------


def _practice(
    recall: float = 0.6,
    memerag_fs: float = 0.3,
    date_fs: float = 0.4,
    swapped_fs: float = 0.4,
    hard_recall: float = 0.6,
) -> dict[str, list[dict[str, Any]]]:
    def part(start: int, share: float, label: str, kind: str = "", cls: str = "") -> list[Any]:
        hits = round(share * 100)
        meta = {"type": kind, "class": cls} if kind else {}
        return block(start, label, [0.99] * hits + [0.1] * (100 - hits), **meta)

    sets = {
        name: part(i * 1000, recall, "supported") + part(i * 1000 + 500, 0.05, "unsupported")
        for i, name in enumerate(q.TARGETS)
    }
    sets[q.MEMERAG] = part(5000, recall, "supported") + part(5500, memerag_fs, "unsupported")
    sets[q.PRACTICE_BUILT] = (
        part(7000, date_fs, "unsupported", "date", "absent")
        + part(7200, swapped_fs, "unsupported", "date", "swapped")
        + part(7400, hard_recall, "supported", "date", "hard")
    )
    return sets


def test_gate_passes_with_clear_date_gain_and_no_losses() -> None:
    current = _practice()
    candidate = _practice(date_fs=0.3, swapped_fs=0.3)
    assert q.gate(candidate, current, DEPLOYED)["pass"]


@pytest.mark.parametrize(
    ("change", "check"),
    [
        ({"recall": 0.54}, "recall:dev_seahorse"),
        ({"hard_recall": 0.54}, "recall:hard_positive"),
        ({"memerag_fs": 0.36}, "memerag_fs"),
        ({"date_fs": 0.4, "swapped_fs": 0.38}, "fs_drop:dates"),
        ({"date_fs": 0.2, "swapped_fs": 0.4}, "fs_drop:dates_swapped"),
    ],
)
def test_gate_each_condition_can_fail(change: dict[str, float], check: str) -> None:
    current = _practice()
    candidate = _practice(**({"date_fs": 0.3, "swapped_fs": 0.3} | change))
    result = q.gate(candidate, current, DEPLOYED)
    assert not result["checks"][check]
    assert not result["pass"]


def test_choose_epoch_prefers_passing_then_balanced_accuracy() -> None:
    results: dict[str, Any] = {
        "q1-e1": {"gate": {"pass": True}, "mean_balanced_accuracy": 0.7},
        "q1-e2": {"gate": {"pass": False}, "mean_balanced_accuracy": 0.9},
    }
    assert q.choose_epoch(results) == "q1-e1"
    results["q1-e2"]["gate"]["pass"] = True
    assert q.choose_epoch(results) == "q1-e2"
    results["q1-e2"]["mean_balanced_accuracy"] = 0.7
    assert q.choose_epoch(results) == "q1-e1"
    assert q.choose_epoch({"q1-e1": {"gate": {"pass": False}, "mean_balanced_accuracy": 1}}) is None


# --- Viabilidad y estadística ------------------------------------------------------------


def test_half_width_known_case() -> None:
    # d = 0,1, n = 400, sin efecto de grupo: 1,96 * sqrt(0,00025) = 0,03099.
    assert q.half_width(0.1, 400, 7, 0.0) == pytest.approx(0.030990, abs=1e-6)
    # Con m = 7 y rho = 0,5 el efecto de grupo es sqrt(4) = 2.
    assert q.half_width(0.1, 400, 7, 0.5) == pytest.approx(0.061980, abs=1e-6)


def test_intraclass_bounds() -> None:
    assert q.intraclass([1, 1, 0, 0], ["a", "a", "b", "b"]) == pytest.approx(1.0)
    assert q.intraclass([1, 0, 1, 0], ["a", "a", "b", "b"]) == 0.0
    assert q.intraclass([1.0], ["a"]) == 0.0


def test_mcnemar_exact_hand_values() -> None:
    # 5 a favor y 0 en contra: (1/2)^5.
    assert q.mcnemar_one_sided(5, 0) == pytest.approx(1 / 32)
    # 8 a favor y 2 en contra: (C(10,8) + C(10,9) + C(10,10)) / 2^10 = 56 / 1024.
    assert q.mcnemar_one_sided(8, 2) == pytest.approx(56 / 1024)
    assert q.mcnemar_one_sided(0, 0) == 1.0


def test_wilson_known_case() -> None:
    low, high = q.wilson(5, 10)
    assert low == pytest.approx(0.2366, abs=1e-4)
    assert high == pytest.approx(0.7634, abs=1e-4)


def test_paired_bootstrap_reproducible_and_paired() -> None:
    old = [
        row(i, "unsupported", 0.99 if i % 4 == 0 else 0.1, group=f"g{i // 3}") for i in range(60)
    ]
    new = [r | {"entailment": 0.1} if i % 8 == 0 else dict(r) for i, r in enumerate(old)]
    first = q.paired_bootstrap(new, old, DEPLOYED, DEPLOYED, "fs")
    assert first == q.paired_bootstrap(new, old, DEPLOYED, DEPLOYED, "fs")
    assert first[1] <= 0.0
    # Mismo modelo contra sí mismo: la diferencia es 0 en todas las réplicas.
    assert q.paired_bootstrap(old, old, DEPLOYED, DEPLOYED, "fs") == (0.0, 0.0)


def test_rows_must_match() -> None:
    with pytest.raises(ValueError, match="mismas filas"):
        q.paired_bootstrap(
            block(0, "supported", [0.9]), block(1, "supported", [0.9]), DEPLOYED, DEPLOYED, "recall"
        )


def test_feasibility_uses_discordance_and_limits() -> None:
    current = {
        "dev_seahorse": block(0, "unsupported", [0.1] * 1000)
        + block(2000, "supported", [0.9] * 1000),
        "dev_inferes": block(5000, "unsupported", [0.1] * 1000)
        + block(7000, "supported", [0.9] * 1000),
    }
    same = q.feasibility(current, current, DEPLOYED)
    assert same["pass"]
    assert same["exam_mface"]["fs"]["half_width"] == 0.0
    flipped = {
        n: [r | {"entailment": 1 - r["entailment"]} for r in rows] for n, rows in current.items()
    }
    assert not q.feasibility(flipped, current, DEPLOYED)["pass"]


# --- Adopción -----------------------------------------------------------------------------


def _exam(
    date_fs: int = 50,
    swapped_fs: int = 50,
    human_fs: int = 10,
    human_recall: int = 60,
    hard_recall: int = 60,
) -> dict[str, list[dict[str, Any]]]:
    def part(start: int, hits: int, label: str, kind: str = "", cls: str = "") -> list[Any]:
        meta = {"type": kind, "class": cls} if kind else {}
        return block(start, label, [0.99] * hits + [0.1] * (100 - hits), **meta)

    sets = {
        name: part(i * 1000, human_recall, "supported")
        + part(i * 1000 + 500, human_fs, "unsupported")
        for i, name in enumerate(q.EXAM_HUMAN)
    }
    sets[q.EXAM_BUILT] = (
        part(5000, date_fs, "unsupported", "date", "absent")
        + part(5200, swapped_fs, "unsupported", "date", "swapped")
        + part(5400, hard_recall, "supported", "date", "hard")
    )
    return sets


def test_adoption_passes_on_clear_gain() -> None:
    result = q.adoption(_exam(date_fs=30, swapped_fs=30), _exam(), DEPLOYED)
    assert result["adopt"]


@pytest.mark.parametrize(
    ("change", "condition"),
    [
        ({"date_fs": 49, "swapped_fs": 49}, "a"),
        ({"date_fs": 20, "swapped_fs": 50}, "a"),
        ({"human_fs": 18}, "b"),
        ({"human_recall": 50}, "c"),
        ({"hard_recall": 50}, "c"),
        ({"human_fs": 11}, "d"),
    ],
)
def test_adoption_each_condition_can_fail(change: dict[str, int], condition: str) -> None:
    candidate = _exam(**({"date_fs": 30, "swapped_fs": 30} | change))
    result = q.adoption(candidate, _exam(), DEPLOYED)
    assert not result[condition]["pass"]
    assert not result["adopt"]


def test_adoption_requires_one_case_per_article() -> None:
    sets = _exam()
    sets[q.EXAM_BUILT] = [r | {"group": "same"} for r in sets[q.EXAM_BUILT]]
    with pytest.raises(ValueError, match="un caso por artículo"):
        q.adoption(sets, sets, DEPLOYED)


def test_breakdown_counts_list_values_in_each_group() -> None:
    rows = [
        row(0, "unsupported", 0.99, system_group=["human", "controlled"]),
        row(1, "unsupported", 0.1, system_group="human"),
    ]
    out = q.breakdown(rows, "system_group", DEPLOYED)
    assert out["human"]["false_support"] == 0.5
    assert out["controlled"]["false_support"] == 1.0


# --- Guarda de una lectura ----------------------------------------------------------------


def test_exam_lock_refuses_missing_repeated_or_changed(tmp_path: Path) -> None:
    lock = tmp_path / "lock.json"
    with pytest.raises(RuntimeError, match="falta el candado"):
        q.check_exam_lock(lock)
    scores = tmp_path / "b1-fp32" / "exam_mface.scores.json"
    scores.parent.mkdir()
    scores.write_text("{}", encoding="utf-8")
    entry = {"b1-fp32/exam_mface.scores.json": q.sha256(scores)}
    lock.write_text(json.dumps({"runs": 2, "scores": entry}), encoding="utf-8")
    with pytest.raises(RuntimeError, match="2 veces"):
        q.check_exam_lock(lock)
    lock.write_text(json.dumps({"runs": 1, "scores": entry}), encoding="utf-8")
    assert q.check_exam_lock(lock)["runs"] == 1
    scores.write_text("{ }", encoding="utf-8")
    with pytest.raises(RuntimeError, match="cambió"):
        q.check_exam_lock(lock)


def test_load_set_joins_metadata_by_id(tmp_path: Path) -> None:
    folder, meta = tmp_path / "b1-fp32", tmp_path / "meta"
    folder.mkdir()
    meta.mkdir()
    payload = {"dtype": "float32", "rows": [row(0, "supported", 0.9)]}
    (folder / "x.scores.json").write_text(json.dumps(payload), encoding="utf-8")
    (meta / "x.meta.json").write_text(
        json.dumps({"r0": {"type": "date", "label": "x"}}), encoding="utf-8"
    )
    rows, header = q.load_set(folder, "x", meta)
    assert rows[0]["type"] == "date"
    assert rows[0]["label"] == "supported"  # la fila puntuada manda sobre los metadatos
    assert header == {"dtype": "float32"}


def test_constants_match_preregistration() -> None:
    assert q.SEED == 20261212
    assert q.DRAWS == 10_000
    assert q.TARGETS == {"dev_seahorse": 0.10, "dev_inferes": 0.05}
    assert q.FUTILITY_MIN_FS == {"date": 0.15, "quantity": 0.10}
    assert math.isclose(q.B1_SUPPORTED, 0.80116)
    assert math.isclose(q.B1_WEAK, 0.52055)
    assert len(q.INPUT_SHA256) == 9


def test_breakdown_crosses_two_fields() -> None:
    rows = [
        row(0, "unsupported", 0.99, type="date", **{"class": "swapped"}),
        row(1, "unsupported", 0.1, type="quantity", **{"class": "swapped"}),
    ]
    out = q.breakdown(rows, "type+class", DEPLOYED)
    assert out["date+swapped"]["false_support"] == 1.0
    assert out["quantity+swapped"]["false_support"] == 0.0


def test_load_set_rejects_metadata_that_misses_rows(tmp_path: Path) -> None:
    (tmp_path / "x.scores.json").write_text(
        json.dumps({"rows": [row(0, "supported", 0.9), row(1, "supported", 0.9)]}),
        encoding="utf-8",
    )
    (tmp_path / "x.meta.json").write_text(json.dumps({"r0": {}}), encoding="utf-8")
    with pytest.raises(ValueError, match="no cubren"):
        q.load_set(tmp_path, "x", tmp_path)


def test_step_exam_end_to_end_on_synthetic_scores(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exam_root, meta = tmp_path / "exam", tmp_path / "meta"
    meta.mkdir()
    sets = _exam()
    sets[q.EXAM_RAGQUAS] = block(9000, "unsupported", [0.1, 0.99], type="quantity")
    sets["exam_mface"] = [
        r | {"system_group": ["human"], "unanimous": n % 2 == 0}
        for n, r in enumerate(sets["exam_mface"])
    ]
    sets["exam_esxnli_a"] = [r | {"gold": "neutral", "genre": "x"} for r in sets["exam_esxnli_a"]]
    scores: dict[str, str] = {}
    for model, dtype in ((q.B1, "float32"), (q.B1_FP16, "float16")):
        (exam_root / model).mkdir(parents=True)
        for name, rows in sets.items():
            path = exam_root / model / f"{name}.scores.json"
            plain = [
                {k: r[k] for k in ("id", "label", "group", "entailment", "contradiction")}
                for r in rows
            ]
            header = {"dtype": dtype, "max_length": 512, "rows": plain}
            path.write_text(json.dumps(header), encoding="utf-8")
            scores[f"{model}/{name}.scores.json"] = q.sha256(path)
    for name, rows in sets.items():
        fields = {r["id"]: {k: v for k, v in r.items() if k not in plain[0]} for r in rows}
        (meta / f"{name}.meta.json").write_text(json.dumps(fields), encoding="utf-8")
    lock = exam_root / "lock.json"
    lock.write_text(json.dumps({"runs": 1, "scores": scores}), encoding="utf-8")
    monkeypatch.setattr(q, "EXAM_LOCK", lock)
    monkeypatch.setattr(q, "META", meta)
    monkeypatch.setattr(q, "RESULTS", tmp_path / "results")
    report = q.step_exam()
    assert set(report["b1"]) == set(q.EXAM_SETS)
    assert "unanimous_only" in report["b1"]["exam_mface"]
    assert "date+swapped" in report["b1"][q.EXAM_BUILT]["by"]["type+class"]
    assert set(report["context"]) == {q.B1_FP16}
    assert "q1" not in report
    assert "sintético" in q.summary("exam", report)


def test_class_names_match_the_case_builder() -> None:
    import inspect

    from eval.construct import perturb

    source = inspect.getsource(q)
    for name in ('"swapped"', '"hard"'):
        assert name in source
    assert {"swapped", "hard"} <= set(perturb.CLASSES)
    assert '"negative-swapped"' not in source
    assert '"hard-positive"' not in source
