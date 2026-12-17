"""Compara otro redactor con el de producción, sobre fragmentos ya recuperados.

Reutiliza las búsquedas guardadas de `topk` (SQAC) y `nomiracl` (trampas de `dev`), así
que solo necesita un Ollama. Puertas: `eval/results/w9-2026-12-17/plan.md`.

Órdenes: ``up``, ``generate``, ``report``, ``down``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import statistics
import sys
import time
import urllib.request
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from eval.external.messirve import REPO_ROOT
from eval.phase1 import nomiracl, topk
from eval.phase1 import router_remote as remote
from eval.reader.scoring import token_f1

logger = logging.getLogger(__name__)

MODEL: Final = "ollama_chat/qwen3.5:9b"
ARM: Final = 5
DATA: Final = REPO_ROOT / "eval" / ".datasets" / "writer"
RESULTS: Final = REPO_ROOT / "eval" / "results" / "w9-2026-12-17"
OUTPUT: Final = DATA / "answers.qwen3.5-9b.jsonl"


def jobs() -> list[dict[str, Any]]:
    """Cada llamada: conjunto, id, pregunta, respuesta humana si la hay y fragmentos."""
    questions = topk.load_questions()
    hits = topk.load_hits()
    out: list[dict[str, Any]] = []
    for question in questions:
        texts = [hit.text for hit in hits[question.id][:ARM]]
        out.append(
            {"set": "answerable", "id": question.id, "question": question.text, "texts": texts}
        )
    for question in topk.missing_sample(questions, hits):
        texts = [hit.text for hit in topk.without_gold(question, hits[question.id])[:ARM]]
        out.append({"set": "missing", "id": question.id, "question": question.text, "texts": texts})
    ranked = json.loads(nomiracl.path("dev", "ranked.json").read_text(encoding="utf-8"))
    for case in ranked:
        if case["kind"] == "trap":
            texts = [chunk["text"] for chunk in case["chunks"]]
            out.append(
                {"set": "trap", "id": case["id"], "question": case["question"], "texts": texts}
            )
    return out


async def generate_all() -> None:
    from ragmur_answer.client.core import Chunk
    from ragmur_answer.core.config import LLMSettings
    from ragmur_answer.generation.generator import generate

    settings = LLMSettings(
        llm_model=MODEL,
        llm_api_base=topk.OLLAMA_URL,
        llm_max_tokens=topk.MAX_TOKENS,
        llm_think=False,
        llm_timeout_seconds=300,
    )
    DATA.mkdir(parents=True, exist_ok=True)
    done = set()
    if OUTPUT.is_file():
        rows = map(json.loads, OUTPUT.read_text(encoding="utf-8").splitlines())
        done = {(row["set"], row["id"]) for row in rows}
    pending = [job for job in jobs() if (job["set"], job["id"]) not in done]
    logger.warning("%d llamadas pendientes", len(pending))
    with OUTPUT.open("a", encoding="utf-8") as out:
        for number, job in enumerate(pending, start=1):
            chunks = [Chunk(str(i), "", "", {}, text, 0.0) for i, text in enumerate(job["texts"])]
            started = time.perf_counter()
            result = await generate(
                job["question"], chunks, settings=settings, max_context_chars=topk.CONTEXT_CHARS
            )
            seconds = time.perf_counter() - started
            if len(result.used) != len(chunks):
                raise SystemExit(f"solo cupieron {len(result.used)} de {len(chunks)} fragmentos")
            if result.completion.prompt_tokens + topk.MAX_TOKENS > topk.OLLAMA_CONTEXT:
                raise SystemExit(f"prompt de {result.completion.prompt_tokens} tokens: no cabe")
            row = {
                "set": job["set"],
                "id": job["id"],
                "abstained": result.text is None,
                "seconds": round(seconds, 3),
                "answer": result.text,
            }
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            if number % 100 == 0:
                logger.warning("%d/%d llamadas", number, len(pending))


def score(
    rows: Iterable[Mapping[str, Any]], golds: Mapping[str, str]
) -> dict[str, dict[str, float]]:
    """Acierto por contención y F1 de tokens por pregunta; una abstención puntúa 0."""
    from ragmur_answer.generation.generator import strip_citations

    out: dict[str, dict[str, float]] = {}
    for row in rows:
        text = None if row["abstained"] else strip_citations(str(row["answer"]))
        gold = golds[row["id"]]
        out[row["id"]] = {
            "correct": float(text is not None and topk.has_gold(text, gold)),
            "f1": 0.0 if text is None else token_f1(text, [gold]),
            "seconds": float(row["seconds"]),
        }
    return out


def compare(
    base: Mapping[str, Mapping[str, float]],
    new: Mapping[str, Mapping[str, float]],
    missing_abstained: tuple[int, int, int],
    trap_answered: tuple[int, int, int],
) -> dict[str, Any]:
    """Cifras y veredicto de las cinco puertas. Las ternas son (antes, después, total)."""
    if set(base) != set(new):
        raise ValueError("los dos modelos no contestan a las mismas preguntas")
    ids: Sequence[str] = sorted(base)
    n = len(ids)
    gained = sum(new[i]["correct"] > base[i]["correct"] for i in ids)
    lost = sum(new[i]["correct"] < base[i]["correct"] for i in ids)

    def mean(rows: Mapping[str, Mapping[str, float]], key: str) -> float:
        return sum(rows[i][key] for i in ids) / n

    p50 = [statistics.median(rows[i]["seconds"] for i in ids) for rows in (base, new)]
    before, after, missing = missing_abstained
    trap_before, trap_after, traps = trap_answered
    p_value = topk.mcnemar_p(gained, lost)
    figures = {
        "n": n,
        "correct_percent": [round(100 * mean(r, "correct"), 2) for r in (base, new)],
        "gained": gained,
        "lost": lost,
        "p": round(p_value, 6),
        "f1": [round(mean(r, "f1"), 4) for r in (base, new)],
        "p50_seconds": [round(value, 2) for value in p50],
        "missing_abstained_percent": [round(100 * x / missing, 2) for x in (before, after)],
        "trap_answered": [trap_before, trap_after, traps],
    }
    checks = {
        "accuracy": 100 * (gained - lost) / n >= 2 and p_value < 0.05,
        "f1": mean(new, "f1") >= mean(base, "f1"),
        "missing": 100 * (before - after) / missing <= 3,
        "traps": trap_after <= trap_before,
        "latency": p50[1] - p50[0] <= 1,
    }
    return {**figures, "checks": checks, "passed": all(checks.values())}


def read(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def report() -> None:
    golds = {q.id: q.gold for q in topk.load_questions()}
    old = [row for row in read(topk.ANSWERS) if row["arm"] == ARM]
    new = read(OUTPUT)
    trap_old = [r for r in nomiracl.read_answers("dev", "base") if r["kind"] == "trap"]
    trap_new = [r for r in new if r["set"] == "trap"]
    missing_old = [r for r in old if r["kind"] == "missing"]
    missing_new = [r for r in new if r["set"] == "missing"]
    if (len(missing_old), len(trap_old)) != (len(missing_new), len(trap_new)):
        raise SystemExit("faltan respuestas del 9b: termina `generate` antes")
    result = compare(
        score([r for r in old if r["kind"] == "answerable"], golds),
        score([r for r in new if r["set"] == "answerable"], golds),
        (
            sum(bool(r["abstained"]) for r in missing_old),
            sum(bool(r["abstained"]) for r in missing_new),
            len(missing_new),
        ),
        (
            sum(not r["abstained"] for r in trap_old),
            sum(not r["abstained"] for r in trap_new),
            len(trap_new),
        ),
    )
    text = json.dumps(result, indent=2) + "\n"
    (RESULTS / "summary.json").write_text(text, encoding="utf-8")
    sys.stdout.write(text)


def up() -> None:
    remote.docker("stop", *remote.DEPLOY, check=False)
    topk.ollama()
    remote.tunnel()
    for _ in range(30):
        try:
            urllib.request.urlopen(f"{topk.OLLAMA_URL}/api/tags", timeout=3)
            return
        except OSError:
            time.sleep(2)
    raise SystemExit("Ollama no contesta")


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.writer")
    parser.add_argument("command", choices=["up", "generate", "report", "down"])
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s")
    commands: dict[str, Callable[[], None]] = {
        "up": up,
        "generate": lambda: asyncio.run(generate_all()),
        "report": report,
        "down": lambda: remote.down(purge=False),
    }
    commands[args.command]()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
