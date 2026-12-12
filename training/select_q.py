"""Q03: todas las decisiones del ciclo Q, calculadas por un programa (`training/PLAN.md`, ciclo Q).

- `practice` (Q04): umbrales de práctica de B1, decisión de `float16` y regla de inutilidad.
- `gate` (Q05): umbral de cada época de Q1, puerta, época elegida y viabilidad.
- `exam` (Q06): condiciones de adopción (a)-(d) y desgloses, con la guarda de una lectura.

No carga ningún modelo: lee ficheros de puntuación con el formato de `training.score_m`.
Los metadatos de cada fila (tipo, clase, sistema, género...) llegan en un fichero aparte,
`<conjunto>.meta.json`, que escribe la preparación de Q04: un objeto `id -> campos`, sin texto.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

import numpy as np
from eval.phase1.nli_data import apply_verdict

from training import combine_m

SCORES: Final[Path] = Path("training/.out/q")
META: Final[Path] = Path("training/.data/q")
RESULTS: Final[Path] = Path("eval/results/q-2026-12-12")
EXAM_LOCK: Final[Path] = SCORES / "exam" / "lock.json"

# Lo desplegado (§3.64): la referencia de toda comparación.
B1_SUPPORTED: Final[float] = 0.80116
B1_WEAK: Final[float] = 0.52055
B1: Final[str] = "b1-fp32"
B1_FP16: Final[str] = "b1-fp16"
Q1_EPOCHS: Final[tuple[str, ...]] = ("q1-e1", "q1-e2")
MDEBERTA: Final[tuple[str, float]] = ("mdeberta", 0.90)

# Umbrales: solo estos dos conjuntos los fijan (regla «Umbral y elección» del ciclo M).
TARGETS: Final[dict[str, float]] = {"dev_seahorse": 0.10, "dev_inferes": 0.05}
WEAK_MAX_FS: Final[float] = 0.25
ROUND_DIGITS: Final[int] = 5
MEMERAG: Final[str] = "exam_memerag_es"
PRACTICE_BUILT: Final[str] = "practice_constructed"
PRACTICE_SETS: Final[tuple[str, ...]] = (*TARGETS, MEMERAG, PRACTICE_BUILT)

# float16
FP16_MIN_AGREEMENT: Final[float] = 0.995
FP16_MAX_P99_DELTA: Final[float] = 0.01
FP16_MIN_LATENCY_GAIN: Final[float] = 0.20
LATENCY_FILE: Final[Path] = SCORES / "latency_ab.json"

# Inutilidad: Q1 solo se entrena si B1 falla en los dos tipos.
FUTILITY_MIN_FS: Final[dict[str, float]] = {"date": 0.15, "quantity": 0.10}

# Puerta de Q1 (práctica).
GATE_MAX_RECALL_DROP: Final[float] = 0.05
GATE_MAX_MEMERAG_FS_RISE: Final[float] = 0.05
GATE_MIN_DATE_FS_DROP: Final[float] = 0.05

# Viabilidad: semianchura esperada 1.96 * sqrt(d/n) * sqrt(1 + (m - 1) * rho).
Z: Final[float] = 1.96
FEASIBILITY: Final[dict[str, dict[str, Any]]] = {
    # examen: conjunto de práctica que da d y rho, filas por grupo, n por clase, límite
    "exam_mface": {"source": "dev_seahorse", "m": 7, "neg": 337, "pos": 289, "limit": 0.03},
    "exam_esxnli_a": {"source": "dev_inferes", "m": 3, "neg": 805, "pos": 403, "limit": 0.02},
}

# Examen.
EXAM_HUMAN: Final[tuple[str, ...]] = ("exam_mface", "exam_esxnli_a")
EXAM_BUILT: Final[str] = "exam_constructed"
EXAM_RAGQUAS: Final[str] = "exam_ragquas"
EXAM_SETS: Final[tuple[str, ...]] = (*EXAM_HUMAN, EXAM_BUILT, EXAM_RAGQUAS)
MCNEMAR_ALPHA: Final[float] = 0.05
MAX_FS_RISE: Final[dict[str, float]] = {"exam_esxnli_a": 0.03, "exam_mface": 0.04}
MAX_RECALL_DROP: Final[float] = 0.05
BREAKDOWNS: Final[dict[str, tuple[str, ...]]] = {
    "exam_mface": ("system_group", "unanimous"),
    "exam_esxnli_a": ("gold", "genre"),
    EXAM_BUILT: ("type", "class", "subtype", "type+class", "type+subtype"),
    EXAM_RAGQUAS: ("type",),
}

# Estadística.
SEED: Final[int] = 20261212
DRAWS: Final[int] = 10_000

# Entradas fijadas por SHA-256 (las mismas que `training/PLAN.md`, ciclo Q).
INPUT_SHA256: Final[dict[str, str]] = {
    "q/constructed/train_quantities.jsonl": (
        "dea38dca520a04b6af7c75eadbc8d47bfb638e144c03a282961bdfa53bdb75d5"
    ),
    "q/constructed/practice.jsonl": (
        "d513bf715eec6e11b6bb559c9813c2318158d2653c265e83c59b5697c4046f0f"
    ),
    "q/constructed/exam.jsonl": "3e60f1647caf9a085d2d4c7c520803d9709b37d33621887ac6a96f0b0d9cd5c2",
    "q/constructed/ragquas_exam.jsonl": (
        "a1f697e3a2d2fbba5224483502cc75860f706f268343a557c584a0187229fe41"
    ),
    "mface/mface_annotated_data.csv": (
        "23d84ead1d1d651c858413ee9248e79e52d3b9b39e1ad975f0c18f7877b4d715"
    ),
    "esxnli/esxnli.tsv": "e5a4ac15738511c8d021f66046234482bf57013b861ae536a86d08bef4ac3ffd",
    "training/.data/m/dev_seahorse.jsonl": (
        "e9e157f79c949f1a2ab384ee6dab3c31dbb4358514eb455e67785a358c10fefc"
    ),
    "training/.data/m/dev_inferes.jsonl": (
        "df0e353a7bed7ed5421c67ac5eec1cb2661770ace1ecd70d972343b41d57f254"
    ),
    "training/.data/m/exam_memerag_es.jsonl": (
        "e255aba36aad04b08dd62265c0666004702bd9ad02c4d641ba14c46069aa2f53"
    ),
}

Row = dict[str, Any]
Point = tuple[float, float]  # (umbral de apoyo, umbral weak)
Metric = Callable[[Sequence[Row]], float]


# --- Veredictos y cifras --------------------------------------------------------------


def verdict(row: Row, point: Point) -> str:
    """La regla de `/verify` con los dos umbrales del punto."""
    return apply_verdict(row["entailment"], row["contradiction"], point[0], point[1])


def accepted(row: Row, point: Point) -> bool:
    """La frase cuenta como apoyada."""
    return verdict(row, point) == "supported"


def positives(rows: Sequence[Row]) -> list[Row]:
    return [r for r in rows if r["label"] == "supported"]


def negatives(rows: Sequence[Row]) -> list[Row]:
    return [r for r in rows if r["label"] != "supported"]


def rate(rows: Sequence[Row], point: Point) -> float:
    """Parte de las filas aceptadas como apoyadas (NaN si no hay filas)."""
    return sum(accepted(r, point) for r in rows) / len(rows) if rows else math.nan


def wilson(hits: int, total: int, z: float = Z) -> tuple[float, float]:
    """Intervalo de Wilson al 95 % de una proporción."""
    if total == 0:
        return (math.nan, math.nan)
    p = hits / total
    centre = (p + z * z / (2 * total)) / (1 + z * z / total)
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return (max(0.0, centre - half), min(1.0, centre + half))


def figures(rows: Sequence[Row], point: Point) -> dict[str, Any]:
    """Recall, falso apoyo (FS) y precisión equilibrada (PE), con Wilson."""
    pos, neg = positives(rows), negatives(rows)
    tp = sum(accepted(r, point) for r in pos)
    fp = sum(accepted(r, point) for r in neg)
    recall = tp / len(pos) if pos else math.nan
    fs = fp / len(neg) if neg else math.nan
    return {
        "recall": recall,
        "recall_95": wilson(tp, len(pos)),
        "false_support": fs,
        "false_support_95": wilson(fp, len(neg)),
        "balanced_accuracy": (recall + 1 - fs) / 2,
        "supported": len(pos),
        "not_supported": len(neg),
        "rejected_by_length": sum(bool(r.get("rejected")) for r in rows),
    }


# --- Umbrales ---------------------------------------------------------------------------


def _round_up(value: float) -> float:
    """Redondeo hacia arriba: nunca baja el umbral, así que nunca sube el FS."""
    if not math.isfinite(value):
        return value
    scale = float(10**ROUND_DIGITS)
    rounded = math.ceil(value * scale) / scale
    # El producto en coma flotante puede perder el último bit: nunca devolver menos.
    while rounded < value:
        rounded = (round(rounded * scale) + 1) / scale
    return rounded


def thresholds(sets: Mapping[str, Sequence[Row]]) -> Point:
    """Apoyo: el más bajo con FS <= meta en SEAHORSE e InferES. `weak`: FS <= 25 % (§3.64)."""

    def support(row: Row, value: float) -> str:
        return verdict(row, (value, 0.0))

    def weak(row: Row, value: float) -> str:
        return "supported" if row["entailment"] >= value else "unsupported"

    high = max(combine_m.threshold_for(sets[n], support, TARGETS[n]) for n in TARGETS)
    low = max(combine_m.threshold_for(sets[n], weak, WEAK_MAX_FS) for n in TARGETS)
    supported = _round_up(high)
    return (supported, min(_round_up(low), supported))


# --- Remuestreo y pruebas ----------------------------------------------------------------


def paired_bootstrap(
    new: Sequence[Row], old: Sequence[Row], new_point: Point, old_point: Point, kind: str
) -> tuple[float, float]:
    """Intervalo al 95 % de la diferencia (nuevo - viejo), remuestreando grupos.

    `kind` es `fs` (negativos) o `recall` (positivos). Los dos modelos usan el mismo
    remuestreo de grupos en cada réplica: el intervalo es emparejado.
    """
    _same_rows(new, old)
    wanted = kind == "recall"
    groups: dict[str, list[int]] = {}
    for a, b in zip(new, old, strict=True):
        if (a["label"] == "supported") != wanted:
            continue
        cell = groups.setdefault(str(a["group"]), [0, 0, 0])
        cell[0] += 1
        cell[1] += int(accepted(a, new_point))
        cell[2] += int(accepted(b, old_point))
    if not groups:
        return (math.nan, math.nan)
    table = np.array(list(groups.values()), dtype=float)
    size = len(table)
    weights = np.random.default_rng(SEED).multinomial(size, np.full(size, 1 / size), size=DRAWS)
    totals = weights @ table
    with np.errstate(invalid="ignore", divide="ignore"):
        diff = (totals[:, 1] - totals[:, 2]) / totals[:, 0]
    low, high = np.nanpercentile(diff, [2.5, 97.5])
    return (float(low), float(high))


def mcnemar_one_sided(better: int, worse: int) -> float:
    """McNemar exacto de una cola: P(X >= better) con X ~ Bin(better + worse, 1/2).

    `better` son los pares discordantes a favor del candidato.
    """
    total = better + worse
    if total == 0:
        return 1.0
    tail = sum(math.comb(total, k) for k in range(better, total + 1))
    return tail / (1 << total)


def intraclass(values: Sequence[float], groups: Sequence[str]) -> float:
    """Correlación intraclase ICC(1) por ANOVA, recortada a [0, 1]."""
    by: dict[str, list[float]] = {}
    for value, group in zip(values, groups, strict=True):
        by.setdefault(group, []).append(value)
    k, n = len(by), len(values)
    if k < 2 or n <= k:
        return 0.0
    mean = sum(values) / n
    msb = sum(len(v) * (sum(v) / len(v) - mean) ** 2 for v in by.values()) / (k - 1)
    msw = sum(sum((x - sum(v) / len(v)) ** 2 for x in v) for v in by.values()) / (n - k)
    n0 = (n - sum(len(v) ** 2 for v in by.values()) / n) / (k - 1)
    denominator = msb + (n0 - 1) * msw
    if denominator <= 0:
        return 0.0
    return min(1.0, max(0.0, (msb - msw) / denominator))


def half_width(d: float, n: int, m: int, rho: float) -> float:
    """Semianchura esperada de una diferencia emparejada con efecto de grupo."""
    return Z * math.sqrt(d / n) * math.sqrt(1 + (m - 1) * rho)


# --- Decisiones ---------------------------------------------------------------------------


def _same_rows(new: Sequence[Row], old: Sequence[Row]) -> None:
    if [r["id"] for r in new] != [r["id"] for r in old]:
        raise ValueError("los dos modelos deben puntuar las mismas filas, en el mismo orden")


def _with(rows: Sequence[Row], **fields: str) -> list[Row]:
    """Filas cuyos metadatos coinciden con todos los campos dados."""
    return [r for r in rows if all(r.get(k) == v for k, v in fields.items())]


def _p99_delta(new: Sequence[Row], old: Sequence[Row]) -> float:
    deltas = [abs(a["entailment"] - b["entailment"]) for a, b in zip(new, old, strict=True)]
    return float(np.percentile(deltas, 99)) if deltas else 0.0


def fp16_set(
    fp16: Sequence[Row], fp32: Sequence[Row], p95_fp16: float, p95_fp32: float
) -> dict[str, Any]:
    """La regla de `float16` en un conjunto, con los umbrales desplegados."""
    _same_rows(fp16, fp32)
    point = (B1_SUPPORTED, B1_WEAK)
    agree = sum(verdict(a, point) == verdict(b, point) for a, b in zip(fp16, fp32, strict=True))
    agreement = agree / len(fp32) if fp32 else 1.0
    fs_new = sum(accepted(r, point) for r in negatives(fp16))
    fs_old = sum(accepted(r, point) for r in negatives(fp32))
    p99 = _p99_delta(fp16, fp32)
    gain = 1 - p95_fp16 / p95_fp32 if p95_fp32 > 0 else 0.0
    checks = {
        "agreement": agreement >= FP16_MIN_AGREEMENT,
        "false_support_not_higher": fs_new <= fs_old,
        "p99_delta": p99 <= FP16_MAX_P99_DELTA,
        "latency_gain": gain >= FP16_MIN_LATENCY_GAIN,
    }
    return {
        "agreement": agreement,
        "false_support_count": {"float16": fs_new, "float32": fs_old},
        "p99_delta": p99,
        "latency_gain": gain,
        "checks": checks,
        "pass": all(checks.values()),
    }


def practice_views(sets: Mapping[str, Sequence[Row]]) -> dict[str, list[Row]]:
    """Conjuntos de práctica, con los construidos partidos por tipo."""
    views = {n: list(sets[n]) for n in (*TARGETS, MEMERAG)}
    for kind in FUTILITY_MIN_FS:
        views[f"{PRACTICE_BUILT}:{kind}"] = _with(sets[PRACTICE_BUILT], type=kind)
    return views


def fp16_decision(
    fp16: Mapping[str, Sequence[Row]],
    fp32: Mapping[str, Sequence[Row]],
    latency: Mapping[str, Mapping[str, float]],
) -> dict[str, Any]:
    """`float16` se adopta solo si pasa la regla en cada conjunto de práctica."""
    per_set: dict[str, Any] = {}
    new_views, old_views = practice_views(fp16), practice_views(fp32)
    for name, rows in old_views.items():
        timing = latency[name.split(":")[0]]
        per_set[name] = fp16_set(new_views[name], rows, timing["float16"], timing["float32"])
    return {"sets": per_set, "adopt": all(s["pass"] for s in per_set.values())}


def futility(built: Sequence[Row]) -> dict[str, Any]:
    """Q1 solo se entrena si el FS de B1 llega al mínimo en fechas y en cantidades."""
    point = (B1_SUPPORTED, B1_WEAK)
    out: dict[str, Any] = {}
    for kind, floor in FUTILITY_MIN_FS.items():
        fs = rate(negatives(_with(built, type=kind)), point)
        out[kind] = {"false_support": fs, "minimum": floor, "fails": fs >= floor}
    out["train_q1"] = all(v["fails"] for v in out.values())
    return out


def gate(
    candidate: Mapping[str, Sequence[Row]], current: Mapping[str, Sequence[Row]], point: Point
) -> dict[str, Any]:
    """La puerta de Q1 contra B1 desplegado, en la práctica."""
    old_point = (B1_SUPPORTED, B1_WEAK)
    checks: dict[str, bool] = {}
    detail: dict[str, Any] = {}
    recall_sets = {
        **{n: (candidate[n], current[n]) for n in (*TARGETS, MEMERAG)},
        "hard_positive": (
            _with(candidate[PRACTICE_BUILT], **{"class": "hard-positive"}),
            _with(current[PRACTICE_BUILT], **{"class": "hard-positive"}),
        ),
    }
    for name, (new, old) in recall_sets.items():
        drop = rate(positives(old), old_point) - rate(positives(new), point)
        detail[f"recall_drop:{name}"] = drop
        checks[f"recall:{name}"] = drop <= GATE_MAX_RECALL_DROP + 1e-12
    rise = rate(negatives(candidate[MEMERAG]), point) - rate(negatives(current[MEMERAG]), old_point)
    detail["memerag_fs_rise"] = rise
    checks["memerag_fs"] = rise <= GATE_MAX_MEMERAG_FS_RISE + 1e-12
    for name, fields in (
        ("dates", {"type": "date"}),
        ("dates_swapped", {"type": "date", "class": "negative-swapped"}),
    ):
        old_fs = rate(negatives(_with(current[PRACTICE_BUILT], **fields)), old_point)
        new_fs = rate(negatives(_with(candidate[PRACTICE_BUILT], **fields)), point)
        detail[f"fs_drop:{name}"] = old_fs - new_fs
    # Fechas: baja de al menos 5 puntos. Fechas con valor intercambiado: baja estricta.
    checks["fs_drop:dates"] = detail["fs_drop:dates"] >= GATE_MIN_DATE_FS_DROP - 1e-12
    checks["fs_drop:dates_swapped"] = detail["fs_drop:dates_swapped"] > 0
    return {"detail": detail, "checks": checks, "pass": all(checks.values())}


def mean_balanced_accuracy(sets: Mapping[str, Sequence[Row]], point: Point) -> float:
    """La nota de M: PE media en SEAHORSE `validation` e InferES `confirmation`."""
    return float(np.mean([figures(sets[n], point)["balanced_accuracy"] for n in TARGETS]))


def choose_epoch(results: Mapping[str, Mapping[str, Any]]) -> str | None:
    """Entre las épocas que pasan la puerta, la de mayor PE media; en empate, la primera."""
    passing = [name for name, r in results.items() if r["gate"]["pass"]]
    if not passing:
        return None
    return max(
        passing, key=lambda name: (results[name]["mean_balanced_accuracy"], -passing.index(name))
    )


def discordance(new: Sequence[Row], old: Sequence[Row], new_point: Point) -> list[float]:
    """1 si Q1 y B1 desplegado difieren en «apoyada», 0 si no."""
    _same_rows(new, old)
    old_point = (B1_SUPPORTED, B1_WEAK)
    return [
        float(accepted(a, new_point) != accepted(b, old_point))
        for a, b in zip(new, old, strict=True)
    ]


def feasibility(
    candidate: Mapping[str, Sequence[Row]], current: Mapping[str, Sequence[Row]], point: Point
) -> dict[str, Any]:
    """Semianchura esperada en cada examen humano, para FS y recall."""
    out: dict[str, Any] = {}
    for exam_name, spec in FEASIBILITY.items():
        new, old = candidate[spec["source"]], current[spec["source"]]
        flags = discordance(new, old, point)
        rho = intraclass(flags, [str(r["group"]) for r in new])
        cell: dict[str, Any] = {"rho": rho}
        for kind, wanted, n in (("fs", False, spec["neg"]), ("recall", True, spec["pos"])):
            chosen = [
                f for f, r in zip(flags, new, strict=True) if (r["label"] == "supported") == wanted
            ]
            d = sum(chosen) / len(chosen) if chosen else 1.0
            width = half_width(d, n, spec["m"], rho)
            cell[kind] = {"d": d, "half_width": width, "pass": width <= spec["limit"] + 1e-12}
        cell["pass"] = cell["fs"]["pass"] and cell["recall"]["pass"]
        out[exam_name] = cell
    out["pass"] = all(v["pass"] for k, v in out.items() if k != "pass")
    return out


def adoption(
    candidate: Mapping[str, Sequence[Row]], current: Mapping[str, Sequence[Row]], point: Point
) -> dict[str, Any]:
    """Condiciones (a)-(d) de Q1 contra B1 desplegado, en el examen."""
    old_point = (B1_SUPPORTED, B1_WEAK)
    for name in (*EXAM_HUMAN, EXAM_BUILT):
        _same_rows(candidate[name], current[name])
    out: dict[str, Any] = {}

    dates_new = negatives(_with(candidate[EXAM_BUILT], type="date"))
    dates_old = negatives(_with(current[EXAM_BUILT], type="date"))
    groups = [r["group"] for r in dates_new]
    if len(set(groups)) != len(groups):
        raise ValueError("los construidos de examen deben tener un caso por artículo")
    better = sum(
        accepted(o, old_point) and not accepted(n, point)
        for n, o in zip(dates_new, dates_old, strict=True)
    )
    worse = sum(
        accepted(n, point) and not accepted(o, old_point)
        for n, o in zip(dates_new, dates_old, strict=True)
    )
    p_value = mcnemar_one_sided(better, worse)
    swapped_new = rate(_with(dates_new, **{"class": "negative-swapped"}), point)
    swapped_old = rate(_with(dates_old, **{"class": "negative-swapped"}), old_point)
    out["a"] = {
        "discordant_better": better,
        "discordant_worse": worse,
        "p_value": p_value,
        "swapped_fs": {"candidate": swapped_new, "current": swapped_old},
        "pass": bool(p_value < MCNEMAR_ALPHA and swapped_new < swapped_old),
    }

    out["b"] = {}
    for name, limit in MAX_FS_RISE.items():
        low, high = paired_bootstrap(candidate[name], current[name], point, old_point, "fs")
        out["b"][name] = {"fs_diff_95": [low, high], "limit": limit, "pass": high <= limit + 1e-12}
    out["b"]["pass"] = all(v["pass"] for v in out["b"].values())

    out["c"] = {}
    recall_sets = {
        **{n: (candidate[n], current[n]) for n in EXAM_HUMAN},
        "hard_positive": (
            _with(candidate[EXAM_BUILT], **{"class": "hard-positive"}),
            _with(current[EXAM_BUILT], **{"class": "hard-positive"}),
        ),
    }
    for name, (new, old) in recall_sets.items():
        low, high = paired_bootstrap(new, old, point, old_point, "recall")
        out["c"][name] = {"recall_diff_95": [low, high], "pass": low >= -MAX_RECALL_DROP - 1e-12}
    out["c"]["pass"] = all(v["pass"] for v in out["c"].values())

    pooled_new = [r for n in EXAM_HUMAN for r in negatives(candidate[n])]
    pooled_old = [r for n in EXAM_HUMAN for r in negatives(current[n])]
    fs_new, fs_old = rate(pooled_new, point), rate(pooled_old, old_point)
    out["d"] = {"pooled_fs": {"candidate": fs_new, "current": fs_old}, "pass": fs_new <= fs_old}

    out["adopt"] = all(out[k]["pass"] for k in "abcd")
    return out


def breakdown(rows: Sequence[Row], key: str, point: Point) -> dict[str, Any]:
    """Cifras por valor de un campo de metadatos. Una lista cuenta en cada valor."""
    by: dict[str, list[Row]] = {}
    for row in rows:
        values: list[list[str]] = []
        for part in key.split("+"):
            value = row.get(part)
            values.append([str(v) for v in value] if isinstance(value, list) else [str(value)])
        combos = [""]
        for options in values:
            combos = [f"{c}+{o}" if c else o for c in combos for o in options]
        for combo in combos:
            by.setdefault(combo, []).append(row)
    return {value: figures(part, point) for value, part in sorted(by.items())}


# --- Ficheros -----------------------------------------------------------------------------


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def load_set(folder: Path, name: str, meta: Path | None = None) -> tuple[list[Row], dict[str, Any]]:
    """Filas puntuadas con sus metadatos unidos por `id`, y la cabecera sin filas."""
    data = json.loads((folder / f"{name}.scores.json").read_text(encoding="utf-8"))
    rows: list[Row] = data.pop("rows")
    meta_path = (meta or META) / f"{name}.meta.json"
    ids = [r["id"] for r in rows]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{name}: ids repetidos en las puntuaciones")
    if meta_path.exists():
        fields = json.loads(meta_path.read_text(encoding="utf-8"))
        if set(fields) != set(ids):
            raise ValueError(f"{name}: los metadatos no cubren las mismas filas")
        rows = [fields[r["id"]] | r for r in rows]
    return rows, data


def load_model(name: str, sets: Sequence[str], root: Path = SCORES) -> dict[str, list[Row]]:
    return {s: load_set(root / name, s)[0] for s in sets}


def check_exam_lock(lock_path: Path = EXAM_LOCK) -> dict[str, Any]:
    """Guarda de una lectura: el examen se puntuó una sola vez y nada se reescribió.

    El runner de Q06 crea `lock.json` antes de puntuar, con `runs` y el SHA-256 de cada
    fichero de puntuación que escribe. Sin candado, con más de una ejecución o con un
    fichero cambiado, `exam` se niega.
    """
    if not lock_path.exists():
        raise RuntimeError(f"falta el candado del examen: {lock_path}")
    lock: dict[str, Any] = json.loads(lock_path.read_text(encoding="utf-8"))
    if lock.get("runs") != 1:
        raise RuntimeError(f"el examen se ejecutó {lock.get('runs')} veces; solo vale una")
    for relative, expected in lock.get("scores", {}).items():
        if sha256(lock_path.parent / relative) != expected:
            raise RuntimeError(f"{relative} cambió después de puntuar")
    return lock


# --- Pasos ------------------------------------------------------------------------------


def step_practice() -> dict[str, Any]:
    fp32 = load_model(B1, PRACTICE_SETS)
    report: dict[str, Any] = {
        "b1_thresholds_from_practice": thresholds(fp32),
        "b1_deployed": (B1_SUPPORTED, B1_WEAK),
        "b1_figures": {
            n: figures(rows, (B1_SUPPORTED, B1_WEAK)) for n, rows in practice_views(fp32).items()
        },
        "futility": futility(fp32[PRACTICE_BUILT]),
    }
    if (SCORES / B1_FP16).exists():
        fp16 = load_model(B1_FP16, PRACTICE_SETS)
        latency = json.loads(LATENCY_FILE.read_text(encoding="utf-8"))
        report["float16"] = fp16_decision(fp16, fp32, latency)
    return report


def step_gate() -> dict[str, Any]:
    current = load_model(B1, PRACTICE_SETS)
    epochs: dict[str, Any] = {}
    for name in Q1_EPOCHS:
        if not (SCORES / name).exists():
            continue
        rows = load_model(name, PRACTICE_SETS)
        point = thresholds(rows)
        epochs[name] = {
            "point": point,
            "mean_balanced_accuracy": mean_balanced_accuracy(rows, point),
            "gate": gate(rows, current, point),
        }
    chosen = choose_epoch(epochs)
    report: dict[str, Any] = {"epochs": epochs, "chosen": chosen}
    if chosen is not None:
        rows = load_model(chosen, PRACTICE_SETS)
        report["feasibility"] = feasibility(rows, current, tuple(epochs[chosen]["point"]))
        report["examine_q1"] = report["feasibility"]["pass"]
    else:
        report["examine_q1"] = False
    return report


EXAM_HEADERS: Final[dict[str, tuple[str, int | None]]] = {
    # modelo: (precisión, ventana) que debe declarar cada fichero de puntuación
    B1: ("float32", 512),
    B1_FP16: ("float16", 512),
}


def locked(lock: Mapping[str, Any], model: str) -> bool:
    """El modelo tiene en el candado los cuatro ficheros del examen."""
    return all(f"{model}/{s}.scores.json" in lock["scores"] for s in EXAM_SETS)


def load_exam_model(model: str, root: Path) -> dict[str, list[Row]]:
    """Puntuaciones de examen de un modelo, comprobando la cabecera de cada fichero."""
    out: dict[str, list[Row]] = {}
    for name in EXAM_SETS:
        rows, header = load_set(root / model, name)
        if (
            model in EXAM_HEADERS
            and (
                header.get("dtype"),
                header.get("max_length"),
            )
            != EXAM_HEADERS[model]
        ):
            raise ValueError(f"{model}/{name}: cabecera inesperada {header.get('dtype')}")
        out[name] = rows
    return out


def step_exam() -> dict[str, Any]:
    lock = check_exam_lock(EXAM_LOCK)
    exam_root = EXAM_LOCK.parent
    if not locked(lock, B1):
        raise RuntimeError("faltan en el candado las puntuaciones de B1")
    current = load_exam_model(B1, exam_root)
    b1_point = (B1_SUPPORTED, B1_WEAK)
    report: dict[str, Any] = {"lock": {"runs": lock["runs"]}, "b1": {}}
    for name, rows in current.items():
        report["b1"][name] = {
            "all": figures(rows, b1_point),
            "by": {key: breakdown(rows, key, b1_point) for key in BREAKDOWNS[name]},
        }
    unanimous = [r for r in current["exam_mface"] if r.get("unanimous") is True]
    report["b1"]["exam_mface"]["unanimous_only"] = {
        "all": figures(unanimous, b1_point),
        "by": {"system_group": breakdown(unanimous, "system_group", b1_point)},
    }
    context = {B1_FP16: b1_point, MDEBERTA[0]: (MDEBERTA[1], min(0.5, MDEBERTA[1]))}
    report["context"] = {
        model: {n: figures(r, point) for n, r in load_exam_model(model, exam_root).items()}
        for model, point in context.items()
        if locked(lock, model)
    }
    gate_file = RESULTS / "q05-puerta.json"
    if gate_file.exists():
        decided = json.loads(gate_file.read_text(encoding="utf-8"))
        if decided.get("examine_q1"):
            chosen = decided["chosen"]
            point = tuple(decided["epochs"][chosen]["point"])
            if not locked(lock, chosen):
                raise RuntimeError(f"faltan en el candado las puntuaciones de {chosen}")
            candidate = load_exam_model(chosen, exam_root)
            report["q1"] = {
                "epoch": chosen,
                "point": point,
                "figures": {n: figures(r, point) for n, r in candidate.items()},
                "adoption": adoption(candidate, current, point),
            }
    return report


def _percent(value: float) -> str:
    return "n/a" if not math.isfinite(value) else f"{value * 100:.1f} %".replace(".", ",")


def _interval(bounds: Sequence[float]) -> str:
    return f"[{_percent(bounds[0])}; {_percent(bounds[1])}]"


def summary(step: str, report: Mapping[str, Any]) -> str:
    """Resumen corto en español para el informe."""
    lines = [f"# Ciclo Q, paso `{step}` (calculado por `training/select_q.py`)", ""]
    if step == "practice":
        f = report["futility"]
        lines += [
            f"- Inutilidad: FS de B1 en fechas {_percent(f['date']['false_support'])}"
            f" (mínimo 15 %), en cantidades {_percent(f['quantity']['false_support'])}"
            f" (mínimo 10 %). Entrenar Q1: {'sí' if f['train_q1'] else 'no'}.",
        ]
        if "float16" in report:
            lines.append(f"- `float16` se adopta: {'sí' if report['float16']['adopt'] else 'no'}.")
        for name, fig in report["b1_figures"].items():
            lines.append(
                f"- {name}: recall {_percent(fig['recall'])}, FS {_percent(fig['false_support'])}"
            )
    elif step == "gate":
        lines.append(f"- Época elegida: {report['chosen'] or 'ninguna pasa la puerta'}.")
        lines.append(f"- Q1 va al examen: {'sí' if report['examine_q1'] else 'no'}.")
    else:
        lines += [
            "B1 desplegado (0,80116 y `weak` 0,52055). Intervalos de Wilson al 95 %.",
            "",
            "| Conjunto | Recall | FS | Apoyadas / no apoyadas |",
            "|---|---|---|---|",
        ]
        for name, part in report["b1"].items():
            fig = part["all"]
            mark = " (sintético)" if name in (EXAM_BUILT, EXAM_RAGQUAS) else ""
            lines.append(
                f"| {name}{mark} | {_percent(fig['recall'])} {_interval(fig['recall_95'])}"
                f" | {_percent(fig['false_support'])} {_interval(fig['false_support_95'])}"
                f" | {fig['supported']} / {fig['not_supported']} |"
            )
        lines.append("")
        for model, sets in report["context"].items():
            text = ", ".join(
                f"{n}: recall {_percent(f['recall'])}, FS {_percent(f['false_support'])}"
                for n, f in sets.items()
            )
            lines.append(f"- Contexto, {model}: {text}.")
        lines.append("- Límite: los rellenos de mFACE son de BBC Mundo y pueden apoyar por azar.")
        if "q1" in report:
            lines.append(f"- Q1 se adopta: {'sí' if report['q1']['adoption']['adopt'] else 'no'}.")
    return "\n".join(lines) + "\n"


OUTPUTS: Final[dict[str, str]] = {
    "practice": "q04-practica",
    "gate": "q05-puerta",
    "exam": "q06-examen",
}


def main(argv: list[str] | None = None) -> None:
    """Calcula un paso y escribe su JSON y su resumen en `eval/results/q-2026-12-12/`."""
    parser = argparse.ArgumentParser(description="Decisiones del ciclo Q")
    parser.add_argument("step", choices=tuple(OUTPUTS))
    args = parser.parse_args(argv)
    steps = {"practice": step_practice, "gate": step_gate, "exam": step_exam}
    report = steps[args.step]()
    RESULTS.mkdir(parents=True, exist_ok=True)
    stem = RESULTS / OUTPUTS[args.step]
    stem.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    text = summary(args.step, report)
    stem.with_suffix(".md").write_text(text, encoding="utf-8")
    sys.stdout.write(text)


if __name__ == "__main__":
    main()
