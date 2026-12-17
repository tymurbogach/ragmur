"""F04, segunda ronda: la probabilidad de NO del revisor, con su listón por idioma.

Plan y puertas, escritos antes de medir: ``eval/results/f-2026-12-17/check-plan.md``.

    python -m eval.phase1.doubt run --sets es:dev en:dev
    python -m eval.phase1.doubt select
    python -m eval.phase1.doubt run --sets es:test en:test
    python -m eval.phase1.doubt confirm

``run`` necesita el Ollama desechable y su túnel, y las respuestas del redactor final.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import statistics
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from eval.phase1 import final, topk
from eval.phase1 import final_score as scoring

logger = logging.getLogger(__name__)

WRITER: Final = "4b-r"
OUT: Final = final.DATA / "doubt"
SELECTION: Final = scoring.RESULTS / "check-selection.json"
SIGNAL: Final = "blind"
CUTS: Final = tuple(0.75 + 0.25 * step for step in range(18))
SELECT_MAX_FALSE_ALARMS: Final = 11.5

Scores = Mapping[str, Mapping[str, float | None]]


def path(lang: str, which: str) -> Path:
    return OUT / f"{lang}.{which}.jsonl"


async def run_set(lang: str, which: str, writer: str) -> None:
    from ragmur_answer.core.config import LLMSettings
    from ragmur_answer.generation.doubt import messages
    from ragmur_answer.llm.provider import LLMError, probability_of_no

    settings = LLMSettings(
        llm_model=final.WRITERS[WRITER], llm_api_base=topk.OLLAMA_URL, llm_timeout_seconds=300
    )
    answers = {r["id"]: r for r in final.read_jsonl(final.answers_path(lang, which, writer))}
    cases = final.cases(lang, which)
    missing = [c["id"] for c in cases if c["id"] not in answers]
    if missing:
        raise SystemExit(f"faltan {len(missing)} respuestas de {lang}:{which}")
    target = path(lang, which)
    target.parent.mkdir(parents=True, exist_ok=True)
    done = {row["id"] for row in final.read_jsonl(target)}
    pending = [c for c in cases if c["id"] not in done and not answers[c["id"]]["abstained"]]
    logger.warning("%s %s: %d respuestas por revisar", lang, which, len(pending))
    with target.open("a", encoding="utf-8") as out:
        for case in pending:
            texts = [chunk["text"] for chunk in case["chunks"]]
            row: dict[str, Any] = {"id": case["id"]}
            for name in (SIGNAL,):
                prompt = messages(name, case["question"], texts, str(answers[case["id"]]["answer"]))
                started = time.perf_counter()
                try:
                    row[name] = await probability_of_no(prompt, settings=settings)
                except LLMError as exc:
                    if "neither yes nor no" not in str(exc):
                        raise
                    row[name] = None
                row[f"{name}_seconds"] = round(time.perf_counter() - started, 3)
            out.write(json.dumps(row) + "\n")
            out.flush()


def signal_value(row: Mapping[str, float | None], signal: str) -> float:
    """El número de una señal. Sin respuesta legible del revisor, cuenta como 0 (no avisa)."""
    if signal == "both":
        return (signal_value(row, "exact") + signal_value(row, "blind")) / 2
    value = row[signal]
    return 0.0 if value is None else float(value)


def warner(scores: Scores, signal: str, threshold: float, cut: float = 0.75) -> scoring.Warner:
    base = scoring.cut_warner(cut)

    def warned(case: Mapping[str, Any]) -> bool:
        row = scores.get(case["id"])
        return base(case) or (row is not None and signal_value(row, signal) >= threshold)

    return warned


def best_setting(
    cases: Sequence[Mapping[str, Any]],
    answers: Sequence[Mapping[str, Any]],
    scores: Scores,
    signal: str,
    cuts: Sequence[float],
    max_false_alarms: float,
) -> tuple[float, float] | None:
    """El par ``(corte, listón)`` que menos trampas deja sin avisar dentro del presupuesto."""
    values = sorted({signal_value(row, signal) for row in scores.values()} - {0.0}, reverse=True)
    best: tuple[int, float, float, float] | None = None
    for cut in cuts:
        base = scoring.cut_warner(cut)
        weak = {case["id"]: base(case) for case in cases}
        for threshold in values:

            def warned(
                case: Mapping[str, Any],
                threshold: float = threshold,
                weak: Mapping[str, bool] = weak,
            ) -> bool:
                row = scores.get(case["id"])
                doubted = row is not None and signal_value(row, signal) >= threshold
                return weak[case["id"]] or doubted

            figures = scoring.summarize_nomiracl(scoring.nomiracl_outcomes(cases, answers, warned))
            alarms = figures["false_alarms"]
            share = 100 * alarms["count"] / alarms["n"] if alarms["n"] else 0.0
            if share > max_false_alarms:
                # Bajar más el listón solo puede añadir avisos.
                break
            key = (int(figures["traps_unwarned"]["count"]), share, cut, -threshold)
            if best is None or key < best:
                best = key
    return None if best is None else (best[2], -best[3])


def measure(
    lang: str, which: str, cut: float, threshold: float, writer: str = WRITER
) -> dict[str, Any]:
    cases = final.cases(lang, which)
    before = scoring.nomiracl_outcomes(
        cases, final.read_jsonl(final.answers_path(lang, which, "4b")), scoring.cut_warner(0.75)
    )
    rows = final.read_jsonl(path(lang, which))
    scores = {row["id"]: row for row in rows}
    answers = final.read_jsonl(final.answers_path(lang, which, writer))
    unscored = [r["id"] for r in answers if not r["abstained"] and r["id"] not in scores]
    if unscored:
        raise SystemExit(f"faltan {len(unscored)} revisiones de {lang}:{which}")
    after = scoring.nomiracl_outcomes(cases, answers, warner(scores, SIGNAL, threshold, cut))
    old, new = scoring.summarize_nomiracl(before), scoring.summarize_nomiracl(after)
    traps = [i for i, row in before.items() if row["kind"] == "trap"]
    was, now = old["traps_unwarned"]["count"], new["traps_unwarned"]["count"]
    return {
        "cut": cut,
        "threshold": threshold,
        "today": old,
        "with_check": new,
        "relative_drop_percent": round(100 * (was - now) / was, 1) if was else 0.0,
        "p": scoring.paired_flag(before, after, "unwarned", traps)["p"],
        "p50_added_seconds": round(
            statistics.median(float(row[f"{SIGNAL}_seconds"]) for row in rows), 2
        ),
    }


def select() -> None:
    result: dict[str, Any] = {"signal": SIGNAL, "langs": {}}
    for lang in final.LANGS:
        cases = final.cases(lang, "dev")
        answers = final.read_jsonl(final.answers_path(lang, "dev", WRITER))
        scores = {row["id"]: row for row in final.read_jsonl(path(lang, "dev"))}
        setting = best_setting(cases, answers, scores, SIGNAL, CUTS, SELECT_MAX_FALSE_ALARMS)
        if setting is None:
            result["langs"][lang] = {"passes": False}
            continue
        figures = measure(lang, "dev", *setting)
        alarms = figures["with_check"]["false_alarms"]["percent"]
        figures["passes"] = figures["relative_drop_percent"] >= 30 and alarms <= 12
        result["langs"][lang] = figures
    text = json.dumps(result, indent=2) + "\n"
    SELECTION.write_text(text, "utf-8")
    sys.stdout.write(text)


def confirm() -> None:
    selection = json.loads(SELECTION.read_text("utf-8"))
    target = scoring.RESULTS / "check-exam.json"
    if target.is_file():
        raise SystemExit(f"el examen ya se leyó: {target.name}")
    result: dict[str, Any] = {"signal": SIGNAL}
    for lang, chosen in selection["langs"].items():
        if not chosen["passes"]:
            result[lang] = {"read": False}
            continue
        figures = measure(lang, "test", chosen["cut"], chosen["threshold"])
        figures["passes"] = (
            figures["relative_drop_percent"] >= 25
            and figures["p"] < 0.05
            and figures["with_check"]["false_alarms"]["percent"] <= 13
            and figures["p50_added_seconds"] <= 1
        )
        result[lang] = {"read": True, **figures}
    text = json.dumps(result, indent=2) + "\n"
    target.write_text(text, "utf-8")
    sys.stdout.write(text)


def shipped() -> None:
    """El sistema que se despliega: redactor original y el aviso ya congelado en inglés."""
    target = scoring.RESULTS / "check-en-shipped.json"
    if target.is_file():
        raise SystemExit(f"ya se midió: {target.name}")
    frozen = json.loads(SELECTION.read_text("utf-8"))["langs"]["en"]
    figures = measure("en", "test", frozen["cut"], frozen["threshold"], writer="4b")
    figures["passes"] = (
        figures["relative_drop_percent"] >= 25
        and figures["p"] < 0.05
        and figures["with_check"]["false_alarms"]["percent"] <= 13
        and figures["p50_added_seconds"] <= 1
    )
    text = json.dumps(figures, indent=2) + "\n"
    target.write_text(text, "utf-8")
    sys.stdout.write(text)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.doubt")
    parser.add_argument("command", choices=["run", "select", "confirm", "shipped"])
    parser.add_argument("--sets", nargs="*", default=[])
    parser.add_argument("--writer", choices=sorted(final.WRITERS), default=WRITER)
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s")
    if args.command == "run":
        final.wait_http(f"{topk.OLLAMA_URL}/api/tags", "Ollama")
        for lang, which in final.pairs(args.sets):
            asyncio.run(run_set(lang, which, args.writer))
    elif args.command == "select":
        select()
    elif args.command == "shipped":
        shipped()
    else:
        confirm()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
