"""Compara modelos de lenguaje como redactores del servicio `answer`.

Reglas, fijadas antes de ejecutar ningún modelo (2026-12-07):

- Preguntas de la mitad `dev` de XQuAD-es (la reserva sellada no se lee) con los 5
  fragmentos que devolvió nuestra búsqueda (caché de `eval.reader.prepare`).
- Cada modelo recibe exactamente lo que enviaría `answer`: su `generate`, su prompt,
  temperatura 0 y el mismo límite de salida.
- Dos tipos de caso. `answerable`: algún fragmento contiene la respuesta humana.
  `missing`: se quitan todos los fragmentos que la contienen y lo correcto es NO_INFO.
- La nota la calcula este programa. `correct` exige que las palabras de una respuesta
  humana aparezcan en la respuesta (sin las marcas de cita). `cited_right` exige que
  algún fragmento citado contenga la respuesta humana.

Límites: una respuesta correcta dicha con otras palabras cuenta como fallo, y un
fragmento `missing` podría contener la respuesta con otra forma. Afectan igual a todos.

Ejemplo:
    uv run python -m eval.answer_compare --label qwen4b \\
        --model ollama_chat/qwen3.5:4b --api-base http://127.0.0.1:11434 --think off
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import os
import random
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from eval.reader import xquad
from eval.reader.gitstate import is_dirty_tree
from eval.reader.run import CachedCase, read_cache_cases
from eval.reader.scoring import contains_span, normalize_es, proportion
from ragmur_answer.client.core import Chunk
from ragmur_answer.core.config import LLMSettings
from ragmur_answer.generation.generator import generate, strip_citations
from ragmur_answer.generation.prompt import SYSTEM_PROMPT
from ragmur_answer.llm.provider import LLMError, LLMRateLimited

logger = logging.getLogger(__name__)

SEED: Final[int] = 20261207
MAX_TOKENS: Final[int] = 1024
CONTEXT_CHARS: Final[int] = 12000
DEFAULT_CACHE: Final[Path] = Path("eval/results/reader/per_query/retrieval-f32e8ee3980ba2ac.jsonl")
DEFAULT_OUT: Final[Path] = Path("eval/results/answer-compare-2026-12-07")
# Tras tantos fallos seguidos (cupo agotado, servidor caído) se para y queda parcial.
MAX_CONSECUTIVE_ERRORS: Final[int] = 5
RATE_LIMIT_TRIES: Final[int] = 4


@dataclass(frozen=True)
class Case:
    """Una pregunta con sus fragmentos y las respuestas humanas."""

    case_id: str
    kind: str
    question: str
    golds: tuple[str, ...]
    fragments: tuple[str, ...]


def _has_gold(text: str, golds: Sequence[str]) -> bool:
    haystack = normalize_es(text)
    return any(contains_span(haystack, normalize_es(gold)) for gold in golds)


def build_cases(
    cached: Sequence[CachedCase], golds: dict[str, list[str]], *, seed: int
) -> list[Case]:
    """Casos `answerable` y `missing` en un orden mezclado y reproducible.

    El orden mezclado hace que una ejecución cortada por cupo siga teniendo de los dos.
    Un identificador sin entrada en `golds` (fuera de `dev`) se descarta.
    """
    cases: list[Case] = []
    for item in cached:
        answers = golds.get(item.case_id)
        if not answers:
            continue
        texts = tuple(fragment.text for fragment in item.fragments)
        without = tuple(text for text in texts if not _has_gold(text, answers))
        if len(without) < len(texts):
            cases.append(Case(item.case_id, "answerable", item.question, tuple(answers), texts))
        if without:
            cases.append(Case(item.case_id, "missing", item.question, tuple(answers), without))
    random.Random(seed).shuffle(cases)
    return cases


def score(case: Case, answer: str | None, cited: Sequence[str]) -> dict[str, bool]:
    """Nota de una respuesta. `answer` es `None` si `answer` se abstuvo."""
    return {
        "abstained": answer is None,
        "correct": answer is not None and _has_gold(strip_citations(answer), case.golds),
        "cited_right": any(_has_gold(text, case.golds) for text in cited),
        "cited": bool(cited),
    }


def summarize(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Tasas con intervalo de Wilson por tipo de caso, errores y latencia."""
    done = [r for r in records if not r["error"]]
    summary: dict[str, Any] = {"errors": len(records) - len(done)}
    for kind, names in (
        ("answerable", ("correct", "cited_right", "abstained")),
        ("missing", ("abstained",)),
    ):
        group = [r for r in done if r["kind"] == kind]
        summary[kind] = {
            name: proportion(sum(bool(r[name]) for r in group), len(group)) for name in names
        }
    latencies = sorted(r["latency_ms"] for r in done)
    summary["latency_ms"] = (
        {
            "p50": statistics.median(latencies),
            "p95": latencies[min(len(latencies) - 1, int(0.95 * len(latencies)))],
        }
        if latencies
        else None
    )
    return summary


