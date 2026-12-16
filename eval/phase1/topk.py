"""Mide si el redactor de `answer` contesta mejor con 10 fragmentos que con 5.

Preguntas y respuestas humanas de SQAC (`test`), buscadas en un índice desechable
de Skynet que mezcla los párrafos de SQAC con los 300.000 de Wikipedia del ciclo J.
Los dos brazos reciben el principio de la misma lista de resultados y pasan por el
`generate` real de `answer`. La nota la calcula este programa. Reglas y puerta:
`eval/results/k-2026-12-16/plan.md`.

Órdenes, en este orden: ``prepare``, ``up``, ``index``, ``status``, ``serve``,
``retrieve``, ``ollama``, ``generate``, ``report``, ``down``.
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import hashlib
import json
import logging
import math
import random
import statistics
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import httpx

from eval.external.messirve import OUT_DIR as ROUTER_DIR
from eval.external.messirve import REPO_ROOT
from eval.phase1 import router_remote as remote
from eval.reader.scoring import contains_span, normalize_es

logger = logging.getLogger(__name__)

SQAC_DIR: Final = Path.home() / ".local/share/ragmur/external-benchmarks/sqac"
DATA: Final = REPO_ROOT / "eval" / ".datasets" / "topk"
RESULTS: Final = REPO_ROOT / "eval" / "results" / "k-2026-12-16"
RETRIEVAL: Final = DATA / "retrieval.jsonl"
ANSWERS: Final = DATA / "answers.jsonl"

SEARCH_URL: Final = f"http://127.0.0.1:{remote.SEARCH_PORT}/search"
OLLAMA_URL: Final = f"http://127.0.0.1:{remote.OLLAMA_PORT}"

# Los valores del despliegue (`docker-compose.llm.yml` y entorno de `answer`).
MODEL: Final = "ollama_chat/qwen3.5:4b"
MAX_TOKENS: Final = 1024
CONTEXT_CHARS: Final = 12000
OLLAMA_CONTEXT: Final = 8192

ARMS: Final = (5, 10)
CANDIDATES: Final = 30
MISSING_CASES: Final = 600
SEED: Final = 20261216
BLOCK: Final = 50

GATE_MIN_GAIN: Final = 0.02
GATE_MAX_P: Final = 0.05
GATE_MAX_FALSE_RISE: Final = 0.03
GATE_MAX_EXTRA_SECONDS: Final = 1.0


@dataclass(frozen=True)
class Question:
    id: str
    text: str
    gold: str
    docid: str


@dataclass(frozen=True)
class Hit:
    chunk_id: str
    docid: str
    text: str


def context_docid(context: str) -> str:
    return "sqac:" + hashlib.sha256(context.encode()).hexdigest()[:20]


def read_split(payload: Mapping[str, Any]) -> tuple[list[Question], dict[str, tuple[str, str]]]:
    """Preguntas y párrafos (``docid -> (título, texto)``) de un fichero de SQAC."""
    questions: list[Question] = []
    passages: dict[str, tuple[str, str]] = {}
    for article in payload["data"]:
        for paragraph in article["paragraphs"]:
            context = str(paragraph["context"])
            docid = context_docid(context)
            passages[docid] = (str(article.get("title", "")), context)
            for qa in paragraph["qas"]:
                gold = str(qa["answers"][0]["text"])
                if normalize_es(gold):
                    questions.append(Question(str(qa["id"]), str(qa["question"]), gold, docid))
    return questions, passages


def load_questions() -> list[Question]:
    return read_split(json.loads((SQAC_DIR / "test.json").read_text(encoding="utf-8")))[0]


def has_gold(text: str, gold: str) -> bool:
    return contains_span(normalize_es(text), normalize_es(gold))


def gold_rank(question: Question, hits: Sequence[Hit]) -> int | None:
    """Puesto (desde 1) del primer fragmento del párrafo de oro que trae la respuesta."""
    for rank, hit in enumerate(hits, start=1):
        if hit.docid == question.docid and has_gold(hit.text, question.gold):
            return rank
    return None


def without_gold(question: Question, hits: Sequence[Hit]) -> list[Hit]:
    """Los resultados sin el párrafo de oro y sin nada que contenga la respuesta."""
    return [
        hit for hit in hits if hit.docid != question.docid and not has_gold(hit.text, question.gold)
    ]


def missing_sample(
    questions: Sequence[Question], hits: Mapping[str, Sequence[Hit]]
) -> list[Question]:
    """Preguntas del caso "la respuesta no está": deben quedar 10 fragmentos limpios."""
    usable = [q for q in questions if len(without_gold(q, hits[q.id])) >= max(ARMS)]
    random.Random(SEED).shuffle(usable)
    return usable[:MISSING_CASES]


def schedule(
    questions: Sequence[Question], missing: Sequence[Question]
) -> list[tuple[str, Question, int]]:
    """Orden de las llamadas: bloques de preguntas, y dentro un brazo entero y luego otro.

    Dos llamadas seguidas nunca comparten pregunta, así que la caché de prefijo de
    Ollama no abarata el brazo de 10 con el trabajo ya hecho para el de 5.
    """
    calls: list[tuple[str, Question, int]] = []
    for kind, group in (("answerable", questions), ("missing", missing)):
        for block, start in enumerate(range(0, len(group), BLOCK)):
            arms = ARMS if block % 2 == 0 else ARMS[::-1]
            for arm in arms:
                calls += [(kind, question, arm) for question in group[start : start + BLOCK]]
    return calls


def mcnemar_p(gained: int, lost: int) -> float:
    """p bilateral exacta de McNemar sobre los casos en que los brazos discrepan."""
    total = gained + lost
    if total == 0:
        return 1.0
    tail = sum(math.comb(total, k) for k in range(min(gained, lost) + 1))
    return float(min(1.0, 2 * tail / 2**total))


def summarize(records: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Cifras por brazo, comparación pareada y veredicto de la puerta."""
    by: dict[str, dict[int, dict[str, Mapping[str, Any]]]] = {
        kind: {arm: {} for arm in ARMS} for kind in ("answerable", "missing")
    }
    for record in records:
        by[record["kind"]][int(record["arm"])][str(record["id"])] = record
    summary: dict[str, Any] = {}
    for kind, arms in by.items():
        ids = sorted(set(arms[ARMS[0]]) & set(arms[ARMS[1]]))
        out: dict[str, Any] = {"n": len(ids)}
        for arm, rows in arms.items():
            chosen = [rows[i] for i in ids]
            latencies = sorted(float(row["seconds"]) for row in chosen)
            out[str(arm)] = {
                "correct": sum(bool(row["correct"]) for row in chosen),
                "abstained": sum(bool(row["abstained"]) for row in chosen),
                "wrong": sum(not row["correct"] and not row["abstained"] for row in chosen),
                "p50_seconds": round(statistics.median(latencies), 2) if latencies else None,
                "p95_seconds": round(latencies[int(0.95 * (len(latencies) - 1))], 2)
                if latencies
                else None,
                "max_prompt_tokens": max((int(row["prompt_tokens"]) for row in chosen), default=0),
            }
        gained = [i for i in ids if arms[10][i]["correct"] and not arms[5][i]["correct"]]
        lost = [i for i in ids if arms[5][i]["correct"] and not arms[10][i]["correct"]]
        out["gained"], out["lost"] = len(gained), len(lost)
        out["p"] = round(mcnemar_p(len(gained), len(lost)), 4)
        if kind == "answerable":
            strata: dict[str, dict[str, int]] = {}
            for i in ids:
                rank = arms[5][i]["gold_rank"]
                name = "not_in_10" if rank is None or rank > 10 else "1-5" if rank <= 5 else "6-10"
                cell = strata.setdefault(name, {"n": 0, "correct_5": 0, "correct_10": 0})
                cell["n"] += 1
                cell["correct_5"] += bool(arms[5][i]["correct"])
                cell["correct_10"] += bool(arms[10][i]["correct"])
            out["by_gold_position"] = strata
        summary[kind] = out
    answerable, missing = summary["answerable"], summary["missing"]
    if answerable["n"] and missing["n"]:
        gain = (answerable["10"]["correct"] - answerable["5"]["correct"]) / answerable["n"]
        false_rise = (missing["5"]["abstained"] - missing["10"]["abstained"]) / missing["n"]
        extra = answerable["10"]["p50_seconds"] - answerable["5"]["p50_seconds"]
        checks = {
            "gain": gain >= GATE_MIN_GAIN and answerable["p"] < GATE_MAX_P,
            "false_answers": false_rise <= GATE_MAX_FALSE_RISE,
            "latency": extra <= GATE_MAX_EXTRA_SECONDS,
        }
        summary["gate"] = {
            "gain_points": round(100 * gain, 2),
            "false_answer_rise_points": round(100 * false_rise, 2),
            "extra_p50_seconds": round(extra, 2),
            "checks": checks,
            "passed": all(checks.values()),
        }
    return summary


