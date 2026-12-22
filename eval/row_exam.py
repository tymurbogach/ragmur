"""Examen de filas: listas y tablas inventadas, cortadas con el troceador real (I12).

Mide si el redactor pega a una fila el dato de la fila anterior. Pasa cuando un fragmento
abre con la cola cortada de esa fila: el solape repite el final del fragmento anterior y
suele empezar a mitad de línea. Todo es inventado por programa, con semilla fija: sin LLM
para escribir preguntas y sin datos personales.

Brazos, un cambio cada uno frente a producción:

- `plain`: troceado y prompt de producción.
- `whole_lines`: la continuación empieza en un inicio de línea del solape (fase 1).
- `row_rule`: una regla más en el prompt sobre listas y tablas (fase 2).

    uv run python -m eval.row_exam generate --model g12b --arm plain
    uv run python -m eval.row_exam score

`generate` necesita el Ollama desechable y su túnel (`eval.phase1.topk.ollama`,
`eval.phase1.router_remote.tunnel`).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import random
import re
import tempfile
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from eval import own_replay, whole_lines
from ragmur.ingestion import chunker
from ragmur_answer.client.core import Chunk
from ragmur_answer.core.config import LLMSettings

logger = logging.getLogger(__name__)

SEED: Final[int] = 20261222
DOCUMENTS: Final[int] = 20
ROWS: Final[int] = 40
TOP_K: Final[int] = 5
# Orden de los vecinos del fragmento del caso, como suele devolverlos la búsqueda.
NEIGHBOURS: Final[tuple[int, ...]] = (0, 1, -1, 2, -2, 3, -3, 4, -4)
RESULTS_DIR: Final[Path] = Path("eval/results/row-exam")
ANSWERS_DIR: Final[Path] = RESULTS_DIR / "per_query"
ARMS: Final[tuple[str, ...]] = ("plain", "whole_lines", "row_rule")
FIELDS: Final[tuple[str, ...]] = ("requisito", "salario", "estado")
QUESTIONS: Final[dict[str, str]] = {
    "requisito": "¿Qué experiencia pide la oferta de {role} de {company}?",
    "salario": "¿Qué salario ofrece la oferta de {role} de {company}?",
    "estado": "¿En qué estado está la candidatura de {role} en {company}?",
}
COMPANIES: Final[tuple[str, ...]] = (
    "Arbolia", "Brezo", "Cumbre", "Duna", "Estela", "Faro", "Granito", "Helio", "Jara",
    "Lince", "Mirlo", "Nácar", "Olmo", "Pirita", "Roble", "Sauce", "Tilo", "Vela",
)  # fmt: skip
SUFFIXES: Final[tuple[str, ...]] = ("Sistemas", "Labs", "Digital", "Software", "Datos", "Redes")
ROLES: Final[tuple[str, ...]] = (
    "Desarrollador backend", "Técnico de sistemas", "Administrador Linux", "Desarrollador PHP",
    "Ingeniero de datos", "Técnico de soporte", "Desarrollador full-stack", "Ingeniero DevOps",
    "Analista QA", "Desarrollador Python", "Técnico de redes", "Programador Java",
)  # fmt: skip
PORTALS: Final[tuple[str, ...]] = ("portal-norte", "bolsa-sur", "tablon-este", "red-oeste")
CITIES: Final[tuple[str, ...]] = ("Alicante", "Elche", "Murcia", "Valencia", "remoto", "Lorca")
NOTES: Final[tuple[str, ...]] = (
    "", "", "formulario de tres pasos", "CV EN adjunto y carta corta", "pide portfolio y GitHub",
    "contacto del reclutador, sin carta", "oferta repetida en otro portal",
)  # fmt: skip
TECHS: Final[tuple[str, ...]] = (
    "Python", "Go", "Kotlin", "Docker", "Linux", "PHP", "Java", "SQL", "Rust", "Elixir",
    "Ruby", "Scala",
)  # fmt: skip
STATES: Final[tuple[str, ...]] = (
    "entrevista", "rechazada", "enviada", "prueba técnica", "oferta", "sin respuesta",
)  # fmt: skip
MONTHS: Final[tuple[str, ...]] = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
    "octubre", "noviembre", "diciembre",
)  # fmt: skip
COLUMNS: Final[tuple[str, ...]] = (
    "Fecha", "Portal", "Empresa", "Puesto", "Enlace", "Ciudad", "Nota", "Requisito", "Salario",
    "Estado",
)  # fmt: skip
# Palabras que no distinguen un valor de otro al puntuar.
STOPWORDS: Final[frozenset[str]] = frozenset({"de", "el", "la", "en", "y"})
# Palabras de más que puede meter el redactor dentro de un valor: «4 años de experiencia en Go».
SLACK: Final[int] = 2


@dataclass(frozen=True, slots=True)
class Row:
    """Una fila inventada: quién, qué puesto y los tres campos que se preguntan."""

    company: str
    role: str
    values: dict[str, str]
    line: str


@dataclass(frozen=True, slots=True)
class Document:
    filename: str
    text: str
    rows: list[Row]
    starts: list[int]


@dataclass(frozen=True, slots=True)
class Case:
    case_id: str
    filename: str
    field: str
    question: str
    gold: str
    previous: str
    others: list[str]
    row_start: int


def make_rows(rng: random.Random, table: bool) -> list[Row]:
    """`ROWS` filas con empresa y puesto únicos juntos y cada campo distinto en cada fila."""
    companies = rng.sample([f"{a} {b}" for a in COMPANIES for b in SUFFIXES], ROWS // 3 + 2)
    pairs = rng.sample([(c, r) for c in companies for r in ROLES], ROWS)
    needs = rng.sample([(y, t) for y in range(1, 7) for t in TECHS], ROWS)
    salaries = rng.sample(range(18_000, 42_000, 50), ROWS)
    states = rng.sample([(s, d, m) for s in STATES for d in range(1, 29) for m in MONTHS], ROWS)
    days = sorted(rng.sample(range(1, 365), ROWS))
    rows = []
    for index, (company, role) in enumerate(pairs):
        years, tech = needs[index]
        state, day, month = states[index]
        values = {
            "requisito": f"{years} {'año' if years == 1 else 'años'} de {tech}",
            "salario": f"{salaries[index]:,}".replace(",", ".") + " €",
            "estado": f"{state} el {day} de {month}",
        }
        moment = days[index]
        date = f"2030-{(moment - 1) // 31 % 12 + 1:02d}-{(moment - 1) % 28 + 1:02d}"
        link = f"https://empleo.example/o/{rng.getrandbits(32):08x}"
        note = rng.choice(NOTES)
        head = [date, rng.choice(PORTALS), company, role, link, rng.choice(CITIES)]
        if table:
            cells = [*head, note or "-", *values.values()]
            line = "| " + " | ".join(cells) + " |"
        else:
            tail = [f"{name}: {values[name]}" for name in FIELDS]
            line = "- " + " | ".join([*head, *([note] if note else []), *tail])
        rows.append(Row(company, role, values, line))
    return rows


def make_document(rng: random.Random, number: int) -> Document:
    """Un registro inventado: tabla con cabecera o lista con una línea de formato."""
    table = number % 2 == 0
    rows = make_rows(rng, table)
    if table:
        legend = "| " + " | ".join(COLUMNS) + " |\n" + "|---" * len(COLUMNS) + "|"
    else:
        legend = "Formato: " + " | ".join(name.lower() for name in COLUMNS)
    head = (
        f"# Registro de candidaturas {number:02d}\n\n"
        "Registro inventado para el examen de filas.\n\n"
        f"## Ofertas de 2030\n\n{legend}\n"
    )
    starts = []
    position = len(head)
    for row in rows:
        starts.append(position)
        position += len(row.line) + 1
    text = head + "".join(f"{row.line}\n" for row in rows)
    return Document(f"registro-{number:02d}.md", text, rows, starts)


def make_documents(seed: int = SEED, count: int = DOCUMENTS) -> list[Document]:
    rng = random.Random(seed)
    return [make_document(rng, number) for number in range(1, count + 1)]


def split(text: str, arm: str) -> list[chunker.Chunk]:
    """Troceado real del documento, con el inicio de continuación del brazo."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "doc.md"
        path.write_text(text, encoding="utf-8")
        return whole_lines.split_markdown(path, whole_lines=arm == "whole_lines")