async def run_case(case: Case, settings: LLMSettings) -> dict[str, Any]:
    """Una llamada por el camino de `answer`, con espera ante el límite de cupo."""
    chunks = [
        Chunk(f"f{i}", "d", "x.txt", {"type": "page", "start": 1, "end": 1}, text, 0.0)
        for i, text in enumerate(case.fragments)
    ]
    record: dict[str, Any] = {"case_id": case.case_id, "kind": case.kind, "error": None}
    for attempt in range(1, RATE_LIMIT_TRIES + 1):
        try:
            result = await generate(
                case.question, chunks, settings=settings, max_context_chars=CONTEXT_CHARS
            )
        except LLMRateLimited as exc:
            if attempt == RATE_LIMIT_TRIES:
                return record | {"error": type(exc).__name__}
            await asyncio.sleep(min(exc.retry_after or 30.0, 90.0))
        except LLMError as exc:
            return record | {"error": type(exc).__name__}
        else:
            raw = result.completion.text.strip()
            return record | {
                "raw": raw,
                "empty": not raw,
                "latency_ms": result.completion.latency_ms,
                "completion_tokens": result.completion.completion_tokens,
                **score(case, result.text, [chunk.text for chunk in result.cited]),
            }
    raise AssertionError("unreachable")


def read_records(path: Path) -> list[dict[str, Any]]:
    """Registros ya guardados sin error, para reanudar sin repetir llamadas."""
    if not path.is_file():
        return []
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return [record for record in records if not record["error"]]


def write_records(path: Path, records: Sequence[dict[str, Any]], mode: str) -> None:
    """Escribe registros en JSONL; `mode` es `w` para reescribir o `a` para añadir."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open(mode, encoding="utf-8") as stream:
        stream.writelines(json.dumps(record, ensure_ascii=False) + "\n" for record in records)


async def run_model(
    cases: Sequence[Case], settings: LLMSettings, path: Path, delay: float
) -> tuple[list[dict[str, Any]], bool]:
    """Ejecuta los casos pendientes y devuelve registros y si se cortó antes."""
    records = read_records(path)
    done = {(r["case_id"], r["kind"]) for r in records}
    failures = 0
    write_records(path, records, "w")
    for case in cases:
        if (case.case_id, case.kind) in done:
            continue
        record = await run_case(case, settings)
        records.append(record)
        write_records(path, [record], "a")
        failures = failures + 1 if record["error"] else 0
        if failures >= MAX_CONSECUTIVE_ERRORS:
            return records, True
        if len(records) % 20 == 0:
            logger.warning("%d/%d casos", len(records), len(cases))
        await asyncio.sleep(delay)
    return records, False


def main() -> None:
    """Mide un modelo y escribe su resumen."""
    parser = argparse.ArgumentParser(description="Compara un LLM como redactor de `answer`")
    parser.add_argument("--label", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--api-base")
    parser.add_argument("--api-key-env", help="nombre de la variable con la clave")
    parser.add_argument("--think", choices=["default", "off"], default="default")
    parser.add_argument("--delay", type=float, default=0.0)
    parser.add_argument("--limit", type=int, help="solo para la prueba previa")
    parser.add_argument("--hardware", required=True)
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s")
    if args.limit is None and is_dirty_tree():
        raise SystemExit("Hay cambios sin commitear en `src` o `eval`")
    data = xquad.load_dataset(xquad.default_dataset_path())
    golds = {case.case_id: list(case.answers) for case in xquad.list_cases(data, "dev")}
    cases = build_cases(read_cache_cases(args.cache), golds, seed=SEED)[: args.limit]
    # `_env_file=None`: la clave del `.env` local nunca viaja a otro proveedor.
    settings = LLMSettings(
        _env_file=None,
        llm_model=args.model,
        llm_api_base=args.api_base,
        llm_api_key=os.environ[args.api_key_env] if args.api_key_env else None,
        llm_think=False if args.think == "off" else None,
        llm_max_tokens=MAX_TOKENS,
        llm_timeout_seconds=180,
    )
    records, aborted = asyncio.run(
        run_model(cases, settings, args.out / "per_query" / f"{args.label}.jsonl", args.delay)
    )
    summary = {
        "label": args.label,
        "model": args.model,
        "think": args.think,
        "max_tokens": MAX_TOKENS,
        "hardware": args.hardware,
        "cache_sha256": hashlib.sha256(args.cache.read_bytes()).hexdigest(),
        "prompt_sha256": hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest(),
        "seed": SEED,
        "planned_cases": len(cases),
        "aborted": aborted,
        "empty_outputs": sum(bool(r.get("empty")) for r in records),
        **summarize(records),
    }
    if args.limit is None:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / f"{args.label}.json").write_text(
            json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    logger.warning(json.dumps(summary, ensure_ascii=False))
    for record in records[: args.limit or 0]:
        logger.warning("%s %s %r", record["kind"], record["error"], record.get("raw", "")[:200])


if __name__ == "__main__":
    main()
