"""F04: examen nuevo de la autorrevisión en español, con preguntas de MLQA sin usar.

Plan y puertas, escritos antes de medir: ``eval/results/f-2026-12-17/check-es-plan.md``.

Órdenes: ``retrieve`` (necesita el buscador desechable), ``answer`` (necesita el Ollama
desechable) y ``report``.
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
from typing import Any, Final

import httpx

from eval.phase1 import doubt, final, topk
from eval.phase1 import final_score as scoring
from eval.phase1 import router_remote as remote

logger = logging.getLogger(__name__)

OUT: Final = final.DATA / "fresh-es"
RESULT: Final = scoring.RESULTS / "check-es-exam.json"
PER_KIND: Final = 700
POOL: Final = 15
THRESHOLD: Final = 0.986439288369006
CUT: Final = 2.0


def fresh_questions(
    everything: Sequence[Mapping[str, Any]], used: Sequence[Mapping[str, Any]], per_kind: int
) -> list[dict[str, Any]]:
    """Preguntas que no están en el marcador; la primera mitad serán trampas."""
    taken = {str(q["id"]) for q in used}
    free = [q for q in everything if str(q["id"]) not in taken]
    chosen = final.sample(free, 2 * per_kind)
    return [
        {**q, "kind": "trap" if number < per_kind else "answerable"}
        for number, q in enumerate(chosen)
    ]


def contains_gold(text: str, golds: Sequence[str]) -> bool:
    plain = scoring.plain(text, "es")
    return any(topk.has_gold(plain, scoring.plain(gold, "es")) for gold in golds)


def select_chunks(
    question: Mapping[str, Any], hits: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]] | None:
    """Los 5 fragmentos del caso, o ``None`` si la pregunta no sirve para su tipo."""
    golds = question["golds"]
    if question["kind"] == "trap":
        left = [
            hit
            for hit in hits
            if hit["docid"] != question["docid"] and not contains_gold(str(hit["text"]), golds)
        ][: final.TOP_K]
        return [dict(hit) for hit in left] if len(left) == final.TOP_K else None
    top = [dict(hit) for hit in hits[: final.TOP_K]]
    return top if any(contains_gold(str(hit["text"]), golds) for hit in top) else None


def retrieve() -> None:
    source = final.BENCH / "mlqa_es" / "test.json"
    everything, _ = final.read_mlqa(json.loads(source.read_text("utf-8")))
    used = json.loads((final.folder("es") / "questions.json").read_text("utf-8"))
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / "cases.jsonl"
    done = {row["id"] for row in final.read_jsonl(target)}
    final.wait_http(f"http://127.0.0.1:{remote.SEARCH_PORT}/health", "el buscador")
    with httpx.Client(timeout=120) as client, target.open("a", encoding="utf-8") as out:
        for question in fresh_questions(everything, used, PER_KIND):
            if question["id"] in done:
                continue
            response = client.post(
                topk.SEARCH_URL,
                json={"query": question["question"], "top_k": POOL, "candidates": final.CANDIDATES},
            )
            response.raise_for_status()
            data = response.json()
            if data["foreign"]:
                raise SystemExit("la búsqueda devolvió fragmentos de otro tenant o dueño")
            hits = [{k: hit[k] for k in ("docid", "text", "score")} for hit in data["results"]]
            chunks = select_chunks(question, hits)
            row = {
                "id": question["id"],
                "kind": question["kind"],
                "question": question["question"],
                "golds": question["golds"],
                "chunks": chunks,
            }
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()


async def answer() -> None:
    from ragmur_answer.client.core import Chunk
    from ragmur_answer.core.config import LLMSettings
    from ragmur_answer.generation.doubt import messages
    from ragmur_answer.generation.generator import generate
    from ragmur_answer.generation.prompt import SYSTEM_PROMPT, system_prompt
    from ragmur_answer.llm.provider import LLMError, probability_of_no

    settings = LLMSettings(
        llm_model=final.WRITERS["4b"],
        llm_api_base=topk.OLLAMA_URL,
        llm_max_tokens=topk.MAX_TOKENS,
        llm_think=False,
        llm_timeout_seconds=300,
    )
    target = OUT / "answers.jsonl"
    done = {row["id"] for row in final.read_jsonl(target)}
    cases = [c for c in final.read_jsonl(OUT / "cases.jsonl") if c["chunks"]]
    logger.warning("%d casos, %d ya contestados", len(cases), len(done))
    with target.open("a", encoding="utf-8") as out:
        for case in cases:
            if case["id"] in done:
                continue
            texts = [chunk["text"] for chunk in case["chunks"]]
            chunks = [Chunk(str(i), "", "", {}, text, 0.0) for i, text in enumerate(texts)]
            if system_prompt(case["question"], chunks) != SYSTEM_PROMPT:
                raise SystemExit(f"{case['id']}: el caso no se detecta como español")
            result = await generate(
                case["question"], chunks, settings=settings, max_context_chars=topk.CONTEXT_CHARS
            )
            row: dict[str, Any] = {
                "id": case["id"],
                "answer": result.text,
                "abstained": result.text is None,
            }
            if result.text is not None:
                prompt = messages("blind", case["question"], texts, result.text)
                started = time.perf_counter()
                try:
                    row["blind"] = await probability_of_no(prompt, settings=settings)
                except LLMError as exc:
                    if "neither yes nor no" not in str(exc):
                        raise
                    row["blind"] = None
                row["blind_seconds"] = round(time.perf_counter() - started, 3)
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()


def outcomes(
    cases: Sequence[Mapping[str, Any]], answers: Sequence[Mapping[str, Any]], warned: scoring.Warner
) -> scoring.Outcomes:
    golds = {case["id"]: case["golds"] for case in cases}
    rows = [
        {
            **row,
            "cited_relevant": row["answer"] is not None
            and contains_gold(str(row["answer"]), golds[row["id"]]),
        }
        for row in answers
    ]
    return scoring.nomiracl_outcomes(cases, rows, warned)


def measure(
    cases: Sequence[Mapping[str, Any]], answers: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    scores = {row["id"]: row for row in answers if not row["abstained"]}
    before = outcomes(cases, answers, scoring.cut_warner(0.75))
    after = outcomes(cases, answers, doubt.warner(scores, "blind", THRESHOLD, CUT))
    old, new = scoring.summarize_nomiracl(before), scoring.summarize_nomiracl(after)
    traps = [i for i, row in before.items() if row["kind"] == "trap"]
    was, now = old["traps_unwarned"]["count"], new["traps_unwarned"]["count"]
    drop = 100 * (was - now) / was if was else 0.0
    p = scoring.paired_flag(before, after, "unwarned", traps)["p"]
    seconds = statistics.median(float(row["blind_seconds"]) for row in scores.values())
    alarms = new["false_alarms"]["percent"] or 0.0
    return {
        "cut": CUT,
        "threshold": THRESHOLD,
        "today": old,
        "with_check": new,
        "relative_drop_percent": round(drop, 1),
        "p": p,
        "p50_added_seconds": round(seconds, 2),
        "passes": drop >= 25 and p < 0.05 and alarms <= 13 and seconds <= 1,
    }


def report() -> None:
    if RESULT.is_file():
        raise SystemExit(f"el examen ya se leyó: {RESULT.name}")
    cases = [c for c in final.read_jsonl(OUT / "cases.jsonl") if c["chunks"]]
    text = json.dumps(measure(cases, final.read_jsonl(OUT / "answers.jsonl")), indent=2) + "\n"
    RESULT.write_text(text, "utf-8")
    sys.stdout.write(text)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.fresh_es")
    parser.add_argument("command", choices=["retrieve", "answer", "report"])
    command = parser.parse_args().command
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s")
    if command == "retrieve":
        retrieve()
    elif command == "answer":
        final.wait_http(f"{topk.OLLAMA_URL}/api/tags", "Ollama")
        asyncio.run(answer())
    else:
        report()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
