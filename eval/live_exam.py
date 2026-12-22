"""Examen vivo: mide el Ragmur desplegado con preguntas de respuesta conocida.

Qué hace, desde el portátil y contra Skynet:

1. Sube al tenant `test` los párrafos de XQuAD-es `dev` (un `.txt` por párrafo), salvo
   los de unos artículos que se dejan fuera a propósito. La reserva sellada no se abre.
   Añade párrafos de relleno de MIRACL-es (Wikipedia en español) agrupados en unos pocos
   ficheros, para que encontrar el párrafo correcto no sea trivial.
2. Para cada caso llama a `POST /v1/search` de `core` (¿el párrafo correcto sale entre
   los 5 primeros?) y a `POST /v1/answer` de `answer` (¿la respuesta es correcta?).
3. Puntúa con un programa y guarda un resumen por ejecución.

Reglas (AGENTS.md regla 2, DECISIONS.md §3.41, §3.97 y §3.98):

- La respuesta correcta sale del dataset: respuestas humanas de XQuAD-es. La nota del
  programa exige que una respuesta humana aparezca en la respuesta (texto normalizado,
  con límites de palabra). Una respuesta correcta dicha con otras palabras cuenta como
  fallo: el error es el mismo en todas las ejecuciones.
- Con `--judge`, un LLM en la nube (`eval/judge.py`) también pone nota a cada respuesta
  dada a una pregunta con respuesta. Las dos notas se guardan lado a lado.
- Las preguntas de los artículos que no se suben no tienen respuesta en el tenant: lo
  correcto es abstenerse. Se descartan las que tienen su respuesta humana escrita en
  algún párrafo subido (otro artículo puede tratar el mismo tema). Aun así, una
  respuesta ahí no prueba un invento: puede salir de un párrafo parecido.
- Los artículos se reparten en dos mitades. `tune` sirve para decidir un cambio; `check`
  confirma que el cambio no se ajustó solo a `tune`. Se publican por separado.
- Las cifras de búsqueda (fase 1) y de respuesta (fase 2, con LLM) se dan por separado.

Uso:
    uv run python -m eval.live_exam --plan            # qué se subiría y preguntaría
    uv run python -m eval.live_exam                   # sube lo que falte y examina
    uv run python -m eval.live_exam --judge gpt-oss   # y además pone nota un juez LLM
"""

from __future__ import annotations

import argparse
import asyncio
import itertools
import json
import logging
import random
import re
import statistics
import subprocess
import tempfile
import time
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal

import httpx
from deploy.upload_folder import Report, run, send

from eval import judge as judges
from eval.external.loaders import Passage, iter_miracl_corpus
from eval.reader import xquad
from eval.reader.gitstate import is_dirty_tree
from eval.reader.scoring import contains_span, normalize_es, proportion
from ragmur_answer.core.config import LLMSettings
from ragmur_mcp.tunnel import Endpoint, FixedEndpoint, SshTunnel

logger = logging.getLogger(__name__)

