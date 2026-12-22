"""Examen con tus documentos: preguntas escritas por un LLM sobre el tenant `tymur` (ciclo I).

Pasos:

1. `generate`: un LLM en la nube (el «escritor») lee cada documento de origen y escribe
   preguntas con su respuesta. Un programa solo guarda una pregunta si su respuesta aparece
   tal cual en el documento. Se saltan los documentos con direcciones de red (D2).
2. `run`: cada pregunta pasa por la búsqueda y por la respuesta de Ragmur, a través del
   proxy de la pantalla (solo lectura). Puntúan el programa y un juez LLM.

Reglas (regla 2 y DECISIONS.md §3.98):

- El escritor, el juez y el redactor de Ragmur son tres modelos distintos.
- Las preguntas y las respuestas de Ragmur son datos personales: se guardan en
  `~/.local/share/ragmur/own-exam/`, fuera de Git. A Git solo van cifras.
- Límite conocido: el escritor copia las palabras del documento, así que estas preguntas
  son más fáciles que las tuyas de verdad.

Uso:
    uv run python -m eval.own_exam generate --writer gpt-oss-20b
    uv run python -m eval.own_exam run --judge gemini-flash --label "qué he cambiado"
    uv run python -m eval.own_exam regrade 2026-12-21T2058Z --judge gemini-flash
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from eval import judge as judges
from eval import live_exam
from eval.live_exam import ExamCase, Half
from eval.reader.gitstate import is_dirty_tree
from eval.reader.scoring import contains_span, normalize_es
from ragmur_answer.core.config import LLMSettings
from ragmur_answer.llm import provider
from ragmur_mcp.tunnel import SshTunnel

logger = logging.getLogger(__name__)

PRIVATE_DIR: Final[Path] = Path.home() / ".local" / "share" / "ragmur" / "own-exam"
SOURCES_FILE: Final[Path] = PRIVATE_DIR / "sources.json"
QUESTIONS_FILE: Final[Path] = PRIVATE_DIR / "questions.jsonl"
RESULTS_DIR: Final[Path] = Path("eval/results/own")
UI_PORT: Final[int] = 8200
UI_HEADERS: Final[dict[str, str]] = {"X-Ragmur-UI": "1"}
PER_DOCUMENT: Final[int] = 4
# Groq da 8.000 tokens por minuto: con 6.000 caracteres caben unas tres llamadas.
MAX_CHARS: Final[int] = 6_000
MAX_ANSWER_CHARS: Final[int] = 80
# `gpt-oss` razona antes de contestar: con 1.024 tokens se quedaba sin sitio para el JSON.
WRITER_MAX_TOKENS: Final[int] = 3072
IPV4: Final[re.Pattern[str]] = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
NETWORK_NAME: Final[re.Pattern[str]] = re.compile(
    r"\b(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b|\.ts\.net\b", re.IGNORECASE
)
# Direcciones que no dicen nada de tu red: la propia máquina y «todas las interfaces».
HARMLESS_IPV4: Final[tuple[str, ...]] = ("127.", "0.0.0.0")
CONTACT_DETAIL: Final[re.Pattern[str]] = re.compile(r"@|\+?\d[\d ]{7,}\d")
JSON_ARRAY: Final[re.Pattern[str]] = re.compile(r"\[.*\]", re.DOTALL)

WRITER_PROMPT: Final[str] = """\
You write exam questions about one personal document, to test a question-answering \
system that has this document among many others.

Write up to {count} questions in Spanish. Rules:
- Each question is a full question that starts with "¿" and ends with "?". A label or \
a title is not a question.
- Each question must be answerable from this document alone.
- Each question names its subject, so that it makes sense without the document. Never \
write "en este documento" or "el autor".
- The answer is a short phrase copied word for word from the document: 1 to 8 words.
- Prefer concrete facts: names, numbers, dates, tools, places, versions.
- Never ask about IP addresses, passwords, keys, e-mail addresses or phone numbers.