def prepare() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    passages: dict[str, tuple[str, str]] = {}
    for split in ("train", "dev", "test"):
        payload = json.loads((SQAC_DIR / f"{split}.json").read_text(encoding="utf-8"))
        passages |= read_split(payload)[1]
    total = len(passages)
    with gzip.open(DATA / "passages.jsonl.gz", "wt", encoding="utf-8") as out:
        for docid, (title, text) in passages.items():
            out.write(json.dumps({"docid": docid, "title": title, "text": text}) + "\n")
        with gzip.open(ROUTER_DIR / "passages.jsonl.gz", "rt", encoding="utf-8") as stream:
            for line in stream:
                out.write(line)
                total += 1
    (DATA / "decoys.json").write_bytes((ROUTER_DIR / "decoys.json").read_bytes())
    sys.stdout.write(f"{len(passages)} párrafos de SQAC, {total} en total\n")


def retrieve() -> None:
    done = set()
    if RETRIEVAL.is_file():
        done = {json.loads(line)["id"] for line in RETRIEVAL.read_text().splitlines()}
    questions = load_questions()
    with httpx.Client(timeout=120) as client, RETRIEVAL.open("a", encoding="utf-8") as out:
        for number, question in enumerate(questions, start=1):
            if question.id in done:
                continue
            response = client.post(
                SEARCH_URL,
                json={"query": question.text, "top_k": CANDIDATES, "candidates": CANDIDATES},
            )
            response.raise_for_status()
            data = response.json()
            if data["foreign"]:
                raise SystemExit("la búsqueda devolvió fragmentos de otro tenant o dueño")
            hits = [
                {key: hit[key] for key in ("chunk_id", "docid", "text")} for hit in data["results"]
            ]
            out.write(json.dumps({"id": question.id, "hits": hits}, ensure_ascii=False) + "\n")
            out.flush()
            if number % 200 == 0:
                logger.warning("buscadas %d de %d", number, len(questions))
    hits_by_id = load_hits()
    ranks = [gold_rank(q, hits_by_id[q.id]) for q in questions]
    for limit in (5, 10, 30):
        found = sum(rank is not None and rank <= limit for rank in ranks)
        sys.stdout.write(f"hit@{limit}: {found}/{len(ranks)} = {found / len(ranks):.1%}\n")