SEED: Final[int] = 20261221
ABSENT_ARTICLES: Final[int] = 8
ANSWERABLE_PER_HALF: Final[int] = 100
ABSENT_PER_HALF: Final[int] = 50
DISTRACTORS: Final[int] = 5000
DISTRACTOR_FILES: Final[int] = 100
# Se leen los primeros pasajes del corpus y se elige al azar entre ellos: leer los 21
# ficheros tardaría minutos y no cambia lo que se mide.
DISTRACTOR_POOL: Final[int] = 200_000
DISTRACTOR_CHARS: Final[tuple[int, int]] = (200, 1500)
TOP_K: Final[int] = 5
CANDIDATES: Final[int] = 100
CORE_PORT: Final[int] = 8000
ANSWER_PORT: Final[int] = 8100
INDEX_WAIT_SECONDS: Final[float] = 1800.0
REQUEST_TIMEOUT_SECONDS: Final[float] = 300.0
KEY_FILE: Final[Path] = Path.home() / ".config" / "ragmur" / "test.key"
# Ajustes del despliegue que se apuntan en cada resumen. Solo nombres sin secretos:
# nunca se lee el entorno entero (tiene la contraseña de la base de datos).
DEPLOY_SETTINGS: Final[dict[str, tuple[str, ...]]] = {
    "ragmur_deploy-answer-1": (
        "LLM_MODEL",
        "LLM_THINK",
        "LLM_VERIFIER_MODEL",
        "LLM_FALLBACK_MODEL",
        "ANSWER_TOP_K",
        "ANSWER_SEARCH_CANDIDATES",
        "ANSWER_CONTEXT_CHARS",
        "ANSWER_VERIFIER",
        "ANSWER_UNSUPPORTED_POLICY",
        "ANSWER_WEAK_EVIDENCE_SCORE",
        "ANSWER_DOUBT_MODEL",
        "ANSWER_DOUBT_SIGNAL",
        "ANSWER_REFUSAL_DETECTOR",
    ),
    "ragmur_deploy-api-1": (
        "EMBEDDING_MODEL",
        "RERANKER_MODEL",
        "CHUNK_SIZE",
        "CHUNK_OVERLAP",
        "NLI_MODEL",
        "NLI_DTYPE",
        "NLI_EN_MODEL",
        "VERIFY_SUPPORTED_THRESHOLD",
        "VERIFY_WEAK_THRESHOLD",
        "VERIFY_CONTRADICTION_THRESHOLD",
    ),
}
MARK: Final[str] = "@@setting "
RESULTS_DIR: Final[Path] = Path("eval/results/live")
CITATION_MARK: Final[re.Pattern[str]] = re.compile(r"\[\d+\]")

Kind = Literal["answerable", "absent"]
Half = Literal["tune", "check"]


@dataclass(frozen=True)
class ExamCase:
    """Una pregunta del examen y lo que se espera de ella."""

    case_id: str
    question: str
    answers: tuple[str, ...]
    filename: str
    kind: Kind
    half: Half


@dataclass(frozen=True)
class ExamPlan:
    """Lo que se sube al tenant y las preguntas posibles."""

    documents: dict[str, str]
    cases: list[ExamCase]


def doc_filename(article: str, paragraph_index: int) -> str:
    """Nombre del `.txt` de un párrafo: legible, único y sin caracteres raros."""
    slug = re.sub(r"[^A-Za-z0-9]+", "-", article).strip("-")
    return f"xquad-es__{slug}__{paragraph_index:02d}.txt"


def distractor_documents(
    passages: Iterable[Passage],
    count: int = DISTRACTORS,
    files: int = DISTRACTOR_FILES,
    seed: int = SEED,
) -> dict[str, str]:
    """Párrafos de relleno agrupados en `files` ficheros.

    Juntos, se suben en unas pocas peticiones: el límite es de 60 por minuto y clave.
    """
    shortest, longest = DISTRACTOR_CHARS
    pool = [passage for passage in passages if shortest <= len(passage.text) <= longest]
    if count > len(pool):
        raise ValueError(f"only {len(pool)} distractor passages, asked for {count}")
    chosen = random.Random(f"{seed}:distractors").sample(pool, count)
    return {
        f"miracl-es__relleno__{index:03d}.txt": "\n\n".join(
            f"{passage.title}. {passage.text}" for passage in chosen[index::files]
        )
        for index in range(min(files, count))
    }