def row_at(document: Document, position: int) -> int:
    """Índice de la fila que contiene `position`, o -1 si cae fuera de las filas."""
    for index, start in enumerate(document.starts):
        if start <= position < start + len(document.rows[index].line) + 1:
            return index
    return -1


def cases_for(document: Document, chunks: Sequence[chunker.Chunk]) -> list[Case]:
    """Un caso por fragmento que abre con la cola de una fila que lleva el campo preguntado."""
    cases: list[Case] = []
    for chunk in chunks:
        cut = row_at(document, chunk.start)
        if cut < 0 or chunk.start == document.starts[cut] or cut + 1 >= len(document.rows):
            continue
        asked = cut + 1
        if document.starts[asked] + len(document.rows[asked].line) >= chunk.end:
            continue
        tail = chunk.text.split("\n", 1)[0]
        previous = document.rows[cut]
        shown = [name for name in FIELDS if previous.values[name] in tail]
        if not shown:
            continue
        field = FIELDS[len(cases) % len(FIELDS)]
        if field not in shown:
            field = shown[0]
        row = document.rows[asked]
        cases.append(
            Case(
                case_id=f"{document.filename}#{asked}",
                filename=document.filename,
                field=field,
                question=QUESTIONS[field].format(role=row.role, company=row.company),
                gold=row.values[field],
                previous=previous.values[field],
                others=[r.values[field] for r in document.rows if r not in (row, previous)],
                row_start=document.starts[asked],
            )
        )
    return cases


