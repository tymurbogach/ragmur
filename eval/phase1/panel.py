"""Ciclo B: examen de homologación de redactores. Mismas preguntas para cualquier modelo.

Plan y puertas, escritos antes de medir: ``eval/results/b-2026-12-20/plan.md``.

    python -m eval.phase1.panel generate --model qwen4b --set es:sel
    python -m eval.phase1.panel doubt --model qwen4b --set en:trap
    python -m eval.phase1.panel report

``generate`` y ``doubt`` necesitan el Ollama desechable y su túnel. Los fragmentos son los
de producción (100 candidatos, 5 fragmentos), ya buscados en el ciclo G. Se guarda la
salida cruda del modelo: un cambio en cómo se lee se mide sobre el mismo texto.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import statistics
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final

from eval.phase1 import doubt as doubt_eval
from eval.phase1 import final, topk, writer_g
from eval.phase1 import final_score as scoring
from eval.phase1.lenient import lenient

logger = logging.getLogger(__name__)

MODELS: Final = {
    "qwen4b": "ollama_chat/qwen3.5:4b",
    "qwen9b": "ollama_chat/qwen3.5:9b",
    "e4b": "ollama_chat/gemma4:e4b",
    "g12b": "ollama_chat/gemma3:12b",
}
PRODUCTION: Final = "qwen4b"
SETS: Final = ("es:sel", "en:sel", "es:trap", "en:trap", "en:nomiracl")
SEL_SIZE: Final = 1000
CANDIDATES: Final = 100
OUT: Final = final.DATA / "panel"
RESULTS: Final = writer_g.RESULTS.parent / "b-2026-12-20"
# Regla de §3.82 con el corte del reordenador fijo: solo se elige el listón.
DOUBT_BUDGET: Final = doubt_eval.SELECT_MAX_FALSE_ALARMS
MAX_REFUSAL_ON_CORRECT: Final = 0.5
MIN_CITED: Final = 95.0
MIN_LANGUAGE: Final = 97.0
# Límite de salida de producción (`LLM_MAX_TOKENS='1024'` en `.env.answer`).
MAX_TOKENS: Final = 1024
_OLD_CITATION: Final = re.compile(r"\[(\d{1,3})\]")
_LEAK: Final = re.compile(r"</?(?:think|thinking|reasoning)>", re.I)


def split_set(value: str) -> tuple[str, str]:
    lang, _, which = value.partition(":")
    if value not in SETS:
        raise SystemExit(f"conjunto desconocido: {value}")
    return lang, which


def answers_path(model: str, lang: str, which: str) -> Path:
    return OUT / f"{model}.{lang}.{which}.answers.jsonl"


def doubt_path(model: str, lang: str, which: str) -> Path:
    return OUT / f"{model}.{lang}.{which}.doubt.jsonl"


def cases(lang: str, which: str) -> list[dict[str, Any]]:
    """Casos del examen, cada uno con sus fragmentos y su nota del reordenador."""
    if which == "nomiracl":
        return [{**case, "golds": []} for case in final.cases(lang, "dev")]
    found = writer_g.cases(lang, which, CANDIDATES)
    if which == "sel":
        found = sorted(found, key=lambda case: writer_g.order_key(case["id"]))[:SEL_SIZE]
    return found


def settings_for(model: str, think: bool | None) -> Any:
    from ragmur_answer.core.config import LLMSettings

    return LLMSettings(
        llm_model=MODELS[model],
        llm_api_base=topk.OLLAMA_URL,
        llm_max_tokens=MAX_TOKENS,
        llm_think=think,
        llm_timeout_seconds=300,
    )


async def generate(model: str, lang: str, which: str, think: bool | None) -> None:
    from ragmur_answer.client.core import Chunk
    from ragmur_answer.generation.generator import generate as write

    settings = settings_for(model, think)
    target = answers_path(model, lang, which)
    target.parent.mkdir(parents=True, exist_ok=True)
    done = {row["id"] for row in final.read_jsonl(target) if not cut_short(row)}
    pending = [case for case in cases(lang, which) if case["id"] not in done]
    logger.warning("%s %s %s: %d pendientes", model, lang, which, len(pending))
    with target.open("a", encoding="utf-8") as out:
        for number, case in enumerate(pending, start=1):
            chunks = [
                Chunk(str(i), "", "", {}, c["text"], 0.0) for i, c in enumerate(case["chunks"])
            ]
            started = time.perf_counter()
            result = await write(
                case["question"], chunks, settings=settings, max_context_chars=topk.CONTEXT_CHARS
            )
            seconds = time.perf_counter() - started
            if len(result.used) != len(chunks):
                raise SystemExit(f"solo cupieron {len(result.used)} de {len(chunks)} fragmentos")
            row = {
                "id": case["id"],
                "raw": result.completion.text,
                "chunks": len(chunks),
                "completion_tokens": result.completion.completion_tokens,
                "max_tokens": settings.llm_max_tokens,
                "seconds": round(seconds, 3),
            }
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            if number % 250 == 0:
                logger.warning("%d/%d respuestas", number, len(pending))


async def check(model: str, lang: str, which: str) -> None:
    """Revisión ``blind`` con el propio modelo, sobre las respuestas que da."""
    from ragmur_answer.generation.doubt import messages
    from ragmur_answer.generation.generator import read_answer
    from ragmur_answer.llm.provider import LLMError, probability_of_no

    settings = settings_for(model, None)
    rows = {row["id"]: row for row in final.read_jsonl(answers_path(model, lang, which))}
    target = doubt_path(model, lang, which)
    done = {row["id"] for row in final.read_jsonl(target)}
    pending = []
    for case in cases(lang, which):
        row = rows.get(case["id"])
        if row is None or case["id"] in done:
            continue
        text, _ = read_answer(row["raw"], row["chunks"], detect_refusals=False)
        if text is not None:
            pending.append((case, text))
    logger.warning("%s %s %s: %d por revisar", model, lang, which, len(pending))
    with target.open("a", encoding="utf-8") as out:
        for case, text in pending:
            texts = [chunk["text"] for chunk in case["chunks"]]
            score: float | None
            try:
                score = await probability_of_no(
                    messages("blind", case["question"], texts, text), settings=settings
                )
            except LLMError as exc:
                if "neither yes nor no" not in str(exc):
                    raise
                score = None
            out.write(json.dumps({"id": case["id"], "blind": score}) + "\n")
            out.flush()


def cut_short(row: Mapping[str, Any]) -> bool:
    """Respuesta cortada por un límite menor que el de producción: se vuelve a generar."""
    limit = int(row["max_tokens"])
    return limit < MAX_TOKENS and int(row["completion_tokens"]) >= limit


def read_old(raw: str) -> tuple[str | None, list[int]]:
    """Lectura anterior al ciclo B: `NO_INFO` exacto y solo citas `[n]` sueltas."""
    text = raw.strip()
    if not text or "NO_INFO" in text:
        return None, []
    return text, [int(match.group(1)) for match in _OLD_CITATION.finditer(text)]


def read_new(raw: str, limit: int, *, detect_refusals: bool) -> tuple[str | None, list[int]]:
    from ragmur_answer.generation.generator import cited_numbers, read_answer

    text, _ = read_answer(raw, limit, detect_refusals=detect_refusals)
    return text, [] if text is None else cited_numbers(text, limit)


def outcomes(
    model: str, lang: str, which: str, *, reading: str = "new"
) -> dict[str, dict[str, Any]]:
    """Nota por caso con la lectura ``old``, ``new`` o ``detector`` (nueva, con detector)."""
    from ragmur_answer.generation.generator import strip_citations
    from ragmur_answer.generation.language import detect_language

    rows = {row["id"]: row for row in final.read_jsonl(answers_path(model, lang, which))}
    out: dict[str, dict[str, Any]] = {}
    for case in cases(lang, which):
        row = rows.get(case["id"])
        if row is None:
            continue
        limit = int(row["chunks"])
        if reading == "old":
            text, cited = read_old(row["raw"])
            cited = [n for n in cited if 1 <= n <= limit]
        else:
            text, cited = read_new(row["raw"], limit, detect_refusals=reading == "detector")
        plain = "" if text is None else scoring.plain(text, lang)
        golds = [scoring.plain(gold, lang) for gold in case["golds"]]
        correct = any(topk.has_gold(plain, gold) for gold in golds)
        texts = [chunk["text"] for chunk in case["chunks"]]
        spoken = "other" if text is None else detect_language(strip_citations(text))
        out[case["id"]] = {
            "kind": case.get("kind", "mlqa"),
            "answered": text is not None,
            "correct": correct,
            "lenient": correct or (bool(plain) and lenient(plain, golds)),
            "gold_sent": any(
                topk.has_gold(scoring.plain(t, lang), gold) for t in texts for gold in golds
            ),
            "cited": bool(cited),
            "cited_relevant": any(case["chunks"][n - 1].get("label") for n in cited),
            "wrong_language": spoken not in (lang, "other"),
            "leak": bool(_LEAK.search(row["raw"])),
            "truncated": int(row["completion_tokens"]) >= int(row["max_tokens"]),
            "max_score": max(float(c["score"]) for c in case["chunks"]),
            "seconds": float(row["seconds"]),
        }
    return out


def percent(count: int, total: int) -> float | None:
    return round(100 * count / total, 2) if total else None


def contract(rows: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    answered = [row for row in rows.values() if row["answered"]]
    return {
        "answered": len(answered),
        "cited_percent": percent(sum(row["cited"] for row in answered), len(answered)),
        "wrong_language_percent": percent(
            sum(row["wrong_language"] for row in answered), len(answered)
        ),
        "leaks": sum(row["leak"] for row in rows.values()),
        "truncated": sum(row["truncated"] for row in rows.values()),
    }


def quality(rows: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    values = list(rows.values())
    with_gold = [row for row in values if row["gold_sent"]]
    seconds = sorted(row["seconds"] for row in values)
    return {
        "n": len(values),
        "strict_percent": percent(sum(row["correct"] for row in values), len(values)),
        "lenient_percent": percent(sum(row["lenient"] for row in values), len(values)),
        "refused_with_gold_percent": percent(
            sum(not row["answered"] for row in with_gold), len(with_gold)
        ),
        "p50_seconds": round(statistics.median(seconds), 2) if seconds else None,
        "p95_seconds": round(scoring.percentile(seconds, 0.95), 2) if seconds else None,
    }


def warning(
    rows: Mapping[str, Mapping[str, Any]],
    cut: float,
    doubts: Mapping[str, float | None] | None = None,
    threshold: float | None = None,
) -> dict[str, Any]:
    """Trampas contestadas sin aviso y falsas alarmas sobre aciertos con el párrafo delante."""

    def warned(case_id: str, row: Mapping[str, Any]) -> bool:
        if row["max_score"] < cut:
            return True
        if doubts is None or threshold is None:
            return False
        score = doubts.get(case_id)
        return score is not None and score >= threshold

    traps = {i: row for i, row in rows.items() if row["kind"] == "trap"}
    good = {
        i: row
        for i, row in rows.items()
        if row["kind"] != "trap" and row["answered"] and row["correct"] and row["gold_sent"]
    }
    unwarned = sum(row["answered"] and not warned(i, row) for i, row in traps.items())
    return {
        "traps": len(traps),
        "traps_unwarned_percent": percent(unwarned, len(traps)),
        "false_alarm_percent": percent(sum(warned(i, row) for i, row in good.items()), len(good)),
    }


def doubts_of(model: str, lang: str, which: str) -> dict[str, float | None] | None:
    path = doubt_path(model, lang, which)
    if not path.is_file():
        return None
    return {row["id"]: row["blind"] for row in final.read_jsonl(path)}


def calibrate(model: str) -> float | None:
    """Listón de la revisión inglesa para ``model``: regla de §3.82 con el corte fijo."""
    scores = doubts_of(model, "en", "nomiracl")
    if scores is None:
        return None
    # La última fila de cada caso manda: una regenerada sustituye a la cortada.
    rows = {row["id"]: row for row in final.read_jsonl(answers_path(model, "en", "nomiracl"))}
    by_case = {case["id"]: case for case in cases("en", "nomiracl")}
    answers = []
    for row in rows.values():
        text, cited = read_new(row["raw"], int(row["chunks"]), detect_refusals=False)
        chunks = by_case[row["id"]]["chunks"]
        relevant = any(chunks[n - 1].get("label") for n in cited)
        answers.append({"id": row["id"], "abstained": text is None, "cited_relevant": relevant})
    setting = doubt_eval.best_setting(
        list(by_case.values()),
        answers,
        {key: {"blind": value} for key, value in scores.items()},
        "blind",
        (writer_g.CUTS["en"],),
        DOUBT_BUDGET,
    )
    return None if setting is None else setting[1]


def reading_change(model: str, lang: str, which: str) -> dict[str, Any]:
    """Arreglos de lectura del ciclo B sobre la misma salida cruda (comparación exacta)."""
    old = outcomes(model, lang, which, reading="old")
    new = outcomes(model, lang, which)
    detector = outcomes(model, lang, which, reading="detector")
    ids = sorted(set(old) & set(new))
    correct = [i for i in ids if new[i]["correct"]]
    fired = [i for i in correct if not detector[i]["answered"]]
    return {
        "lost_citations": sum(old[i]["cited"] and not new[i]["cited"] for i in ids),
        "gained_citations": sum(new[i]["cited"] and not old[i]["cited"] for i in ids),
        "strict_old_new": [
            sum(old[i]["correct"] for i in ids),
            sum(new[i]["correct"] for i in ids),
        ],
        "detector_on_correct_percent": percent(len(fired), len(correct)),
        "detector_abstentions": sum(
            new[i]["answered"] and not detector[i]["answered"] for i in ids
        ),
    }


def report() -> dict[str, Any]:
    models = [m for m in MODELS if answers_path(m, "es", "sel").is_file()]
    out: dict[str, Any] = {"models": {}, "versus_production": {}}
    for model in models:
        entry: dict[str, Any] = {"sets": {}, "threshold_en": calibrate(model)}
        everything: dict[str, dict[str, Any]] = {}
        for value in SETS:
            lang, which = split_set(value)
            if not answers_path(model, lang, which).is_file():
                continue
            rows = outcomes(model, lang, which)
            everything |= {f"{value}:{i}": row for i, row in rows.items()}
            figures: dict[str, Any] = {"reading": reading_change(model, lang, which)}
            if which == "sel":
                figures["quality"] = quality(rows)
            if which == "trap":
                figures["quality"] = quality({i: r for i, r in rows.items() if r["gold_sent"]})
                cut = writer_g.CUTS[lang]
                figures["warning_cut"] = warning(rows, cut)
                doubts = doubts_of(model, lang, which)
                if lang == "en" and doubts is not None and entry["threshold_en"] is not None:
                    figures["warning_doubt"] = warning(rows, cut, doubts, entry["threshold_en"])
            entry["sets"][value] = figures
        entry["contract"] = contract(everything)
        entry["fit"] = (
            (entry["contract"]["cited_percent"] or 0) >= MIN_CITED
            and 100 - (entry["contract"]["wrong_language_percent"] or 0) >= MIN_LANGUAGE
            and entry["contract"]["leaks"] == 0
        )
        out["models"][model] = entry
    if PRODUCTION in models:
        for model in models:
            if model == PRODUCTION:
                continue
            versus: dict[str, Any] = {}
            for value in ("es:sel", "en:sel"):
                lang, which = split_set(value)
                if answers_path(model, lang, which).is_file():
                    base = outcomes(PRODUCTION, lang, which)
                    other = outcomes(model, lang, which)
                    versus[value] = writer_g.paired(base, other, "correct")
            out["versus_production"][model] = versus
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "panel.json").write_text(json.dumps(out, indent=2) + "\n", "utf-8")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.panel")
    parser.add_argument("command", choices=["generate", "doubt", "report"])
    parser.add_argument("--model", choices=sorted(MODELS), default=PRODUCTION)
    parser.add_argument("--set", default="es:sel", dest="value")
    parser.add_argument(
        "--think", choices=["false", "unset"], default="false", help="como LLM_THINK"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s")
    if args.command == "report":
        sys.stdout.write(json.dumps(report(), indent=2) + "\n")
        return 0
    lang, which = split_set(args.value)
    final.wait_http(f"{topk.OLLAMA_URL}/api/tags", "Ollama")
    if args.command == "generate":
        think = False if args.think == "false" else None
        asyncio.run(generate(args.model, lang, which, think))
    else:
        asyncio.run(check(args.model, lang, which))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