def plan_exam(
    data: dict[str, Any],
    seed: int = SEED,
    absent_articles: int = ABSENT_ARTICLES,
    dev_size: int = xquad.DEV_ARTICLES,
    distractors: dict[str, str] | None = None,
) -> ExamPlan:
    """Reparte los artículos `dev` en subidos y ausentes, y cada grupo en `tune` y `check`.

    Una pregunta de un artículo ausente se descarta si su respuesta aparece en cualquier
    fichero subido, también en los de relleno.
    """
    dev_cases = xquad.list_cases(data, "dev", dev_size=dev_size)
    titles = sorted({case.article for case in dev_cases})
    if absent_articles < 2 or absent_articles > len(titles) - 2:
        raise ValueError("absent_articles must leave at least two articles on each side")
    random.Random(seed).shuffle(titles)
    absent = titles[:absent_articles]
    present = titles[absent_articles:]
    half: dict[str, Half] = {}
    for group in (absent, present):
        for position, title in enumerate(group):
            half[title] = "tune" if position % 2 == 0 else "check"
    present_set = set(present)
    documents: dict[str, str] = {}
    for article in data.get("data", []):
        if article["title"] not in present_set:
            continue
        for index, paragraph in enumerate(article["paragraphs"]):
            documents[doc_filename(article["title"], index)] = paragraph["context"]
    documents |= distractors or {}
    # Un solo texto con separadores: buscar en él da lo mismo que en cada fichero.
    uploaded = " | ".join(normalize_es(text) for text in documents.values())

    def answered_somewhere(answers: tuple[str, ...]) -> bool:
        return any(contains_span(uploaded, normalize_es(answer)) for answer in answers)

    cases = [
        ExamCase(
            case_id=case.case_id,
            question=case.question,
            answers=case.answers,
            filename=doc_filename(case.article, case.paragraph_index),
            kind="answerable" if case.article in present_set else "absent",
            half=half[case.article],
        )
        for case in dev_cases
        if case.article in present_set or not answered_somewhere(case.answers)
    ]
    return ExamPlan(documents=documents, cases=cases)


def pick_cases(
    cases: Iterable[ExamCase], answerable: int, absent: int, seed: int = SEED
) -> list[ExamCase]:
    """Elige, en cada mitad, `answerable` preguntas con respuesta y `absent` sin ella."""
    chosen: list[ExamCase] = []
    ordered = sorted(cases, key=lambda case: case.case_id)
    for half in ("tune", "check"):
        for kind, size in (("answerable", answerable), ("absent", absent)):
            pool = [case for case in ordered if case.half == half and case.kind == kind]
            if size > len(pool):
                raise ValueError(f"only {len(pool)} {kind} cases in {half}, asked for {size}")
            chosen.extend(random.Random(f"{seed}:{half}:{kind}").sample(pool, size))
    return chosen


def score_case(
    case: ExamCase,
    hit_filenames: list[str],
    body: dict[str, Any],
    seconds: float,
    top_score: float | None = None,
    gold_in_hits: bool | None = None,
) -> dict[str, Any]:
    """Puntúa un caso con lo que devolvieron `/v1/search` y `/v1/answer`.

    Guarda también cada señal de duda por separado y la mejor nota del reordenador,
    para estudiar el aviso sin repetir el examen.
    """
    answer = body.get("answer")
    answered = isinstance(answer, str) and bool(answer.strip())
    cited = [str(item.get("filename")) for item in body.get("citations") or []]
    claims = (body.get("verification") or {}).get("claims") or []
    verdicts = Counter(str(claim.get("verdict")) for claim in claims)
    warned = (
        body.get("weak_evidence") is True
        or body.get("doubtful") is True
        or any(verdict != "supported" for verdict in verdicts)
    )
    row: dict[str, Any] = {
        "case_id": case.case_id,
        "kind": case.kind,
        "half": case.half,
        "search_hit": case.filename in hit_filenames,
        "gold_in_hits": gold_in_hits,
        "hits": hit_filenames,
        "answered": answered,
        "warned": warned,
        "weak_evidence": body.get("weak_evidence"),
        "doubtful": body.get("doubtful"),
        "top_score": top_score,
        "verdicts": dict(verdicts),
        "seconds": round(seconds, 2),
    }
    if case.kind == "absent":
        row["outcome"] = "answered" if answered else "abstained"
        return row
    if not answered:
        row["outcome"] = "abstained"
        return row
    row["answer"] = str(answer)
    text = normalize_es(CITATION_MARK.sub(" ", str(answer)))
    correct = any(contains_span(text, normalize_es(gold)) for gold in case.answers)
    cited_right = case.filename in cited
    row["outcome"] = ("right" if cited_right else "right_uncited") if correct else "wrong"
    return row


