"""Calibra los jueces LLM con las respuestas guardadas de un examen vivo (ciclo I, I02).

Antes de afinar nada con un juez, se comprueba en casos cuya nota ya se sabe:

- **Positivos:** respuestas que el programa da por correctas (una respuesta humana de
  XQuAD-es aparece en ellas). El juez debe decir `correct`.
- **Negativos construidos:** cada pregunta con la respuesta humana de otra pregunta del
  mismo artículo, que no contiene la suya. El juez debe decir `incorrect`. La respuesta
  correcta sale de la construcción del caso.
- **Cambios de nota:** respuestas que el programa da por malas y el juez por buenas. Es
  donde el juez aporta algo, y también donde puede ser blando. Se cuentan y se guardan
  para leerlos; no tienen puerta.

Las puertas están fijadas aquí, antes de medir. Un juez pasa si cumple las dos en `tune`
y en `check`.

Uso:
    uv run python -m eval.judge_calibration eval/results/live/<fecha> gpt-oss gemini-flash
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import random
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from eval import judge as judges
from eval.live_exam import CITATION_MARK
from eval.reader.scoring import contains_span, normalize_es, proportion

logger = logging.getLogger(__name__)

POSITIVE_GATE: Final[float] = 0.95
NEGATIVE_GATE: Final[float] = 0.95
SEED: Final[int] = 20261222
HALVES: Final[tuple[str, str]] = ("tune", "check")


@dataclass(frozen=True)
class Item:
    """Un caso para el juez: qué se pregunta, qué es correcto y qué se le enseña."""

    case_id: str
    half: str
    kind: str  # positive, negative o flip_candidate
    question: str
    references: tuple[str, ...]
    answer: str


def article_of(filename: str) -> str:
    """El artículo de un fichero `xquad-es__<artículo>__<nn>.txt`."""
    return filename.split("__")[1]


def _overlaps(first: Sequence[str], second: Sequence[str]) -> bool:
    for one in first:
        for other in second:
            a, b = normalize_es(one), normalize_es(other)
            if contains_span(a, b) or contains_span(b, a):
                return True
    return False


def build_items(rows: Sequence[dict[str, Any]], seed: int = SEED) -> list[Item]:
    """Positivos, negativos construidos y candidatos a cambio de nota."""
    answerable = [row for row in rows if row["kind"] == "answerable"]
    items: list[Item] = []
    for row in answerable:
        if "answer" not in row:
            continue
        references = tuple(row["answers"])
        kind = "positive" if row["outcome"] in ("right", "right_uncited") else "flip_candidate"
        answer = CITATION_MARK.sub("", row["answer"]).strip()
        items.append(Item(row["case_id"], row["half"], kind, row["question"], references, answer))
    for row in sorted(answerable, key=lambda item: item["case_id"]):
        references = tuple(row["answers"])
        others = [
            other
            for other in answerable
            if other["case_id"] != row["case_id"]
            and other["half"] == row["half"]
            and article_of(other["filename"]) == article_of(row["filename"])
            and not _overlaps(references, other["answers"])
        ]
        if not others:
            continue
        other = random.Random(f"{seed}:{row['case_id']}").choice(others)
        items.append(
            Item(
                row["case_id"],
                row["half"],
                "negative",
                row["question"],
                references,
                str(other["answers"][0]),
            )
        )
    return items


def gate_report(items: Sequence[Item], verdicts: Sequence[str]) -> dict[str, Any]:
    """Resultado por mitad y si el juez pasa las dos puertas en las dos mitades."""
    report: dict[str, Any] = {}
    passed = True
    pairs = list(zip(items, verdicts, strict=True))
    for half in HALVES:
        mine = [(item, verdict) for item, verdict in pairs if item.half == half]
        positives = [verdict for item, verdict in mine if item.kind == "positive"]
        negatives = [verdict for item, verdict in mine if item.kind == "negative"]
        flips = [verdict for item, verdict in mine if item.kind == "flip_candidate"]
        positive = proportion(sum(1 for v in positives if v == "correct"), len(positives))
        negative = proportion(sum(1 for v in negatives if v == "incorrect"), len(negatives))
        half_passed = bool(
            positives
            and negatives
            and positive["rate"] >= POSITIVE_GATE
            and negative["rate"] >= NEGATIVE_GATE
        )
        passed = passed and half_passed
        report[half] = {
            "positive_correct": positive,
            "negative_incorrect": negative,
            "program_wrong": len(flips),
            "program_wrong_judge_correct": sum(1 for v in flips if v == "correct"),
            "program_wrong_judge_partial": sum(1 for v in flips if v == "partial"),
            "unscored": sum(1 for _, verdict in mine if verdict in ("invalid", "error")),
            "passed": half_passed,
        }
    report["passed"] = passed
    return report


async def calibrate(
    items: Sequence[Item], judge_id: str
) -> tuple[dict[str, Any], list[judges.Grade]]:
    settings = judges.judge_settings(judges.JUDGES[judge_id])
    grades = await judges.grade_many(
        [(item.question, item.references, item.answer) for item in items], settings=settings
    )
    report = gate_report(items, [grade.verdict for grade in grades])
    report["seconds_p50"] = statistics.median(grade.seconds for grade in grades) if grades else None
    return report, grades


async def main_async(args: argparse.Namespace) -> int:
    folder: Path = args.run
    rows = [
        json.loads(line)
        for line in (folder / "per_query" / "cases.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    items = build_items(rows)
    summary: dict[str, Any] = {
        "run": folder.name,
        "gates": {"positive_correct": POSITIVE_GATE, "negative_incorrect": NEGATIVE_GATE},
        "items": {
            kind: sum(1 for item in items if item.kind == kind)
            for kind in ("positive", "negative", "flip_candidate")
        },
        "judges": {},
    }
    for judge_id in args.judges:
        report, grades = await calibrate(items, judge_id)
        summary["judges"][judge_id] = {"model": judges.JUDGES[judge_id].model, **report}
        dump = folder / "per_query" / f"judge-{judge_id}.jsonl"
        with dump.open("w", encoding="utf-8") as out:
            for item, grade in zip(items, grades, strict=True):
                record = {**item.__dict__, "verdict": grade.verdict, "reason": grade.reason}
                out.write(json.dumps(record, ensure_ascii=False) + "\n")
        logger.info(
            "%s passed=%s %s",
            judge_id,
            report["passed"],
            json.dumps(
                {
                    half: {key: value for key, value in report[half].items() if key != "passed"}
                    for half in HALVES
                },
                ensure_ascii=False,
            ),
        )
    out_path = folder / "judge-calibration.json"
    if out_path.exists():
        # Varios jueces pueden calibrarse en procesos separados: se suman al fichero.
        earlier = json.loads(out_path.read_text(encoding="utf-8"))
        summary["judges"] = earlier.get("judges", {}) | summary["judges"]
    out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    logger.info("Summary: %s", out_path)
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run", type=Path, help="folder of a live exam run")
    parser.add_argument("judges", nargs="+", choices=sorted(judges.JUDGES))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    raise SystemExit(asyncio.run(main_async(args)))


if __name__ == "__main__":
    main()
