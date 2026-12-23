"""Examen grande con los documentos de Tymur: tres tipos de pregunta y puertas separadas.

Tipos: `para` (un dato, con otras palabras), `multi` (datos de varios documentos) y
`absent` (los documentos no lo dicen: lo correcto es no contestar).

Pasos:

1. `show`: cuántas preguntas hay y la huella del fichero. No usa la GPU.
2. `run`: pregunta a Ragmur por el proxy de la pantalla, en solo lectura.
3. `export`: junta las respuestas de una o varias ejecuciones, barajadas y sin decir de qué
   redactor son, para que las juzgue un modelo que no escribió la pregunta.
4. `score`: une las notas y compara con las puertas escritas antes de la primera respuesta.

Las preguntas, las respuestas y las notas son datos personales: viven en
`~/.local/share/ragmur/big-exam/`. A Git solo van cifras. El lado `reserve` se guarda para
confirmar un arreglo y pide `--open-reserve`.

Uso:
    uv run python -m eval.big_exam show
    uv run python -m eval.big_exam run --label gemma4
    uv run python -m eval.big_exam export RUN [RUN]
    uv run python -m eval.big_exam score RUN [RUN]
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import random
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal

import httpx
from deploy.upload_folder import send

from eval import live_exam
from eval.own_exam import UI_HEADERS, UI_PORT, private_write
from eval.phase1.topk import mcnemar_p
from eval.reader.gitstate import is_dirty_tree
from eval.reader.scoring import contains_span, normalize_es
from ragmur_mcp.tunnel import SshTunnel

logger = logging.getLogger(__name__)

PRIVATE_DIR: Final[Path] = Path.home() / ".local" / "share" / "ragmur" / "big-exam"
QUESTIONS_FILE: Final[Path] = PRIVATE_DIR / "questions.jsonl"
RESULTS_DIR: Final[Path] = Path("eval/results/big")
SEED: Final[int] = 20261223
RESAMPLES: Final[int] = 2_000

Kind = Literal["para", "multi", "absent"]
Side = Literal["main", "reserve"]
Row = dict[str, Any]


@dataclass(frozen=True)
class Fact:
    """Un dato que la respuesta debe dar, con sus otras formas correctas."""

    answer: str
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class Case:
    """Una pregunta, los datos obligatorios y los documentos de donde salen."""

    case_id: str
    kind: Kind
    side: Side
    question: str
    facts: tuple[Fact, ...]
    docs: tuple[str, ...]
    author: str


def load_cases(path: Path, side: Side) -> list[Case]:
    """Preguntas de un lado. El otro lado no se devuelve nunca por accidente."""
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return [
        Case(
            case_id=record["id"],
            kind=record["type"],
            side=record["side"],
            question=record["question"],
            facts=tuple(
                Fact(fact["answer"], tuple(fact["aliases"])) for fact in record.get("facts", [])
            ),
            docs=tuple(record["docs"]),
            author=record["author"],
        )
        for record in records
        if record["side"] == side
    ]


def states_all(case: Case, answer: str) -> bool:
    """Nota del programa: la respuesta trae todos los datos obligatorios, tal cual."""
    text = normalize_es(live_exam.CITATION_MARK.sub(" ", answer))
    return bool(case.facts) and all(
        any(contains_span(text, normalize_es(form)) for form in (fact.answer, *fact.aliases))
        for fact in case.facts
    )


def was_warned(body: dict[str, Any]) -> bool:
    """Si la pantalla avisa de que la respuesta puede no tener base."""
    claims = (body.get("verification") or {}).get("claims") or []
    return (
        body.get("weak_evidence") is True
        or body.get("doubtful") is True
        or any(claim.get("verdict") != "supported" for claim in claims)
    )


def make_row(case: Case, hits: list[str], body: dict[str, Any], seconds: float) -> Row:
    """Fila de un caso. `hits` son los documentos que trajo la búsqueda."""
    answer = body.get("answer")
    answered = isinstance(answer, str) and bool(answer.strip())
    return {
        "case_id": case.case_id,
        "kind": case.kind,
        "docs": list(case.docs),
        "docs_found": len(set(case.docs) & set(hits)),
        "answered": answered,
        "answer": answer if answered else None,
        "warned": answered and was_warned(body),
        "program_right": answered and states_all(case, str(answer)),
        "seconds": round(seconds, 2),
    }


async def ask(http: httpx.AsyncClient, base: str, case: Case) -> Row:
    """Pasa un caso por la búsqueda y por la respuesta. Un fallo HTTP queda como error."""
    query = {
        "query": case.question,
        "top_k": live_exam.TOP_K,
        "candidates": live_exam.CANDIDATES,
        "rerank": True,
    }
    search = await send(http, "POST", f"{base}/v1/search", json=query)
    started = time.perf_counter()
    reply = await send(http, "POST", f"{base}/v1/answer", json={"query": case.question})
    seconds = time.perf_counter() - started
    if search.status_code != 200 or reply.status_code != 200:
        logger.warning("%s: HTTP %d %d", case.case_id, search.status_code, reply.status_code)
        return {"case_id": case.case_id, "kind": case.kind, "docs": list(case.docs), "error": True}
    hits = [str(hit["filename"]) for hit in search.json()["results"]]
    return make_row(case, hits, reply.json(), seconds)


def blind_items(
    cases: Sequence[Case], runs: dict[str, list[Row]], seed: int = SEED
) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    """Respuestas para el juez, barajadas, y la clave que dice de qué ejecución es cada una.

    Dos ejecuciones con la misma respuesta comparten nota: se juzga una vez.
    """
    by_id = {case.case_id: case for case in cases}
    owners: dict[tuple[str, str], list[str]] = defaultdict(list)
    for run, rows in runs.items():
        for row in rows:
            if row.get("answer"):
                text = live_exam.CITATION_MARK.sub("", row["answer"]).strip()
                owners[(row["case_id"], text)].append(run)
    pairs = sorted(owners)
    random.Random(seed).shuffle(pairs)
    items, key = [], {}
    for number, (case_id, text) in enumerate(pairs):
        case = by_id[case_id]
        items.append(
            {
                "id": str(number),
                "author": case.author,
                "question": case.question,
                "must_state": [[fact.answer, *fact.aliases] for fact in case.facts],
                "answer": text,
            }
        )
        key[str(number)] = [case_id, *owners[(case_id, text)]]
    return items, key


def final_grade(row: Row, verdict: str | None) -> str:
    """Nota final: `good`, `partial`, `false`, `refused` o `unscored`.

    En `absent`, no contestar es lo bueno, y también contestar que el dato no está: el juez
    marca esa respuesta como `correct`. En el resto, no contestar es `refused`.
    """
    if row.get("error"):
        return "unscored"
    if not row["answered"]:
        return "good" if row["kind"] == "absent" else "refused"
    grades = {"correct": "good", "partial": "partial", "incorrect": "false"}
    return grades.get(verdict or "", "unscored")


def interval(
    rows: Sequence[Row], test: Callable[[Row], bool], resamples: int = RESAMPLES
) -> dict[str, Any]:
    """Porcentaje con intervalo del 95 %, remuestreando documentos y no preguntas.

    Varias preguntas del mismo documento fallan juntas: contarlas como independientes
    daría un intervalo demasiado estrecho.
    """
    if not rows:
        return {"hits": 0, "total": 0, "percent": None, "low": None, "high": None}
    groups: dict[str, list[bool]] = defaultdict(list)
    for row in rows:
        groups[row["docs"][0]].append(test(row))
    counts = [(sum(values), len(values)) for values in groups.values()]
    rng = random.Random(SEED)
    rates = []
    for _ in range(resamples):
        drawn = rng.choices(counts, k=len(counts))
        rates.append(100 * sum(hit for hit, _ in drawn) / sum(size for _, size in drawn))
    rates.sort()
    hits = sum(hit for hit, _ in counts)
    return {
        "hits": hits,
        "total": len(rows),
        "percent": round(100 * hits / len(rows), 1),
        "low": round(rates[int(0.025 * resamples)], 1),
        "high": round(rates[int(0.975 * resamples) - 1], 1),
    }


def is_silent_false(row: Row) -> bool:
    """Lo peor que puede hacer Ragmur: dar algo falso sin avisar."""
    return row["grade"] == "false" and not row["warned"]


def summarize(rows: Sequence[Row]) -> dict[str, Any]:
    """Cifras por tipo. `rows` ya lleva `grade`; lo no puntuado se cuenta aparte."""
    scored = [row for row in rows if row["grade"] != "unscored"]
    summary: dict[str, Any] = {"unscored": len(rows) - len(scored)}
    for kind in ("para", "multi"):
        mine = [row for row in scored if row["kind"] == kind]
        summary[kind] = {
            "good": interval(mine, lambda row: row["grade"] == "good"),
            "partial": interval(mine, lambda row: row["grade"] == "partial"),
            "refused": interval(mine, lambda row: row["grade"] == "refused"),
            "silent_false": interval(mine, is_silent_false),
            "program_right": interval(mine, lambda row: row["program_right"]),
            "all_docs_found": interval(mine, lambda row: row["docs_found"] == len(row["docs"])),
        }
    absent = [row for row in scored if row["kind"] == "absent"]
    summary["absent"] = {
        "good": interval(absent, lambda row: row["grade"] == "good"),
        "silent_false": interval(absent, is_silent_false),
    }
    summary["all_silent_false"] = interval(scored, is_silent_false)
    return summary


# Puertas para dejar de afinar, escritas el 2026-12-23, antes de la primera respuesta.
# (nombre, dónde está la cifra, mínimo o máximo, valor en %)
GATES: Final[tuple[tuple[str, tuple[str, str], Literal["min", "max"], float], ...]] = (
    ("para: aciertos", ("para", "good"), "min", 85.0),
    ("para: se niega teniendo la respuesta", ("para", "refused"), "max", 10.0),
    ("para: falso sin aviso", ("para", "silent_false"), "max", 5.0),
    ("absent: falso sin aviso", ("absent", "silent_false"), "max", 10.0),
)


def check_gates(summary: dict[str, Any]) -> dict[str, bool]:
    """Si cada puerta pasa. Sin preguntas de ese tipo, la puerta no pasa."""
    result = {}
    for name, (kind, measure), side, limit in GATES:
        percent = summary[kind][measure]["percent"]
        result[name] = percent is not None and (
            percent >= limit if side == "min" else percent <= limit
        )
    return result


def compare(before: Sequence[Row], after: Sequence[Row]) -> dict[str, dict[str, float]]:
    """Dos redactores caso a caso: aciertos en `para` y falsos sin aviso en todo.

    Solo cuentan los casos puntuados en las dos ejecuciones.
    """
    old = {row["case_id"]: row for row in before if row["grade"] != "unscored"}
    pairs = [
        (old[row["case_id"]], row)
        for row in after
        if row["grade"] != "unscored" and row["case_id"] in old
    ]

    def paired(test: Callable[[Row], bool], chosen: list[tuple[Row, Row]]) -> dict[str, float]:
        only_after = sum(1 for one, two in chosen if test(two) and not test(one))
        only_before = sum(1 for one, two in chosen if test(one) and not test(two))
        return {
            "cases": len(chosen),
            "only_before": only_before,
            "only_after": only_after,
            "p": round(mcnemar_p(only_after, only_before), 4),
        }

    para = [pair for pair in pairs if pair[1]["kind"] == "para"]
    return {
        "para_good": paired(lambda row: row["grade"] == "good", para),
        "silent_false": paired(is_silent_false, pairs),
    }


def fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_rows(run: str) -> list[Row]:
    text = (PRIVATE_DIR / "runs" / run / "rows.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def show(_: argparse.Namespace) -> int:
    for side in ("main", "reserve"):
        cases = load_cases(QUESTIONS_FILE, side)
        documents = {document for case in cases for document in case.docs}
        kinds = dict(Counter(case.kind for case in cases))
        logger.info("%s: %d questions, %d documents, %s", side, len(cases), len(documents), kinds)
    logger.info("sha256 %s", fingerprint(QUESTIONS_FILE))
    return 0


async def ask_all(cases: Sequence[Case], host: str) -> list[Row]:
    tunnel = SshTunnel(host, UI_PORT, 15.0)
    rows: list[Row] = []
    try:
        base = await tunnel.url()
        timeout = live_exam.REQUEST_TIMEOUT_SECONDS
        async with httpx.AsyncClient(timeout=timeout, headers=UI_HEADERS) as http:
            for number, case in enumerate(cases, 1):
                rows.append(await ask(http, base, case))
                if number % 20 == 0 or number == len(cases):
                    logger.info("asked %d of %d", number, len(cases))
    finally:
        await tunnel.close()
    return rows


def run_exam(args: argparse.Namespace) -> int:
    if is_dirty_tree():
        raise SystemExit("Uncommitted changes in src or eval: commit them first")
    side: Side = "reserve" if args.open_reserve else "main"
    cases = load_cases(QUESTIONS_FILE, side)
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H%MZ")
    rows = asyncio.run(ask_all(cases, args.host))
    folder = PRIVATE_DIR / "runs" / stamp
    private_write(folder / "rows.jsonl", [json.dumps(row, ensure_ascii=False) for row in rows])
    meta = {
        "run": stamp,
        "label": args.label,
        "side": side,
        "commit": live_exam.git_commit(),
        "questions_sha256": fingerprint(QUESTIONS_FILE),
        "deployment": live_exam.deployment_settings(args.host),
    }
    private_write(folder / "meta.json", [json.dumps(meta, ensure_ascii=False)])
    logger.info("run %s saved: %d rows", stamp, len(rows))
    return 0


def read_meta(run: str) -> dict[str, Any]:
    text = (PRIVATE_DIR / "runs" / run / "meta.json").read_text(encoding="utf-8")
    meta: dict[str, Any] = json.loads(text)
    if meta["questions_sha256"] != fingerprint(QUESTIONS_FILE):
        raise SystemExit(f"run {run} used other questions: do not mix them")
    return meta


def export(args: argparse.Namespace) -> int:
    sides = {read_meta(run)["side"] for run in args.runs}
    if len(sides) != 1:
        raise SystemExit("all the runs must be of the same side")
    cases = load_cases(QUESTIONS_FILE, sides.pop())
    items, key = blind_items(cases, {run: read_rows(run) for run in args.runs})
    folder = PRIVATE_DIR / "judge"
    private_write(folder / "items.jsonl", [json.dumps(i, ensure_ascii=False) for i in items])
    private_write(folder / "key.json", [json.dumps(key)])
    logger.info("%d answers to judge in %s", len(items), folder / "items.jsonl")
    return 0


def score(args: argparse.Namespace) -> int:
    folder = PRIVATE_DIR / "judge"
    key = json.loads((folder / "key.json").read_text(encoding="utf-8"))
    given = json.loads((folder / "verdicts.json").read_text(encoding="utf-8"))
    verdicts = {
        (run, case_id): given[number]
        for number, (case_id, *runs) in key.items()
        for run in runs
        if number in given
    }
    graded: dict[str, list[Row]] = {}
    for run in args.runs:
        meta = read_meta(run)
        rows = graded[run] = [
            {**row, "grade": final_grade(row, verdicts.get((run, row["case_id"])))}
            for row in read_rows(run)
        ]
        summary = summarize(rows)
        gates = check_gates(summary)
        target = RESULTS_DIR / run / "summary.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        record = {**meta, "summary": summary, "gates": gates}
        target.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        logger.info("%s %s", run, meta["label"])
        for name, (kind, measure), side, limit in GATES:
            cell = summary[kind][measure]
            logger.info(
                "  %s %s: %s %% (%s a %s), %s %s",
                "PASA " if gates[name] else "FALLA",
                name,
                cell["percent"],
                cell["low"],
                cell["high"],
                side,
                limit,
            )
    if len(args.runs) == 2:
        first, second = args.runs
        result = compare(graded[first], graded[second])
        target = RESULTS_DIR / second / "compare.json"
        target.write_text(json.dumps({"before": first, **result}, indent=2) + "\n", "utf-8")
        logger.info("%s frente a %s: %s", second, first, result)
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("show", help="count the questions")
    asking = commands.add_parser("run", help="ask Ragmur every question")
    asking.add_argument("--label", required=True)
    asking.add_argument("--host", default="skynet")
    asking.add_argument(
        "--open-reserve", action="store_true", help="use the reserve, only to confirm a fix"
    )
    for name in ("export", "score"):
        commands.add_parser(name).add_argument("runs", nargs="+")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    handlers = {"show": show, "run": run_exam, "export": export, "score": score}
    raise SystemExit(handlers[args.command](args))


if __name__ == "__main__":
    main()