def load_hits() -> dict[str, list[Hit]]:
    rows = (json.loads(line) for line in RETRIEVAL.read_text(encoding="utf-8").splitlines())
    return {row["id"]: [Hit(**hit) for hit in row["hits"]] for row in rows}


def ollama() -> None:
    """Ollama desechable con los pesos y los ajustes de producción."""
    remote.docker("rm", "-f", remote.OLLAMA, check=False)
    remote.docker(
        "run", "-d", "--name", remote.OLLAMA, "--gpus", "all",
        "-p", f"127.0.0.1:{remote.OLLAMA_PORT}:11434",
        "-v", "ragmur_ollama_eval:/root/.ollama",
        "-e", "OLLAMA_KEEP_ALIVE=30m", "-e", f"OLLAMA_CONTEXT_LENGTH={OLLAMA_CONTEXT}",
        "-e", "OLLAMA_NUM_PARALLEL=1", "-e", "OLLAMA_MAX_LOADED_MODELS=1",
        "ollama/ollama:0.40.14",
    )  # fmt: skip


async def run_generation(limit: int | None) -> None:
    from ragmur_answer.client.core import Chunk
    from ragmur_answer.core.config import LLMSettings
    from ragmur_answer.generation.generator import generate, strip_citations

    settings = LLMSettings(
        llm_model=MODEL,
        llm_api_base=OLLAMA_URL,
        llm_max_tokens=MAX_TOKENS,
        llm_think=False,
        llm_timeout_seconds=180,
    )
    questions = load_questions()
    hits = load_hits()
    calls = schedule(questions, missing_sample(questions, hits))
    done = set()
    if ANSWERS.is_file():
        for line in ANSWERS.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            done.add((row["kind"], row["id"], row["arm"]))
    pending = [c for c in calls if (c[0], c[1].id, c[2]) not in done][:limit]
    logger.warning("%d llamadas pendientes de %d", len(pending), len(calls))
    with ANSWERS.open("a", encoding="utf-8") as out:
        for number, (kind, question, arm) in enumerate(pending, start=1):
            pool = (
                hits[question.id]
                if kind == "answerable"
                else without_gold(question, hits[question.id])
            )
            chunks = [
                Chunk(hit.chunk_id, hit.docid, hit.docid, {}, hit.text, 0.0) for hit in pool[:arm]
            ]
            started = time.perf_counter()
            result = await generate(
                question.text, chunks, settings=settings, max_context_chars=CONTEXT_CHARS
            )
            seconds = time.perf_counter() - started
            if len(result.used) != len(chunks):
                raise SystemExit(f"solo cupieron {len(result.used)} de {len(chunks)} fragmentos")
            # Ollama recorta en silencio un prompt que no cabe: el brazo mediría otra cosa.
            if result.completion.prompt_tokens + MAX_TOKENS > OLLAMA_CONTEXT:
                raise SystemExit(f"prompt de {result.completion.prompt_tokens} tokens: no cabe")
            text = result.text
            row = {
                "kind": kind,
                "id": question.id,
                "arm": arm,
                "abstained": text is None,
                "correct": kind == "answerable"
                and text is not None
                and has_gold(strip_citations(text), question.gold),
                "gold_rank": gold_rank(question, pool),
                "seconds": round(seconds, 3),
                "prompt_tokens": result.completion.prompt_tokens,
                "completion_tokens": result.completion.completion_tokens,
                "answer": text,
            }
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            if number % 100 == 0:
                logger.warning("%d/%d llamadas", number, len(pending))


def report() -> None:
    lines = ANSWERS.read_text(encoding="utf-8").splitlines()
    summary = summarize(json.loads(line) for line in lines)
    RESULTS.mkdir(parents=True, exist_ok=True)
    text = json.dumps(summary, indent=2, ensure_ascii=False) + "\n"
    (RESULTS / "summary.json").write_text(text, encoding="utf-8")
    sys.stdout.write(text)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.topk")
    parser.add_argument(
        "command",
        choices=[
            "prepare", "up", "index", "status", "serve", "tunnel",
            "retrieve", "ollama", "generate", "report", "down",
        ],
    )  # fmt: skip
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s")
    setattr(remote, "OUT_DIR", DATA)  # noqa: B010 - `index` lee su carpeta de este global
    commands: dict[str, Callable[[], None]] = {
        "prepare": prepare,
        "up": remote.up,
        "index": remote.index,
        "status": remote.status,
        "serve": remote.serve,
        "tunnel": remote.tunnel,
        "retrieve": retrieve,
        "ollama": ollama,
        "generate": lambda: asyncio.run(run_generation(args.limit)),
        "report": report,
        "down": lambda: remote.down(purge=True),
    }
    commands[args.command]()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
