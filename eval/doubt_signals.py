"""Compara formas de avisar de duda con las respuestas guardadas de un examen vivo (I05).

Un aviso sirve si salta en los fallos y calla en los aciertos. Aquí:

- **Acierto:** pregunta con respuesta que el programa da por correcta.
- **Fallo:** pregunta con respuesta que el programa da por mala y el juez no da por buena,
  o pregunta sin respuesta que Ragmur contesta igual (un invento).

Las señales salen de lo que `/v1/answer` ya devuelve, más la mejor nota del reordenador
de la búsqueda del examen (la misma búsqueda que hace `answer`). Cambiar el corte de nota
equivale a cambiar `ANSWER_WEAK_EVIDENCE_SCORE` en el despliegue.

Puerta fijada antes de medir, en `tune`: avisar en más fallos que el aviso actual de la
pantalla (`weak_evidence` o `doubtful`) sin avisar en más del 15 % de los aciertos. El
ganador se confirma una vez en `check` con la misma puerta.

Los cortes de nota que se prueban son los deciles de `tune`: la nota es la salida cruda del
reordenador, no una probabilidad.

Uso:
    uv run python -m eval.doubt_signals eval/results/live/<fecha>
    uv run python -m eval.doubt_signals eval/results/own/<fecha> \\
        --rows ~/.local/share/ragmur/own-exam/runs/<fecha>/cases.jsonl
"""

from __future__ import annotations

import argparse
import json
import logging
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Final

from eval.reader.scoring import proportion

logger = logging.getLogger(__name__)

MAX_WARNED_WHEN_RIGHT: Final[float] = 0.15
BASELINE: Final[str] = "page"
DECILES: Final[int] = 10

Row = dict[str, Any]
Signal = Callable[[Row], bool]


def _bad_claim(row: Row) -> bool:
    verdicts = row.get("verdicts") or {}
    return any(verdicts.get(name, 0) for name in ("unsupported", "contradicted"))


def _below(cut: float) -> Signal:
    def signal(row: Row) -> bool:
        score = row.get("top_score")
        return score is not None and score < cut

    return signal


def _below_or_doubtful(cut: float) -> Signal:
    below = _below(cut)

    def signal(row: Row) -> bool:
        return below(row) or row.get("doubtful") is True

    return signal


def cuts_from(rows: Sequence[Row]) -> list[float]:
    """Cortes de nota a probar: los deciles de la mejor nota del reordenador en `tune`.

    La nota es la salida cruda del reordenador (puede ir de -5 a 7), así que una rejilla
    fija entre 0 y 1 solo miraría una franja estrecha.
    """
    scores = sorted(
        float(row["top_score"])
        for row in rows
        if row["half"] == "tune" and row.get("answered") and row.get("top_score") is not None
    )
    if not scores:
        return []
    picks = {scores[len(scores) * step // DECILES] for step in range(1, DECILES)}
    return sorted(round(value, 3) for value in picks)


def signals(cuts: Sequence[float] = ()) -> dict[str, Signal]:
    """Las señales candidatas, con nombre. `page` es lo que la pantalla muestra hoy."""
    found: dict[str, Signal] = {
        BASELINE: lambda row: row.get("weak_evidence") is True or row.get("doubtful") is True,
        "exam_warned": lambda row: bool(row.get("warned")),
        "doubtful": lambda row: row.get("doubtful") is True,
        "bad_claim": _bad_claim,
        "page_or_bad_claim": lambda row: found[BASELINE](row) or _bad_claim(row),
    }
    for cut in cuts:
        found[f"score<{cut}"] = _below(cut)
        found[f"score<{cut}_or_doubtful"] = _below_or_doubtful(cut)
    return found


def split(rows: Sequence[Row], half: str) -> tuple[list[Row], list[Row]]:
    """Aciertos y fallos de una mitad, según la definición del módulo."""
    mine = [row for row in rows if row["half"] == half and row["outcome"] != "error"]
    right = [
        row
        for row in mine
        if row["kind"] == "answerable" and row["outcome"] in ("right", "right_uncited")
    ]
    wrong = [
        row
        for row in mine
        if (
            row["kind"] == "answerable"
            and row["outcome"] == "wrong"
            and row.get("judge") != "correct"
        )
        or (row["kind"] == "absent" and row["outcome"] == "answered")
    ]
    return right, wrong


def measure(rows: Sequence[Row], half: str, signal: Signal) -> dict[str, Any]:
    right, wrong = split(rows, half)
    return {
        "warned_when_right": proportion(sum(1 for row in right if signal(row)), len(right)),
        "warned_when_wrong": proportion(sum(1 for row in wrong if signal(row)), len(wrong)),
    }


def passes(result: dict[str, Any], baseline: dict[str, Any]) -> bool:
    """La puerta: más fallos avisados que el aviso actual y pocos aciertos avisados."""
    return bool(
        result["warned_when_right"]["rate"] <= MAX_WARNED_WHEN_RIGHT
        and result["warned_when_wrong"]["successes"] > baseline["warned_when_wrong"]["successes"]
    )


def choose(rows: Sequence[Row]) -> dict[str, Any]:
    """Mide todas las señales en `tune`, elige la mejor que pasa y la confirma en `check`."""
    candidates = signals(cuts_from(rows))
    table = {name: measure(rows, "tune", signal) for name, signal in candidates.items()}
    baseline = table[BASELINE]
    passing = [name for name, result in table.items() if passes(result, baseline)]
    passing.sort(
        key=lambda name: (
            -table[name]["warned_when_wrong"]["successes"],
            table[name]["warned_when_right"]["successes"],
        )
    )
    winner = passing[0] if passing else None
    report: dict[str, Any] = {"tune": table, "passing_in_tune": passing, "winner": winner}
    if winner is not None:
        check = measure(rows, "check", candidates[winner])
        check_baseline = measure(rows, "check", candidates[BASELINE])
        report["check"] = {winner: check, BASELINE: check_baseline}
        report["confirmed"] = passes(check, check_baseline)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run", type=Path, help="folder of a live exam run")
    parser.add_argument(
        "--rows", type=Path, help="rows file, if not in the run folder (own exam: private dir)"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    rows_path = args.rows or args.run / "per_query" / "cases.jsonl"
    rows = [json.loads(line) for line in rows_path.read_text(encoding="utf-8").splitlines()]
    report = choose(rows)
    for name, result in report["tune"].items():
        right, wrong = result["warned_when_right"], result["warned_when_wrong"]
        logger.info(
            "%-24s right %3d/%-3d wrong %3d/%-3d",
            name,
            right["successes"],
            right["total"],
            wrong["successes"],
            wrong["total"],
        )
    logger.info(
        "winner in tune: %s, confirmed in check: %s", report["winner"], report.get("confirmed")
    )
    out = args.run / "doubt-signals.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    logger.info("Summary: %s", out)


if __name__ == "__main__":
    main()