def top_chunks(chunks: Sequence[chunker.Chunk], position: int, filename: str) -> list[Chunk]:
    """El fragmento que contiene `position` y sus vecinos, en el orden de `NEIGHBOURS`."""
    center = next(i for i, c in enumerate(chunks) if c.start <= position < c.end)
    picked: list[chunker.Chunk] = []
    for step in NEIGHBOURS:
        index = center + step
        if 0 <= index < len(chunks) and len(picked) < TOP_K:
            picked.append(chunks[index])
    return [
        Chunk(str(c.id), str(c.document_id), filename, dict(c.locator), c.text, 1.0 - n / 10, "rrf")
        for n, c in enumerate(picked)
    ]


Exam = dict[str, list[tuple["Case", list[Chunk]]]]


def build_exam(seed: int = SEED, count: int = DOCUMENTS) -> Exam:
    """Casos fijados con el troceado de producción y sus 5 fragmentos en cada brazo."""
    exam: Exam = {arm: [] for arm in ARMS}
    for document in make_documents(seed, count):
        plain = split(document.text, "plain")
        lines = split(document.text, "whole_lines")
        for case in cases_for(document, plain):
            for arm in ARMS:
                chunks = lines if arm == "whole_lines" else plain
                exam[arm].append((case, top_chunks(chunks, case.row_start, document.filename)))
    return exam


def words(text: str) -> list[str]:
    """Palabras en minúscula y sin tildes; `24.350` cuenta como `24350`."""
    plain = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    plain = re.sub(r"(?<=\d)[.,](?=\d{3}\b)", "", plain)
    return re.findall(r"\w+", plain)


def content(text: str) -> list[str]:
    return [word for word in words(text) if word not in STOPWORDS]


def mentions(answer: str, value: str) -> bool:
    """Las palabras del valor salen en orden y juntas, con hasta `SLACK` palabras sueltas.

    En orden y juntas, porque la pregunta repite el puesto: «Administrador Linux» no
    cuenta como el valor «4 años de Linux» de otra fila.
    """
    needle, haystack = content(value), content(answer)
    if not needle:
        return False
    for first, word in enumerate(haystack):
        if word != needle[0]:
            continue
        found, position = 1, first + 1
        while found < len(needle) and position < min(len(haystack), first + len(needle) + SLACK):
            found += haystack[position] == needle[found]
            position += 1
        if found == len(needle):
            return True
    return False


def outcome(case: Case, answer: str | None) -> str:
    """`right`, `previous_row`, `other_row`, `mixed`, `abstained` o `wrong`."""
    if answer is None:
        return "abstained"
    gold = mentions(answer, case.gold)
    previous = mentions(answer, case.previous)
    other = any(mentions(answer, value) for value in case.others)
    if gold and not (previous or other):
        return "right"
    if gold:
        return "mixed"
    if previous:
        return "previous_row"
    return "other_row" if other else "wrong"


def answers_path(model: str, arm: str) -> Path:
    return ANSWERS_DIR / f"{model}.{arm}.answers.jsonl"


async def generate(model: str, arm: str) -> None:
    exam = build_exam()[arm]
    target = answers_path(model, arm)
    done = {row["case_id"] for row in own_replay.read_jsonl(target)}
    settings: LLMSettings = own_replay.settings_for(model)
    pending = [(case, chunks) for case, chunks in exam if case.case_id not in done]
    logger.info("%s %s: %d pending of %d", model, arm, len(pending), len(exam))
    for case, chunks in pending:
        row = await own_replay.answer_one(arm, case.question, chunks, settings)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as out:
            out.write(json.dumps({"case_id": case.case_id, **row}, ensure_ascii=False) + "\n")


def score() -> dict[str, Any]:
    exam = build_exam()
    cases = {case.case_id: case for case, _ in exam["plain"]}
    fields = Counter(case.field for case in cases.values())
    out: dict[str, Any] = {"cases": len(cases), "fields": dict(fields), "seed": SEED, "models": {}}
    for model in own_replay.MODELS:
        arms: dict[str, dict[str, str]] = {}
        for arm in ARMS:
            rows = own_replay.read_jsonl(answers_path(model, arm))
            if rows:
                arms[arm] = {r["case_id"]: outcome(cases[r["case_id"]], r["answer"]) for r in rows}
        if not arms:
            continue
        entry: dict[str, Any] = {
            arm: dict(Counter(values.values())) for arm, values in arms.items()
        }
        if "plain" in arms:
            entry["vs_plain"] = {
                arm: own_replay.paired(arms["plain"], values, good=is_right)
                for arm, values in arms.items()
                if arm != "plain"
            }
        out["models"][model] = entry
    return out


def is_right(value: str) -> bool:
    """En este examen solo cuenta el valor exacto de la fila preguntada."""
    return value == "right"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    sub = commands.add_parser("generate")
    sub.add_argument("--model", choices=sorted(own_replay.MODELS), required=True)
    sub.add_argument("--arm", choices=ARMS, required=True)
    commands.add_parser("score")
    commands.add_parser("show")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("LiteLLM").setLevel(logging.WARNING)
    if args.command == "generate":
        asyncio.run(generate(args.model, args.arm))
    elif args.command == "show":
        exam = build_exam()["plain"]
        logger.info("%d cases; fields %s", len(exam), Counter(case.field for case, _ in exam))
    else:
        result = score()
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        path = RESULTS_DIR / "summary.json"
        path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        logger.info("%s", json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