Reply with one JSON array and nothing else:
[{{"question": "...", "answer": "..."}}]"""


def has_network_details(text: str) -> bool:
    """Si el texto trae direcciones IP, MAC o nombres de Tailscale (decisión D2).

    `127.x` y `0.0.0.0` no cuentan: salen en cualquier README y no revelan la red.
    """
    if NETWORK_NAME.search(text):
        return True
    return any(not address.startswith(HARMLESS_IPV4) for address in IPV4.findall(text))


def half_of(filename: str) -> Half:
    """Mitad fija por documento: todas las preguntas de un documento van juntas."""
    digest = hashlib.sha256(filename.encode("utf-8")).digest()
    return "tune" if digest[0] % 2 == 0 else "check"


def parse_pairs(text: str) -> list[tuple[str, str]]:
    """Pares `(pregunta, respuesta)` de la salida del escritor. Lo ilegible se ignora."""
    match = JSON_ARRAY.search(text)
    if not match:
        return []
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    return [
        (str(item["question"]).strip(), str(item["answer"]).strip())
        for item in data
        if isinstance(item, dict) and "question" in item and "answer" in item
    ]


def keep_pair(document: str, question: str, answer: str) -> bool:
    """Un programa decide si la pregunta vale: respuesta literal, corta y sin contactos."""
    answer_norm = normalize_es(answer)
    return bool(
        question.endswith("?")
        and answer_norm
        and len(answer) <= MAX_ANSWER_CHARS
        and not CONTACT_DETAIL.search(answer)
        and contains_span(normalize_es(document), answer_norm)
        and not contains_span(normalize_es(question), answer_norm)
    )


async def write_for_document(
    filename: str, text: str, *, settings: LLMSettings, count: int = PER_DOCUMENT
) -> list[dict[str, Any]]:
    """Preguntas válidas de un documento. Un error del escritor da cero preguntas."""
    messages = [
        provider.ChatMessage("system", WRITER_PROMPT.format(count=count)),
        provider.ChatMessage("user", f"Document name: {filename}\n\n{text[:MAX_CHARS]}"),
    ]
    try:
        completion = await judges.complete_patiently(messages, settings=settings)
    except provider.LLMError as exc:
        logger.warning("writer failed on %s: %s", filename, type(exc).__name__)
        return []
    pairs = parse_pairs(completion.text)
    kept = [pair for pair in pairs if keep_pair(text, *pair)]
    logger.info("%s: %d questions written, %d kept", filename, len(pairs), len(kept))
    return [
        {
            "case_id": f"{filename}#{index}",
            "question": question,
            "answers": [answer],
            "filename": filename,
            "kind": "answerable",
            "half": half_of(filename),
        }
        for index, (question, answer) in enumerate(kept[:count])
    ]


async def generate(
    sources: dict[str, Path], *, settings: LLMSettings, concurrency: int = 1
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Preguntas de todos los documentos y el motivo de cada documento saltado."""
    skipped: dict[str, str] = {}
    texts: dict[str, str] = {}
    for filename, path in sorted(sources.items()):
        text = path.read_text(encoding="utf-8")
        if has_network_details(text):
            skipped[filename] = "network details"
        else:
            texts[filename] = text
    gate = asyncio.Semaphore(concurrency)

    async def one(filename: str) -> list[dict[str, Any]]:
        async with gate:
            return await write_for_document(filename, texts[filename], settings=settings)

    batches = await asyncio.gather(*(one(filename) for filename in texts))
    for filename, batch in zip(texts, batches, strict=True):
        if not batch:
            skipped[filename] = "no valid question"
    return [record for batch in batches for record in batch], skipped


def load_cases(path: Path) -> list[ExamCase]:
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return [
        ExamCase(
            case_id=record["case_id"],
            question=record["question"],
            answers=tuple(record["answers"]),
            filename=record["filename"],
            kind="answerable",
            half=record["half"],
        )
        for record in records
    ]


