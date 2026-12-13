"""Decisiones del ciclo L (doble llave contra las frases neutrales), preinscritas en L02.

Regla que se mide: una frase es «apoyada» si B1 `float16` la apoya con los umbrales
desplegados **y** la probabilidad de implicación de mDeBERTa `float16` llega a `v`
(máximo entre fragmentos, como da `score_m`). `v` sale de `GRID`; sin veto, la regla es B1.

Pasos:

- `practice` (L03): elige `v` con los conjuntos de práctica o declara inutilidad.
- `exam` (L04): una lectura de esXNLI B, con candado, y las condiciones de adopción.

Toda la lógica está aquí y se fija con commit antes de mirar las puntuaciones de L01.
Ningún paso imprime texto de examen: solo recuentos y cifras.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from training import select_q

Row = dict[str, Any]

# --- Entradas ---------------------------------------------------------------------------

POINT: Final[select_q.Point] = (select_q.B1_SUPPORTED, select_q.B1_WEAK)
B1_PRACTICE: Final[Path] = Path("training/.out/q/b1-fp16")
B1_READ: Final[Path] = Path("training/.out/q/exam/b1-fp16")
MDEBERTA: Final[Path] = Path("training/.out/l/mdeberta-fp16")
META: Final[Path] = Path("training/.data/l")
RESULTS: Final[Path] = Path("eval/results/l-2026-12-13")
EXAM_LOCK: Final[Path] = Path("training/.out/l/exam/lock.json")
EXAM_SET: Final[str] = "exam_esxnli_b"
EXAM_MODELS: Final[tuple[str, ...]] = ("b1-fp16", "mdeberta-fp16")

# Práctica de Q04 (B1 en `B1_PRACTICE`) y exámenes ya leídos en Q06, que ahora son práctica
# (B1 en `B1_READ`). MEMERAG solo informa: con una llave más, su FS no puede subir.
Q04_SETS: Final[tuple[str, ...]] = ("dev_seahorse", "dev_inferes", "practice_constructed")
Q06_SETS: Final[tuple[str, ...]] = ("exam_esxnli_a", "exam_mface", "exam_constructed")
INFORMATIVE: Final[tuple[str, ...]] = ("exam_memerag_es",)
GUARDS: Final[tuple[str, ...]] = (*Q04_SETS, *Q06_SETS)
TARGET: Final[str] = "exam_esxnli_a"  # FS de las frases neutrales

# --- Reglas preinscritas ----------------------------------------------------------------

GRID: Final[tuple[float, ...]] = (0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.5)
MAX_RECALL_LOSS: Final[float] = 0.03  # por conjunto de guarda, frente a B1 solo
MIN_PRACTICE_DROP: Final[float] = 0.03  # inutilidad: bajada mínima del FS neutral en práctica
EXAM_MIN_NEUTRAL_DROP: Final[float] = 0.02
EXAM_MAX_RECALL_LOSS: Final[float] = 0.03
MCNEMAR_ALPHA: Final[float] = 0.05


# --- Veredictos -------------------------------------------------------------------------


def accepted(b1: Row, mdeberta: Row | None, veto: float | None) -> bool:
    """«Apoyada» con la doble llave. Sin veto (`None`), es B1 solo."""
    if not select_q.accepted(b1, POINT):
        return False
    if veto is None:
        return True
    if mdeberta is None:
        raise ValueError("falta la fila de mDeBERTa")
    return float(mdeberta["entailment"]) >= veto


def join(b1: Sequence[Row], mdeberta: Sequence[Row]) -> list[tuple[Row, Row]]:
    """Empareja por `id`; falla si los dos modelos no puntuaron las mismas filas."""
    by_id = {str(r["id"]): r for r in mdeberta}
    if len(by_id) != len(mdeberta) or set(by_id) != {str(r["id"]) for r in b1}:
        raise ValueError("B1 y mDeBERTa no puntuaron las mismas filas")
    pairs = []
    for row in b1:
        other = by_id[str(row["id"])]
        if other["label"] != row["label"]:
            raise ValueError(f"etiqueta distinta en {row['id']}")
        pairs.append((row, other))
    return pairs


def neutral(pairs: Sequence[tuple[Row, Row]]) -> list[tuple[Row, Row]]:
    return [p for p in pairs if p[0].get("gold") == "neutral"]


def _rate(pairs: Sequence[tuple[Row, Row]], veto: float | None) -> float:
    if not pairs:
        return float("nan")
    return sum(accepted(b, m, veto) for b, m in pairs) / len(pairs)


def positives(pairs: Sequence[tuple[Row, Row]]) -> list[tuple[Row, Row]]:
    return [p for p in pairs if p[0]["label"] == "supported"]


def negatives(pairs: Sequence[tuple[Row, Row]]) -> list[tuple[Row, Row]]:
    return [p for p in pairs if p[0]["label"] != "supported"]


def figures(pairs: Sequence[tuple[Row, Row]], veto: float | None) -> dict[str, Any]:
    """Recall, FS global y FS de neutrales (si hay clase original), con Wilson."""
    pos, neg, neu = positives(pairs), negatives(pairs), neutral(pairs)
    tp = sum(accepted(b, m, veto) for b, m in pos)
    fp = sum(accepted(b, m, veto) for b, m in neg)
    fn = sum(accepted(b, m, veto) for b, m in neu)
    out: dict[str, Any] = {
        "recall": tp / len(pos) if pos else float("nan"),
        "recall_95": select_q.wilson(tp, len(pos)),
        "false_support": fp / len(neg) if neg else float("nan"),
        "false_support_95": select_q.wilson(fp, len(neg)),
        "supported": len(pos),
        "not_supported": len(neg),
    }
    if neu:
        out |= {
            "neutral_false_support": fn / len(neu),
            "neutral_false_support_95": select_q.wilson(fn, len(neu)),
            "neutral": len(neu),
        }
    return out


# --- Práctica (L03) ---------------------------------------------------------------------


def choose(sets: Mapping[str, Sequence[tuple[Row, Row]]]) -> dict[str, Any]:
    """Elige `v`: entre los que no bajan el recall más de `MAX_RECALL_LOSS` en ninguna
    guarda, el de menor FS neutral en `TARGET`; a igualdad, el menor `v`.
    Inutilidad si esa bajada no llega a `MIN_PRACTICE_DROP` o si ningún `v` cumple.
    """
    base_recall = {name: _rate(positives(sets[name]), None) for name in GUARDS}
    base_target = _rate(neutral(sets[TARGET]), None)
    grid: list[dict[str, Any]] = []
    for veto in GRID:
        loss = {name: base_recall[name] - _rate(positives(sets[name]), veto) for name in GUARDS}
        grid.append(
            {
                "veto": veto,
                "recall_loss": loss,
                "feasible": all(value <= MAX_RECALL_LOSS for value in loss.values()),
                "target_neutral_fs": _rate(neutral(sets[TARGET]), veto),
            }
        )
    feasible = [g for g in grid if g["feasible"]]
    best = min(feasible, key=lambda g: (g["target_neutral_fs"], g["veto"])) if feasible else None
    drop = base_target - best["target_neutral_fs"] if best else 0.0
    return {
        "base_recall": base_recall,
        "base_target_neutral_fs": base_target,
        "grid": grid,
        "veto": best["veto"] if best else None,
        "target_drop": drop,
        "futile": best is None or drop < MIN_PRACTICE_DROP,
    }


def load_pairs(
    name: str, b1_folder: Path, md_folder: Path = MDEBERTA, meta: Path = META
) -> list[tuple[Row, Row]]:
    b1, _ = select_q.load_set(b1_folder, name, meta)
    md, _ = select_q.load_set(md_folder, name, meta)
    return join(b1, md)


def practice_sets() -> dict[str, list[tuple[Row, Row]]]:
    sets = {name: load_pairs(name, B1_PRACTICE) for name in (*Q04_SETS, *INFORMATIVE)}
    sets |= {name: load_pairs(name, B1_READ) for name in Q06_SETS}
    return sets


def step_practice() -> dict[str, Any]:
    sets = practice_sets()
    decision = choose(sets)
    veto = decision["veto"]
    decision["figures"] = {
        name: {"b1": figures(pairs, None), "double_key": figures(pairs, veto) if veto else None}
        for name, pairs in sets.items()
    }
    decision["inputs"] = {
        str(path): select_q.sha256(path) for path in sorted(MDEBERTA.glob("*.scores.json"))
    }
    return decision


# --- Examen (L04) -----------------------------------------------------------------------


def adoption(pairs: Sequence[tuple[Row, Row]], veto: float) -> dict[str, Any]:
    """Condiciones preinscritas en esXNLI B, contra B1 solo.

    (a) el FS neutral baja al menos `EXAM_MIN_NEUTRAL_DROP` y McNemar de una cola sobre
    las neutrales da p < `MCNEMAR_ALPHA`; (b) el recall baja como mucho
    `EXAM_MAX_RECALL_LOSS`. El FS global no puede subir con una llave más.
    """
    neu = neutral(pairs)
    rescued = sum(accepted(b, m, None) and not accepted(b, m, veto) for b, m in neu)
    drop = _rate(neu, None) - _rate(neu, veto)
    p_value = select_q.mcnemar_one_sided(rescued, 0)
    loss = _rate(positives(pairs), None) - _rate(positives(pairs), veto)
    a = drop >= EXAM_MIN_NEUTRAL_DROP and p_value < MCNEMAR_ALPHA
    b = loss <= EXAM_MAX_RECALL_LOSS
    return {
        "neutral_fs_drop": drop,
        "neutral_rows_vetoed": rescued,
        "mcnemar_p": p_value,
        "recall_loss": loss,
        "a_neutral": a,
        "b_recall": b,
        "adopt": a and b,
    }


def step_exam(practice_report: Path = RESULTS / "l03-practica.json") -> dict[str, Any]:
    decision = json.loads(practice_report.read_text(encoding="utf-8"))
    if decision["futile"] or decision["veto"] is None:
        raise RuntimeError("la práctica declaró inutilidad: el examen no se lee")
    lock = select_q.check_exam_lock(EXAM_LOCK)
    for model in EXAM_MODELS:
        if not any(key.startswith(f"{model}/") for key in lock.get("scores", {})):
            raise RuntimeError(f"{model} no está en el candado del examen")
    root = EXAM_LOCK.parent
    pairs = load_pairs(EXAM_SET, root / EXAM_MODELS[0], root / EXAM_MODELS[1])
    veto = float(decision["veto"])
    return {
        "veto": veto,
        "b1": figures(pairs, None),
        "double_key": figures(pairs, veto),
        "adoption": adoption(pairs, veto),
        "lock_runs": lock["runs"],
    }


# --- Resumen ----------------------------------------------------------------------------


def _pct(value: float) -> str:
    return f"{value * 100:.1f} %".replace(".", ",")


def summary(step: str, report: Mapping[str, Any]) -> str:
    lines = [f"# Ciclo L, paso `{step}` (calculado por `training/select_l.py`)", ""]
    if step == "practice":
        veto = report["veto"]
        lines += [
            f"- `v` elegido: {veto if veto is not None else 'ninguno'}; "
            f"FS neutral en {TARGET}: {_pct(report['base_target_neutral_fs'])} con B1, "
            f"baja {_pct(report['target_drop'])}.",
            f"- Inutilidad: {'sí, el examen no se lee' if report['futile'] else 'no'}.",
            "",
            "| Conjunto | Recall B1 / doble llave | FS B1 / doble llave |",
            "|---|---|---|",
        ]
        for name, fig in report["figures"].items():
            new = fig["double_key"] or fig["b1"]
            lines.append(
                f"| {name} | {_pct(fig['b1']['recall'])} / {_pct(new['recall'])} | "
                f"{_pct(fig['b1']['false_support'])} / {_pct(new['false_support'])} |"
            )
    else:
        a = report["adoption"]
        lines += [
            f"- `v` = {report['veto']}. FS neutral: {_pct(report['b1']['neutral_false_support'])} "
            f"con B1, {_pct(report['double_key']['neutral_false_support'])} con doble llave "
            f"(McNemar p = {a['mcnemar_p']:.2g}).",
            f"- Recall: {_pct(report['b1']['recall'])} con B1, "
            f"{_pct(report['double_key']['recall'])} con doble llave.",
            f"- FS global: {_pct(report['b1']['false_support'])} con B1, "
            f"{_pct(report['double_key']['false_support'])} con doble llave.",
            f"- Adopción: {'sí' if a['adopt'] else 'no'} "
            f"(a neutrales {a['a_neutral']}, b recall {a['b_recall']}).",
        ]
    return "\n".join(lines) + "\n"


OUTPUTS: Final[dict[str, str]] = {"practice": "l03-practica", "exam": "l04-examen"}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Decisiones del ciclo L")
    parser.add_argument("step", choices=tuple(OUTPUTS))
    args = parser.parse_args(argv)
    report = step_practice() if args.step == "practice" else step_exam()
    RESULTS.mkdir(parents=True, exist_ok=True)
    stem = RESULTS / OUTPUTS[args.step]
    stem.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    text = summary(args.step, report)
    stem.with_suffix(".md").write_text(text, encoding="utf-8")
    sys.stdout.write(text)


if __name__ == "__main__":
    main()
