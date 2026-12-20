"""Ciclo D, D6a: un lector entrenado con preguntas sin respuesta como aviso de trampas.

El lector (``deepset/xlm-roberta-large-squad2``) lee la pregunta con cada fragmento y
da dos notas: la de su mejor respuesta y la de «aquí no está». Su diferencia dice cuánto
contesta el fragmento. La nota del caso es la del fragmento que más contesta. Solo mide
en ``eval/``: no adopta nada. Plan fijado antes de medir en
``eval/results/d-2026-12-20/plan.md``.

Comandos, en este orden:

- ``prepare``: casos sin nota, para calcularlos con ``eval.phase1.reader_model`` (GPU).
- ``merge``: notas por fragmento a ``eval/.datasets/final/answerability/``.
- ``fit``: listón congelado en MLQA a la falsa alarma del corte de hoy.
- ``exam``: lectura única de NoMIRACL con las puertas de D1.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Final

from eval.phase1 import answerability, final, panel, writer_g
from eval.phase1.reader_model import MODEL, REVISION

logger = logging.getLogger(__name__)

DATA: Final = final.DATA / "answerability"
FIT: Final = (("es", "trap"), ("es", "sel"), ("en", "trap"), ("en", "sel"))
SETS: Final = (*FIT, *answerability.EXAM_SETS)


def cache_path(lang: str, which: str) -> Path:
    return DATA / f"{lang}.{which}.jsonl"


def prepare(out: Path) -> int:
    """Escribe los casos que cuentan y aún no tienen nota, para calcularlos fuera."""
    count = 0
    with out.open("w", encoding="utf-8") as handle:
        for lang, which in SETS:
            path = cache_path(lang, which)
            done = {row["id"] for row in final.read_jsonl(path)} if path.exists() else set()
            for case in panel.cases(lang, which):
                if case["id"] in done or answerability.label(case, lang) is None:
                    continue
                texts = [str(chunk["text"]) for chunk in case["chunks"]]
                line = {"set": f"{lang}:{which}", "id": case["id"], "question": case["question"]}
                handle.write(json.dumps({**line, "texts": texts}) + "\n")
                count += 1
    return count


def merge(computed: Path) -> int:
    """Pasa las notas calculadas fuera a la caché de cada conjunto."""
    DATA.mkdir(parents=True, exist_ok=True)
    count = 0
    for row in final.read_jsonl(computed):
        lang, which = panel.split_set(row["set"])
        with cache_path(lang, which).open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"id": row["id"], "scores": row["scores"]}) + "\n")
        count += 1
    return count


def rows(lang: str, which: str) -> dict[str, tuple[list[float], int]]:
    """Por caso: [mejor nota del reordenador, nota del lector] y si es trampa."""
    scores = {row["id"]: max(row["scores"]) for row in final.read_jsonl(cache_path(lang, which))}
    out: dict[str, tuple[list[float], int]] = {}
    for case_id, (features, target) in answerability.population(lang, which).items():
        if case_id not in scores:
            raise SystemExit(f"falta la nota del lector para {lang}:{which} {case_id}")
        out[case_id] = ([features[0], scores[case_id]], target)
    return out


def threshold_at(good: Sequence[float], alarm: float) -> float:
    """Listón que avisa (nota < listón) en la parte ``alarm`` de las buenas."""
    ordered = sorted(good)
    count = round(alarm * len(ordered))
    return ordered[count] if count < len(ordered) else ordered[-1] + 1e-9


def below(threshold: float) -> Callable[[list[float]], bool]:
    """Aviso del lector: la nota del caso queda bajo el listón."""
    return lambda row: row[1] < threshold


def fit() -> dict[str, Any]:
    out: dict[str, Any] = {"model": MODEL, "revision": REVISION}
    for lang in ("es", "en"):
        data: dict[str, tuple[list[float], int]] = {}
        for which in ("trap", "sel"):
            data.update(rows(lang, which))
        good = [f for f, t in data.values() if t == 0]
        cut = writer_g.CUTS[lang]
        alarm = sum(f[0] < cut for f in good) / len(good)
        out[lang] = {
            "threshold": threshold_at([f[1] for f in good], alarm),
            "matched_false_alarm_percent": round(100 * alarm, 2),
            "fit_cases": {"traps": sum(t for _, t in data.values()), "good": len(good)},
        }
    (answerability.RESULTS / "reader-fit.json").write_text(
        json.dumps(out, indent=2) + "\n", "utf-8"
    )
    return out


def exam() -> dict[str, Any]:
    frozen = json.loads((answerability.RESULTS / "reader-fit.json").read_text("utf-8"))
    out: dict[str, Any] = {"model": MODEL, "revision": REVISION}
    for lang, which in answerability.EXAM_SETS:
        data = rows(lang, which)
        cut = writer_g.CUTS[lang]
        listed = float(frozen[lang]["threshold"])
        good = [f for f, t in data.values() if t == 0]
        alarm = sum(f[0] < cut for f in good) / len(good)
        matched = threshold_at([f[1] for f in good], alarm)
        out[f"{lang}:{which}"] = {
            "frozen": answerability.compare(data, answerability.under(cut), below(listed)),
            "same_false_alarm": answerability.compare(
                data, answerability.under(cut), below(matched)
            ),
        }
    (answerability.RESULTS / "reader-exam.json").write_text(
        json.dumps(out, indent=2) + "\n", "utf-8"
    )
    return out


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.reader")
    parser.add_argument("command", choices=("prepare", "merge", "fit", "exam"))
    parser.add_argument("--file", type=Path, help="preparado (prepare) o calculado (merge)")
    args = parser.parse_args()
    if args.command in ("prepare", "merge"):
        if args.file is None:
            parser.error("prepare y merge piden --file")
        count = prepare(args.file) if args.command == "prepare" else merge(args.file)
        logger.info("%s: %d casos", args.command, count)
        return 0
    result = fit() if args.command == "fit" else exam()
    sys.stdout.write(json.dumps(result, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