def _rate(rows: list[dict[str, Any]], test: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    return proportion(sum(1 for row in rows if test(row)), len(rows))


def _outcome_is(wanted: str) -> Callable[[dict[str, Any]], bool]:
    return lambda row: row["outcome"] == wanted


def judge_summary(answerable: list[dict[str, Any]]) -> dict[str, Any]:
    """Notas del juez sobre los casos con respuesta, y dónde no coincide con el programa.

    El juez solo lee las respuestas que el programa da por malas: en I02 dio por buenas
    todas las que el programa daba por buenas (85/85 y 81/81). Una de esas cuenta como
    `correct` si no se juzgó, y una abstención como `incorrect`.
    """
    program_right = ("right", "right_uncited")

    def verdict(row: dict[str, Any]) -> str:
        if row["outcome"] == "abstained":
            return "incorrect"
        if "judge" in row:
            return str(row["judge"])
        return "correct" if row["outcome"] in program_right else "error"

    return {
        "correct": _rate(answerable, lambda row: verdict(row) == "correct"),
        "partial": _rate(answerable, lambda row: verdict(row) == "partial"),
        "incorrect": _rate(answerable, lambda row: verdict(row) == "incorrect"),
        "unscored": _rate(answerable, lambda row: verdict(row) in ("invalid", "error")),
        "program_wrong_judge_correct": sum(
            1 for row in answerable if row["outcome"] == "wrong" and verdict(row) == "correct"
        ),
        "program_right_judge_incorrect": sum(
            1
            for row in answerable
            if row["outcome"] in program_right and verdict(row) == "incorrect"
        ),
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Resumen por mitad: búsqueda (fase 1) y respuesta (fase 2) por separado."""
    summary: dict[str, Any] = {}
    for half in ("tune", "check"):
        mine = [row for row in rows if row["half"] == half and row["outcome"] != "error"]
        answerable = [row for row in mine if row["kind"] == "answerable"]
        absent = [row for row in mine if row["kind"] == "absent"]
        right = [row for row in answerable if row["outcome"] in ("right", "right_uncited")]
        wrong = [row for row in answerable if row["outcome"] == "wrong"]
        seconds = [row["seconds"] for row in mine]
        summary[half] = {
            "search_hit_at_5": _rate(answerable, lambda row: row["search_hit"]),
            "gold_in_top_5": _rate(answerable, lambda row: row.get("gold_in_hits") is True),
            "answer": {
                outcome: _rate(answerable, _outcome_is(outcome))
                for outcome in ("right", "right_uncited", "wrong", "abstained")
            },
            "abstained_when_absent": _rate(absent, lambda row: row["outcome"] == "abstained"),
            "warned_when_right": _rate(right, lambda row: row["warned"]),
            "warned_when_wrong": _rate(wrong, lambda row: row["warned"]),
            "seconds_p50": statistics.median(seconds) if seconds else None,
            "errors": sum(1 for row in rows if row["half"] == half and row["outcome"] == "error"),
        }
        if any("judge" in row for row in answerable):
            summary[half]["judge"] = judge_summary(answerable)
    return summary


async def ask_case(
    http: httpx.AsyncClient, core: str, answer: str, case: ExamCase
) -> dict[str, Any]:
    """Pregunta un caso a la búsqueda y a la respuesta, y lo puntúa."""
    search = await send(
        http,
        "POST",
        f"{core}/v1/search",
        json={"query": case.question, "top_k": TOP_K, "candidates": CANDIDATES, "rerank": True},
    )
    if search.status_code != 200:
        return _error(case, "search", search.status_code)
    results = search.json()["results"]
    hits = [str(hit["filename"]) for hit in results]
    top_score = float(results[0]["score"]) if results else None
    # La respuesta puede estar en otro documento que diga lo mismo: se mira el texto.
    texts = [normalize_es(str(hit.get("text", ""))) for hit in results]
    golds = [normalize_es(gold) for gold in case.answers]
    gold_in_hits = any(contains_span(text, gold) for text in texts for gold in golds)
    started = time.perf_counter()
    reply = await send(http, "POST", f"{answer}/v1/answer", json={"query": case.question})
    seconds = time.perf_counter() - started
    if reply.status_code != 200:
        return _error(case, "answer", reply.status_code)
    return score_case(case, hits, reply.json(), seconds, top_score, gold_in_hits)


def _error(case: ExamCase, stage: str, status: int) -> dict[str, Any]:
    logger.warning("%s failed for %s: HTTP %d", stage, case.case_id, status)
    return {
        "case_id": case.case_id,
        "kind": case.kind,
        "half": case.half,
        "outcome": "error",
        "error": f"{stage} {status}",
    }


async def upload_corpus(documents: dict[str, str], core: Endpoint, key: str) -> Report:
    """Sube los párrafos que falten en el tenant; los que ya están no se repiten."""
    with tempfile.TemporaryDirectory(prefix="ragmur-live-") as folder:
        for name, text in documents.items():
            (Path(folder) / name).write_text(text, encoding="utf-8")
        return await run(Path(folder), core, INDEX_WAIT_SECONDS, headers={"X-API-Key": key})


async def examine(
    cases: list[ExamCase], core: str, answer: str, headers: dict[str, str]
) -> list[dict[str, Any]]:
    """Pregunta los casos uno a uno: el límite es por minuto y la GPU es una.

    `headers` lleva la clave del tenant, o la cabecera del proxy de la pantalla.
    """
    rows: list[dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS, headers=headers) as http:
        for number, case in enumerate(cases, 1):
            rows.append(await ask_case(http, core, answer, case))
            if number % 10 == 0 or number == len(cases):
                logger.info("asked %d of %d", number, len(cases))
    return rows


async def judge_records(
    records: list[dict[str, Any]],
    settings: LLMSettings,
    withhold: Callable[[str], bool] | None = None,
) -> list[dict[str, Any]]:
    """Añade la nota del juez a cada respuesta que el programa da por mala.

    Cada registro lleva el caso y su fila, como `per_query/cases.jsonl`. Una respuesta
    que `withhold` marca no sale hacia el juez: queda sin nota, como `skipped: private`.
    """
    wrong = [
        index
        for index, record in enumerate(records)
        if record["kind"] == "answerable" and record["outcome"] == "wrong" and "answer" in record
    ]
    held = [index for index in wrong if withhold is not None and withhold(records[index]["answer"])]
    picked = [index for index in wrong if index not in held]
    items = [
        (
            records[index]["question"],
            tuple(records[index]["answers"]),
            CITATION_MARK.sub("", records[index]["answer"]).strip(),
        )
        for index in picked
    ]
    grades = await judges.grade_many(items, settings=settings)
    judged = [dict(record) for record in records]
    for index, grade in zip(picked, grades, strict=True):
        judged[index] |= {"judge": grade.verdict, "judge_reason": grade.reason}
    for index in held:
        judged[index] |= {"judge": "error", "judge_reason": "skipped: private"}
    logger.info("judged %d answers", len(grades))
    return judged


def write_records(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as out:
        for record in records:
            out.write(json.dumps(record, ensure_ascii=False) + "\n")


async def regrade(
    records_path: Path,
    summary_path: Path,
    judge: judges.Judge,
    withhold: Callable[[str], bool] | None = None,
) -> dict[str, Any]:
    """Juzga una ejecución ya guardada y reescribe sus filas y su resumen.

    Va aparte del examen: si el juez se queda sin cupo, las respuestas ya están a salvo.
    """
    settings = judges.judge_settings(judge)
    records = await judge_records(read_records(records_path), settings, withhold)
    write_records(records_path, records)
    return update_summary(summary_path, judge, records)


def read_records(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def update_summary(
    path: Path, judge: judges.Judge, records: list[dict[str, Any]]
) -> dict[str, Any]:
    """Pone en el resumen el juez y las cifras recalculadas con sus notas."""
    summary: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    summary["judge"] = asdict(judge)
    summary["halves"] = summarize(records)
    path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def read_key(path: Path) -> str:
    """Lee la clave del tenant `test` sin mostrarla nunca."""
    if not path.is_file():
        raise SystemExit(f"Missing key file {path}: see docs/examen-vivo.md")
    key = path.read_text(encoding="utf-8").strip()
    if not key.startswith("rgm_"):
        raise SystemExit(f"{path} does not hold a Ragmur key")
    return key


def settings_command(settings: dict[str, tuple[str, ...]]) -> str:
    """Una orden de `cmd` (Skynet es Windows) que imprime cada ajuste tras su marca."""
    parts = []
    for container, names in settings.items():
        for name in names:
            parts.append(f"echo {MARK}{container} {name}")
            parts.append(f"docker exec {container} printenv {name}")
    return " & ".join(parts)


def parse_settings(output: str) -> dict[str, dict[str, str]]:
    """Lee la salida de `settings_command`. Un ajuste sin valor queda como `(default)`."""
    found: dict[str, dict[str, str]] = {}
    current: tuple[str, str] | None = None
    for raw in output.splitlines():
        line = raw.strip()
        if line.startswith(MARK):
            container, name = line[len(MARK) :].split(" ", 1)
            found.setdefault(container, {})[name] = "(default)"
            current = (container, name)
        elif line and current is not None:
            found[current[0]][current[1]] = line
            current = None
    return found


def deployment_settings(host: str) -> dict[str, dict[str, str]]:
    """Lo que estaba desplegado al examinar. Si SSH falla, el examen sigue sin ello."""
    try:
        done = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", host, settings_command(DEPLOY_SETTINGS)],
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("could not read the deployment settings: %s", exc)
        return {}
    return parse_settings(done.stdout)


def git_commit() -> str:
    done = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=False
    )
    return done.stdout.strip() or "unknown"


def previous_summary(results: Path, current: Path) -> dict[str, Any] | None:
    """El resumen de la ejecución anterior, para ver si algo cambió."""
    runs = sorted(path for path in results.glob("*/summary.json") if path.parent != current)
    if not runs:
        return None
    data: dict[str, Any] = json.loads(runs[-1].read_text(encoding="utf-8"))
    return data


def report_lines(
    summary: dict[str, Any], before: dict[str, Any] | None, absent: bool = True
) -> list[str]:
    """Tabla corta para la terminal, con la diferencia frente a la ejecución anterior.

    Sin `absent`, se omite la fila de preguntas sin respuesta (el examen no las tiene).
    """

    def cell(half: str, path: tuple[str, ...]) -> str:
        node: Any = summary["halves"][half]
        old: Any = before["halves"][half] if before else None
        for key in path:
            node = node[key]
            old = old.get(key) if isinstance(old, dict) else None
        text = f"{node['rate']:.0%} ({node['successes']}/{node['total']})"
        if isinstance(old, dict) and "rate" in old:
            text += f" {node['rate'] - old['rate']:+.0%}"
        return text

    rows = [
        ("Búsqueda: párrafo correcto en el top 5", ("search_hit_at_5",)),
        ("Búsqueda: respuesta en algún fragmento del top 5", ("gold_in_top_5",)),
        ("Respuesta correcta y bien citada", ("answer", "right")),
        ("Respuesta correcta, cita de otro párrafo", ("answer", "right_uncited")),
        ("Respuesta incorrecta", ("answer", "wrong")),
        ("Se abstiene teniendo la respuesta", ("answer", "abstained")),
        ("Se abstiene cuando no hay respuesta", ("abstained_when_absent",)),
        ("Avisa de duda cuando acierta", ("warned_when_right",)),
        ("Avisa de duda cuando falla", ("warned_when_wrong",)),
    ]
    if not absent:
        rows = [row for row in rows if row[1] != ("abstained_when_absent",)]
    if "judge" in summary["halves"]["tune"]:
        rows += [
            ("Juez: respuesta correcta", ("judge", "correct")),
            ("Juez: respuesta a medias", ("judge", "partial")),
        ]
    lines = [f"{'':42} {'tune':>22} {'check':>22}"]
    for label, path in rows:
        lines.append(f"{label:42} {cell('tune', path):>22} {cell('check', path):>22}")
    return lines


async def main_async(args: argparse.Namespace) -> int:
    chosen = judges.JUDGES[args.judge] if args.judge else None
    if args.regrade is not None:
        if chosen is None:
            raise SystemExit("--regrade needs --judge")
        folder = args.regrade
        summary = await regrade(
            folder / "per_query" / "cases.jsonl", folder / "summary.json", chosen
        )
        for line in report_lines(summary, None):
            logger.info("%s", line)
        return 0
    data = xquad.load_dataset(xquad.default_dataset_path())
    distractors = (
        distractor_documents(
            itertools.islice(iter_miracl_corpus(), DISTRACTOR_POOL), args.distractors
        )
        if args.distractors
        else None
    )
    plan = plan_exam(data, distractors=distractors)
    cases = pick_cases(plan.cases, args.answerable, args.absent)
    if args.plan:
        kinds = Counter((case.half, case.kind) for case in cases)
        logger.info("%d documents to keep in the test tenant", len(plan.documents))
        logger.info("cases: %s", dict(sorted(kinds.items())))
        return 0
    if chosen is not None:
        # La clave se comprueba antes de examinar: sin ella, el juez fallaría al final.
        judges.judge_settings(chosen)
    if is_dirty_tree() and not args.allow_dirty:
        raise SystemExit("Uncommitted changes in src or eval: commit them or pass --allow-dirty")
    key = read_key(args.key_file)
    core_tunnel = SshTunnel(args.host, CORE_PORT, 15.0)
    answer_tunnel = SshTunnel(args.host, ANSWER_PORT, 15.0)
    try:
        core = await core_tunnel.url()
        # `run` cierra el endpoint que recibe: se le da uno fijo para que el túnel siga.
        report = await upload_corpus(plan.documents, FixedEndpoint(core), key)
        if report.rejected or report.failed:
            logger.warning("rejected %s, failed %s", report.rejected, report.failed)
        started = datetime.now(UTC)
        rows = await examine(cases, core, await answer_tunnel.url(), {"X-API-Key": key})
    finally:
        await core_tunnel.close()
        await answer_tunnel.close()
    stamp = started.strftime("%Y-%m-%dT%H%MZ")
    folder = RESULTS_DIR / stamp
    (folder / "per_query").mkdir(parents=True, exist_ok=True)
    summary = {
        "run": stamp,
        "commit": git_commit(),
        "dirty": is_dirty_tree(),
        "label": args.label,
        "dataset": {"name": "XQuAD-es dev", "license": xquad.DATASET_LICENSE},
        "distractors": {
            "name": "MIRACL-es corpus",
            "passages": args.distractors,
            "files": len(distractors or {}),
        },
        "seed": SEED,
        "cases": dict(Counter(f"{case.half}/{case.kind}" for case in cases)),
        "search": {"top_k": TOP_K, "candidates": CANDIDATES, "rerank": True},
        "deployment": deployment_settings(args.host),
        "judge": None,
        "halves": summarize(rows),
        "note": "Search is phase 1 (no LLM). Answer figures include the LLM of the deployment.",
    }
    (folder / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    records_path = folder / "per_query" / "cases.jsonl"
    write_records(
        records_path, [{**asdict(case), **row} for case, row in zip(cases, rows, strict=True)]
    )
    if chosen is not None:
        summary = await regrade(records_path, folder / "summary.json", chosen)
    for line in report_lines(summary, previous_summary(RESULTS_DIR, folder)):
        logger.info("%s", line)
    logger.info("Summary: %s", folder / "summary.json")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--plan", action="store_true", help="show the plan and stop")
    parser.add_argument(
        "--answerable", type=int, default=ANSWERABLE_PER_HALF, help="answerable cases per half"
    )
    parser.add_argument(
        "--absent", type=int, default=ABSENT_PER_HALF, help="unanswerable cases per half"
    )
    parser.add_argument(
        "--distractors", type=int, default=DISTRACTORS, help="MIRACL-es filler passages; 0 = none"
    )
    parser.add_argument("--host", default="skynet", help="SSH host of the deployment")
    parser.add_argument("--key-file", type=Path, default=KEY_FILE)
    parser.add_argument("--label", default="", help="free note, e.g. what changed")
    parser.add_argument("--allow-dirty", action="store_true")
    parser.add_argument(
        "--judge", choices=sorted(judges.JUDGES), help="also grade answers with this LLM judge"
    )
    parser.add_argument(
        "--regrade", type=Path, help="only judge the saved run in this folder (needs --judge)"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    raise SystemExit(asyncio.run(main_async(args)))


if __name__ == "__main__":
    main()