def private_write(path: Path, lines: Sequence[str]) -> None:
    """Escribe un fichero personal con permisos 600 en una carpeta 700."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    path.chmod(0o600)


async def run_generate(args: argparse.Namespace) -> int:
    if QUESTIONS_FILE.exists() and not (args.force or args.missing):
        raise SystemExit(f"{QUESTIONS_FILE} exists: pass --force or --missing")
    raw = json.loads(SOURCES_FILE.read_text(encoding="utf-8"))
    sources = {name: Path(path) for name, path in raw.items()}
    kept: list[dict[str, Any]] = []
    if args.missing and QUESTIONS_FILE.exists():
        # Solo los documentos que aún no tienen preguntas; las que hay se conservan.
        lines = QUESTIONS_FILE.read_text(encoding="utf-8").splitlines()
        kept = [json.loads(line) for line in lines]
        done = {record["filename"] for record in kept}
        sources = {name: path for name, path in sources.items() if name not in done}
    writer = judges.JUDGES[args.writer]
    settings = judges.judge_settings(writer).model_copy(
        update={"llm_max_tokens": WRITER_MAX_TOKENS}
    )
    records, skipped = await generate(sources, settings=settings)
    for record in records:
        record["writer"] = writer.model
    records = kept + records
    private_write(QUESTIONS_FILE, [json.dumps(r, ensure_ascii=False) for r in records])
    halves = Counter(record["half"] for record in records)
    logger.info("%d questions from %d documents: %s", len(records), len(sources), dict(halves))
    logger.info("skipped: %s", dict(Counter(skipped.values())))
    return 0


async def run_exam(args: argparse.Namespace) -> int:
    cases = load_cases(QUESTIONS_FILE)
    writer = json.loads(QUESTIONS_FILE.read_text(encoding="utf-8").splitlines()[0])["writer"]
    chosen = judges.JUDGES[args.judge] if args.judge else None
    if chosen is not None and chosen.model == writer:
        raise SystemExit("the judge must not be the model that wrote the questions")
    if chosen is not None:
        judges.judge_settings(chosen)  # falla pronto si falta la clave
    if is_dirty_tree() and not args.allow_dirty:
        raise SystemExit("Uncommitted changes in src or eval: commit them or pass --allow-dirty")
    tunnel = SshTunnel(args.host, UI_PORT, 15.0)
    try:
        base = await tunnel.url()
        started = datetime.now(UTC)
        rows = await live_exam.examine(cases, base, base, UI_HEADERS)
    finally:
        await tunnel.close()
    stamp = started.strftime("%Y-%m-%dT%H%MZ")
    records_path = PRIVATE_DIR / "runs" / stamp / "cases.jsonl"
    private_write(
        records_path,
        [
            json.dumps({**asdict(case), **row}, ensure_ascii=False)
            for case, row in zip(cases, rows, strict=True)
        ],
    )
    summary = {
        "run": stamp,
        "commit": live_exam.git_commit(),
        "dirty": is_dirty_tree(),
        "label": args.label,
        "questions": {"writer": writer, "cases": dict(Counter(case.half for case in cases))},
        "search": {"top_k": live_exam.TOP_K, "candidates": live_exam.CANDIDATES, "rerank": True},
        "deployment": live_exam.deployment_settings(args.host),
        "judge": None,
        "halves": live_exam.summarize(rows),
        "note": "Tenant tymur through the UI proxy. Text stays in ~/.local/share/ragmur/own-exam.",
    }
    folder = RESULTS_DIR / stamp
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if chosen is not None:
        # Las filas ya están guardadas: si el juez se queda sin cupo, no se pierde nada.
        summary = await live_exam.regrade(
            records_path, folder / "summary.json", chosen, has_network_details
        )
        records_path.chmod(0o600)
    before = live_exam.previous_summary(RESULTS_DIR, folder)
    for line in live_exam.report_lines(summary, before, absent=False):
        logger.info("%s", line)
    logger.info("Summary: %s", folder / "summary.json")
    return 0


async def run_regrade(args: argparse.Namespace) -> int:
    """Juzga después una ejecución guardada, por ejemplo cuando vuelve el cupo del juez."""
    chosen = judges.JUDGES[args.judge]
    records_path = PRIVATE_DIR / "runs" / args.run / "cases.jsonl"
    writer = json.loads(QUESTIONS_FILE.read_text(encoding="utf-8").splitlines()[0])["writer"]
    if chosen.model == writer:
        raise SystemExit("the judge must not be the model that wrote the questions")
    summary_path = RESULTS_DIR / args.run / "summary.json"
    # Una respuesta puede citar un fragmento con datos de tu red: esa no sale (D2).
    summary = await live_exam.regrade(records_path, summary_path, chosen, has_network_details)
    records_path.chmod(0o600)
    for line in live_exam.report_lines(summary, None, absent=False):
        logger.info("%s", line)
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    write = commands.add_parser("generate", help="write the questions with an LLM")
    write.add_argument("--writer", choices=sorted(judges.JUDGES), required=True)
    write.add_argument("--force", action="store_true", help="replace the existing questions")
    write.add_argument(
        "--missing", action="store_true", help="only write for documents without questions"
    )
    ask = commands.add_parser("run", help="ask Ragmur and grade the answers")
    ask.add_argument("--judge", choices=sorted(judges.JUDGES))
    ask.add_argument("--host", default="skynet")
    ask.add_argument("--label", default="")
    ask.add_argument("--allow-dirty", action="store_true")
    later = commands.add_parser("regrade", help="judge a saved run")
    later.add_argument("run", help="run stamp, e.g. 2026-12-21T2058Z")
    later.add_argument("--judge", choices=sorted(judges.JUDGES), required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    handlers = {"generate": run_generate, "run": run_exam, "regrade": run_regrade}
    handler = handlers[args.command]
    raise SystemExit(asyncio.run(handler(args)))


if __name__ == "__main__":
    main()
