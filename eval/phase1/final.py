"""Marcador antes/después del ciclo F: MLQA y NoMIRACL, en español e inglés.

La búsqueda se hace una vez por idioma y se guarda, así que dos sistemas que solo
difieren en el redactor o en el aviso reciben exactamente los mismos fragmentos.
Exámenes y métricas: `TASKS.md`, «Ciclo F», F.2.

Órdenes: ``prepare``, ``up``, ``index``, ``status``, ``serve``, ``tunnel``, ``retrieve``,
``rank``, ``down``, ``ollama``, ``generate``.
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import json
import logging
import random
import sys
import time
import urllib.request
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

import httpx

from eval.external.messirve import REPO_ROOT
from eval.phase1 import nomiracl, topk
from eval.phase1 import router_remote as remote

logger = logging.getLogger(__name__)

BENCH: Final = Path.home() / ".local/share/ragmur/external-benchmarks"
DATA: Final = REPO_ROOT / "eval" / ".datasets" / "final"
LANGS: Final = ("es", "en")
SAMPLE: Final = 1500
SEED: Final = 20261217
TOP_K: Final = 5
CANDIDATES: Final = 30
DECOYS: Final = 50
# `4b-r` son las respuestas del 4b con la regla de fuentes en conflicto, que se midió y se
# retiró (`DECISIONS.md` §3.81). El prompt ya no la trae: no se pueden regenerar.
WRITERS: Final = {
    "4b": "ollama_chat/qwen3.5:4b",
    "4b-r": "ollama_chat/qwen3.5:4b",
    "9b": "ollama_chat/qwen3.5:9b",
    # El 4b con la línea «Answer in English.» en las preguntas en inglés (`language-plan.md`).
    "4b-l": "ollama_chat/qwen3.5:4b",
}
SETS: Final = ("mlqa", "dev", "test")


def read_mlqa(
    payload: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, tuple[str, str]]]:
    """Preguntas con sus respuestas humanas, y párrafos ``docid -> (título, texto)``."""
    questions: list[dict[str, Any]] = []
    passages: dict[str, tuple[str, str]] = {}
    for article in payload["data"]:
        for paragraph in article["paragraphs"]:
            context = str(paragraph["context"])
            docid = "mlqa:" + topk.context_docid(context).removeprefix("sqac:")
            passages[docid] = (str(article.get("title", "")), context)
            for qa in paragraph["qas"]:
                golds = [str(a["text"]) for a in qa["answers"] if str(a["text"]).strip()]
                if golds:
                    questions.append(
                        {
                            "id": str(qa["id"]),
                            "question": str(qa["question"]),
                            "golds": golds,
                            "docid": docid,
                        }
                    )
    return questions, passages


def sample(questions: Sequence[Mapping[str, Any]], size: int) -> list[Mapping[str, Any]]:
    """Muestra con semilla que no depende del orden del fichero."""
    ordered = sorted(questions, key=lambda q: str(q["id"]))
    random.Random(SEED).shuffle(ordered)
    return ordered[:size]


def folder(lang: str) -> Path:
    return DATA / lang


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def prepare(lang: str) -> None:
    out = folder(lang)
    out.mkdir(parents=True, exist_ok=True)
    source = BENCH / f"mlqa_{lang}"
    passages: dict[str, tuple[str, str]] = {}
    questions: list[dict[str, Any]] = []
    for split in ("dev", "test"):
        found, texts = read_mlqa(json.loads((source / f"{split}.json").read_text("utf-8")))
        passages |= texts
        if split == "test":
            questions = found
    chosen = sample(questions, SAMPLE)
    (out / "questions.json").write_text(json.dumps(chosen, ensure_ascii=False), "utf-8")
    decoys = sorted(random.Random(SEED).sample(sorted(passages), DECOYS))
    (out / "decoys.json").write_text(json.dumps(decoys), "utf-8")
    total = len(passages)
    with gzip.open(out / "passages.jsonl.gz", "wt", encoding="utf-8") as target:
        for docid, (title, text) in passages.items():
            target.write(json.dumps({"docid": docid, "title": title, "text": text}) + "\n")
        with gzip.open(
            BENCH / f"nomiracl_{lang}" / "corpus.jsonl.gz", "rt", encoding="utf-8"
        ) as stream:
            # El corpus de NoMIRACL repite algún id, y el índice exige ids únicos.
            seen: set[str] = set()
            for row in map(json.loads, stream):
                if row["docid"] in seen:
                    continue
                seen.add(row["docid"])
                line = {"docid": "wiki:" + row["docid"], "title": row["title"], "text": row["text"]}
                target.write(json.dumps(line) + "\n")
                total += 1
    sys.stdout.write(f"{lang}: {len(chosen)} preguntas, {total} párrafos en el índice\n")


def index(lang: str) -> None:
    setattr(remote, "OUT_DIR", folder(lang))  # noqa: B010 - `index` lee su carpeta de este global
    remote.index()


def wait_http(url: str, what: str) -> None:
    for _ in range(90):
        try:
            urllib.request.urlopen(url, timeout=3)
            return
        except OSError:
            time.sleep(2)
    raise SystemExit(f"{what} no contesta")


def retrieve(lang: str) -> None:
    questions = json.loads((folder(lang) / "questions.json").read_text("utf-8"))
    target = folder(lang) / "retrieval.jsonl"
    done = {row["id"] for row in read_jsonl(target)}
    wait_http(f"http://127.0.0.1:{remote.SEARCH_PORT}/health", "el buscador")
    with httpx.Client(timeout=120) as client, target.open("a", encoding="utf-8") as out:
        for number, question in enumerate(questions, start=1):
            if question["id"] in done:
                continue
            response = client.post(
                topk.SEARCH_URL,
                json={"query": question["question"], "top_k": TOP_K, "candidates": CANDIDATES},
            )
            response.raise_for_status()
            data = response.json()
            if data["foreign"]:
                raise SystemExit("la búsqueda devolvió fragmentos de otro tenant o dueño")
            chunks = [{k: hit[k] for k in ("docid", "text", "score")} for hit in data["results"]]
            row = {"id": question["id"], "question": question["question"], "chunks": chunks}
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            if number % 300 == 0:
                logger.warning("buscadas %d de %d", number, len(questions))


def nomiracl_folder(lang: str) -> Path:
    return nomiracl.DATA if lang == "es" else REPO_ROOT / "eval" / ".datasets" / "nomiracl_en"


def rank(lang: str) -> None:
    """Trocea y reordena NoMIRACL `dev` y `test` con los modelos reales, si falta."""
    setattr(nomiracl, "SOURCE", BENCH / f"nomiracl_{lang}")  # noqa: B010
    setattr(nomiracl, "DATA", nomiracl_folder(lang))  # noqa: B010
    for split in ("dev", "test"):
        if nomiracl.path(split, "ranked.json").is_file():
            continue
        nomiracl.prepare(split)
        nomiracl.rank(split)


def cases(lang: str, which: str) -> list[dict[str, Any]]:
    """Casos de un conjunto: id, tipo, pregunta y fragmentos con nota del reordenador."""
    if which == "mlqa":
        rows = read_jsonl(folder(lang) / "retrieval.jsonl")
        return [{**row, "kind": "mlqa"} for row in rows]
    path = nomiracl_folder(lang) / f"{which}.ranked.json"
    ranked = json.loads(path.read_text(encoding="utf-8"))
    return [case for case in ranked if nomiracl.usable(case)]


def answers_path(lang: str, which: str, writer: str) -> Path:
    # Las respuestas del 4b en NoMIRACL-es ya existen, medidas en los ciclos U y §3.76.
    if lang == "es" and which != "mlqa" and writer == "4b":
        return nomiracl.DATA / f"{which}.base.answers.jsonl"
    return folder(lang) / f"answers.{which}.{writer}.jsonl"


def cited_indexes(text: str | None, size: int) -> list[int]:
    from ragmur_answer.generation.generator import cited_numbers

    return [] if text is None else [n - 1 for n in cited_numbers(text, size)]


async def generate_set(lang: str, which: str, writer: str) -> None:
    from ragmur_answer.client.core import Chunk
    from ragmur_answer.core.config import LLMSettings
    from ragmur_answer.generation.generator import generate

    settings = LLMSettings(
        llm_model=WRITERS[writer],
        llm_api_base=topk.OLLAMA_URL,
        llm_max_tokens=topk.MAX_TOKENS,
        llm_think=False,
        llm_timeout_seconds=300,
    )
    target = answers_path(lang, which, writer)
    done = {row["id"] for row in read_jsonl(target)}
    pending = [case for case in cases(lang, which) if case["id"] not in done]
    logger.warning("%s %s %s: %d llamadas pendientes", lang, which, writer, len(pending))
    with target.open("a", encoding="utf-8") as out:
        for number, case in enumerate(pending, start=1):
            chunks = [
                Chunk(str(i), "", "", {}, c["text"], 0.0) for i, c in enumerate(case["chunks"])
            ]
            started = time.perf_counter()
            result = await generate(
                case["question"], chunks, settings=settings, max_context_chars=topk.CONTEXT_CHARS
            )
            seconds = time.perf_counter() - started
            if len(result.used) != len(chunks):
                raise SystemExit(f"solo cupieron {len(result.used)} de {len(chunks)} fragmentos")
            if result.completion.prompt_tokens + topk.MAX_TOKENS > topk.OLLAMA_CONTEXT:
                raise SystemExit(f"prompt de {result.completion.prompt_tokens} tokens: no cabe")
            row = {
                "id": case["id"],
                "kind": case["kind"],
                "abstained": result.text is None,
                "cited_relevant": any(
                    case["chunks"][i].get("label") for i in cited_indexes(result.text, len(chunks))
                ),
                "seconds": round(seconds, 3),
                "answer": result.text,
            }
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            if number % 200 == 0:
                logger.warning("%d/%d llamadas", number, len(pending))


def ollama() -> None:
    remote.docker("stop", *remote.DEPLOY, check=False)
    remote.docker("network", "create", remote.NETWORK, check=False)
    topk.ollama()


def pairs(values: Iterable[str]) -> list[tuple[str, str]]:
    out = []
    for value in values:
        lang, _, which = value.partition(":")
        if lang not in LANGS or which not in SETS:
            raise SystemExit(f"conjunto desconocido: {value}")
        out.append((lang, which))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.final")
    parser.add_argument(
        "command",
        choices=[
            "prepare", "up", "index", "status", "serve", "restart", "tunnel",
            "retrieve", "rank", "down", "ollama", "generate",
        ],
    )  # fmt: skip
    parser.add_argument("--lang", choices=LANGS, default="es")
    parser.add_argument("--writer", choices=sorted(WRITERS), default="4b")
    parser.add_argument("--sets", nargs="*", default=[], help="p. ej. es:mlqa en:test")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s")

    def generate_all() -> None:
        wait_http(f"{topk.OLLAMA_URL}/api/tags", "Ollama")
        for lang, which in pairs(args.sets):
            asyncio.run(generate_set(lang, which, args.writer))

    commands: dict[str, Callable[[], None]] = {
        "prepare": lambda: prepare(args.lang),
        "up": remote.up,
        "index": lambda: index(args.lang),
        "status": remote.status,
        "serve": remote.serve,
        "restart": remote.restart,
        "tunnel": remote.tunnel,
        "retrieve": lambda: retrieve(args.lang),
        "rank": lambda: rank(args.lang),
        "down": lambda: remote.down(purge=True),
        "ollama": ollama,
        "generate": generate_all,
    }
    commands[args.command]()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
