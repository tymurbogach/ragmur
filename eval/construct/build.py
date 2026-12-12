"""Q01: genera los casos construidos del ciclo Q y la pasada anti-fuga 2.

Lee Wikipedia en español (corpus de MessIRve: una fila es un párrafo) por grupos
de filas de PyArrow, sin cargarla entera, y para en cuanto las cuotas se llenan.
Cada artículo cae en un **cubo** por el hash de su título con una sal fija:

- `train`: entrenamiento de Q1, solo cantidades (las fechas son el tipo
  reservado), un solo fragmento.
- `practice` y `exam`: un caso por artículo, con su párrafo y 4 rellenos de
  otros artículos del mismo cubo.
- `reserve`: cuarto cubo sellado. De sus artículos solo se calcula el hash del
  título para saber que son reserva; su texto no se procesa ni se escribe.

Los artículos de los tres cubos usados que comparten texto con exámenes o
prácticas del ciclo Q (mFACE-es, esXNLI A, RAGQuAS, MEMERAG-es, SEAHORSE
`validation`, InferES `confirmation`) o con lo que B1 vio al entrenar (SEAHORSE
e InferES de la copia de Y) se quitan antes de usarlos.

Salida fuera de Git en `~/.local/share/ragmur/q/constructed/`. Sellado: el
examen (`exam.jsonl`, `ragquas_exam.jsonl`) nunca se imprime ni se registra;
solo recuentos.

Uso: `uv run python -m eval.construct build --summary RUTA.json`
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

import pyarrow.parquet as pq  # type: ignore[import-untyped]
from training.filler import Pool
from training.prepare_y import SHINGLE, SHINGLE_HITS

from eval.construct.cases import (
    KINDS,
    Need,
    Selected,
    choose,
    ragquas_cases,
    ragquas_units,
    recheck_absent,
)
from eval.construct.perturb import CLASSES
from eval.construct.values import extract, looks_like_year
from eval.external import leak_check
from eval.external.leak_check import ExamIndex
from eval.external.registry import REGISTRY, default_root, ensure_file

logger = logging.getLogger(__name__)

REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[2]
OUT_DIR: Final[Path] = Path.home() / ".local" / "share" / "ragmur" / "q" / "constructed"
# Sal del reparto en cubos. Cambiarla cambia los cubos: no se toca en el ciclo Q.
BUCKET_SALT: Final[str] = "ragmur-q-2026-12-12:eswiki-title:"
BUCKETS: Final[tuple[str, ...]] = ("train", "practice", "exam", "reserve")
ESWIKI_FILES: Final[tuple[str, ...]] = tuple(
    entry.relative_path for entry in REGISTRY if entry.dataset_id == "eswiki-corpus"
)
RAGQUAS_FILE: Final[str] = "ragquas/data/test-00000-of-00001.parquet"
PER_CLASS: Final[dict[str, int]] = {"practice": 300, "exam": 500}
# Unos casos ausentes de más: con los rellenos alguno deja de tener un valor
# ausente. Tras repetir la comprobación se quedan los primeros `PER_CLASS`.
ABSENT_MARGIN: Final[dict[str, int]] = {"practice": 20, "exam": 30}
# Más candidatos de los que caben: el recorte final deja el máximo equilibrado.
TRAIN_POOL_PER_CLASS: Final[int] = 1300
TRAIN_CAP: Final[int] = 7607
FILLERS: Final[int] = 4
SOURCE: Final[str] = "constructed"
# Fuentes del entrenamiento de B1 que entran en la pasada 2 (RAGTruth no: está
# en inglés y no comparte texto con Wikipedia en español).
B1_TRAIN_SOURCES: Final[frozenset[str]] = frozenset({"b1-train:seahorse", "b1-train:inferes"})
OUTPUTS: Final[tuple[str, ...]] = (
    "train_quantities.jsonl",
    "practice.jsonl",
    "exam.jsonl",
    "ragquas_exam.jsonl",
)

Row = dict[str, Any]


def bucket_of(title: str) -> str:
    """Cubo estable de un artículo por el SHA-256 de `BUCKET_SALT + título`."""
    value = int(hashlib.sha256(f"{BUCKET_SALT}{title}".encode()).hexdigest(), 16)
    return BUCKETS[value % len(BUCKETS)]


def group_of(title: str) -> str:
    """Grupo (artículo) estable: hash del título."""
    return f"wiki-{hashlib.sha256(title.encode('utf-8')).hexdigest()[:16]}"


def quotas() -> dict[str, dict[Need, int]]:
    """Cuotas por cubo, tipo y clase."""
    result: dict[str, dict[Need, int]] = {
        "train": {("quantity", klass): TRAIN_POOL_PER_CLASS for klass in CLASSES}
    }
    for bucket, count in PER_CLASS.items():
        result[bucket] = {
            (kind, klass): count + (ABSENT_MARGIN[bucket] if klass == "absent" else 0)
            for kind in KINDS
            for klass in CLASSES
        }
    return result


@dataclass
class ScanStats:
    """Recuentos del recorrido del corpus (nunca texto)."""

    rows_read: int = 0
    row_groups_read: int = 0
    articles: Counter[str] = field(default_factory=Counter)
    outcome: Counter[str] = field(default_factory=Counter)
    exclusions: Counter[str] = field(default_factory=Counter)
    leak_reasons: defaultdict[str, Counter[str]] = field(
        default_factory=lambda: defaultdict(Counter)
    )
    leak_dropped: Counter[str] = field(default_factory=Counter)


def iter_articles(paths: Sequence[Path], stats: ScanStats) -> Iterator[tuple[str, list[str]]]:
    """(título, párrafos) de cada artículo, en orden del corpus, por grupos de filas.

    Los párrafos de un artículo son filas seguidas (`docid` = `artículo#n`) y
    pueden cruzar grupos y ficheros. De un artículo de reserva solo se mira el
    título: sus párrafos no se guardan y se entrega una lista vacía.
    """
    current: str | None = None
    title = ""
    reserve = False
    paragraphs: list[str] = []
    for path in paths:
        parquet = pq.ParquetFile(path)
        for group in range(parquet.num_row_groups):
            table = parquet.read_row_group(group, columns=["docid", "title", "text"])
            stats.row_groups_read += 1
            docids = table.column("docid").to_pylist()
            titles = table.column("title").to_pylist()
            texts = table.column("text")
            stats.rows_read += len(docids)
            for row, (docid, row_title) in enumerate(zip(docids, titles, strict=True)):
                article = str(docid).split("#", 1)[0]
                if article != current:
                    if current is not None:
                        yield title, paragraphs
                    current, title, paragraphs = article, str(row_title), []
                    reserve = bucket_of(title) == "reserve"
                if not reserve:
                    # Solo se convierte el texto de filas que no son de reserva.
                    paragraphs.append(str(texts[row].as_py()))
    if current is not None:
        yield title, paragraphs


def leak_reasons(index: ExamIndex, paragraphs: Sequence[str]) -> set[str]:
    """Motivos (`fuente/dirección`) por los que un artículo coincide con lo apartado.

    Directa: un texto apartado dentro del artículo entero. Inversa: un párrafo del
    artículo dentro de un texto apartado.
    """
    reasons: set[str] = set()
    for key, found in index.query("\n".join(paragraphs), reverse=False).items():
        reasons.update(f"{key.rsplit(':', 1)[0]}/{reason}" for reason in found)
    for paragraph in paragraphs:
        for key, found in index.query(paragraph, forward=False).items():
            reasons.update(f"{key.rsplit(':', 1)[0]}/{reason}" for reason in found)
    return reasons


def b1_train_texts() -> Iterator[tuple[str, str]]:
    """(fuente, texto) de SEAHORSE e InferES en la copia de entrenamiento que vio B1."""
    for source, text in leak_check.iter_haystack(leak_check.Q_HAYSTACKS[0]):
        if source in B1_TRAIN_SOURCES:
            yield source, text


def build_leak_index(
    root: Path, ragquas_rows: Sequence[Mapping[str, object]]
) -> tuple[ExamIndex, dict[str, int]]:
    """Índice de la pasada anti-fuga 2 y textos registrados por fuente."""
    index = ExamIndex()
    counts: Counter[str] = Counter()
    units, _ = ragquas_units(ragquas_rows)

    def _ragquas() -> Iterator[tuple[str, str]]:
        for unit in units:
            yield "ragquas-answer", unit.answer
        seen: set[str] = set()
        for unit in units:
            for context in unit.contexts:
                if context not in seen:
                    seen.add(context)
                    yield "ragquas-context", context

    for source_iter in (leak_check.q2_texts(root), b1_train_texts(), _ragquas()):
        for source, text in source_iter:
            index.add(f"{source}:{counts[source]}", text)
            counts[source] += 1
    return index, dict(sorted(counts.items()))


def scan(
    paths: Sequence[Path], index: ExamIndex, stats: ScanStats
) -> dict[str, list[tuple[str, Selected]]]:
    """Recorre el corpus hasta llenar las cuotas; devuelve los casos por cubo."""
    remaining = quotas()
    totals = {bucket: dict(needs) for bucket, needs in remaining.items()}
    chosen: dict[str, list[tuple[str, Selected]]] = {bucket: [] for bucket in remaining}
    started = time.monotonic()
    for title, paragraphs in iter_articles(paths, stats):
        bucket = bucket_of(title)
        stats.articles[bucket] += 1
        if sum(stats.articles.values()) % 20000 == 0:
            logger.info(
                "Q01: %d artículos, %d casos, %.0f s",
                sum(stats.articles.values()),
                sum(len(cases) for cases in chosen.values()),
                time.monotonic() - started,
            )
        if bucket == "reserve":
            continue
        if all(left == 0 for needs in remaining.values() for left in needs.values()):
            break
        if all(left == 0 for left in remaining[bucket].values()):
            stats.outcome[f"{bucket}:skipped_full"] += 1
            continue
        group = group_of(title)
        selected = choose(group, paragraphs, remaining[bucket], totals[bucket], stats.exclusions)
        if selected is None:
            stats.outcome[f"{bucket}:no_case"] += 1
            continue
        reasons = leak_reasons(index, paragraphs)
        if reasons:
            # El artículo se quita en cualquier cubo; la cuota se llena con otro.
            stats.leak_dropped[bucket] += 1
            stats.leak_reasons[bucket].update(reasons)
            continue
        stats.outcome[f"{bucket}:case"] += 1
        remaining[bucket][(selected.kind, selected.klass)] -= 1
        chosen[bucket].append((group, selected))
    stats.outcome["unfilled"] = sum(left for needs in remaining.values() for left in needs.values())
    return chosen


def case_row(case_id: str, group: str, selected: Selected, premises: list[str]) -> Row:
    """Una fila con el formato de la práctica del ciclo M, más tipo y clase."""
    return {
        "id": case_id,
        "source": SOURCE,
        "premises": premises,
        "hypothesis": selected.change.sentence,
        "label": selected.label,
        "group": group,
        "topic": group,
        "type": selected.kind,
        "class": selected.klass,
        "subtype": selected.change.old.subtype,
        "detail": selected.change.detail,
    }


def filler_copies(rows: list[Row]) -> int:
    """Copias neutras que `finetune_y.filler_rows` añadirá a estas filas."""
    from training.finetune_y import filler_rows

    return len(filler_rows(rows)) if rows else 0


def train_rows(cases: list[tuple[str, Selected]]) -> tuple[list[Row], dict[str, Any]]:
    """El máximo equilibrado de filas de cantidades que cabe en `TRAIN_CAP` con sus copias.

    Mismo número de filas por clase (positivo, difícil, ausente, intercambiado):
    50 % apoyadas y 50 % no. Las copias de relleno las crea `finetune_m` al leer
    las filas con `finetune_y.filler_rows`; aquí solo se cuentan para el tope.
    """
    by_class: dict[str, list[Row]] = {klass: [] for klass in CLASSES}
    for group, selected in cases:
        row = case_row(f"q01-train-{group}", group, selected, [selected.paragraph])
        by_class[selected.klass].append(row)

    def _take(per_class: int) -> list[Row]:
        return [row for klass in CLASSES for row in by_class[klass][:per_class]]

    low, high = 0, min(len(rows) for rows in by_class.values())
    while low < high:
        middle = (low + high + 1) // 2
        rows = _take(middle)
        if len(rows) + filler_copies(rows) <= TRAIN_CAP:
            low = middle
        else:
            high = middle - 1
    rows = sorted(_take(low), key=lambda row: str(row["id"]))
    written = {str(row["id"]) for row in rows}
    check_no_years([selected for group, selected in cases if f"q01-train-{group}" in written])
    copies = filler_copies(rows)
    return rows, {
        "per_class": low,
        "available_per_class": {klass: len(by_class[klass]) for klass in CLASSES},
        "base_rows": len(rows),
        "filler_copies": copies,
        "total_pairs": len(rows) + copies,
        "cap_including_copies": TRAIN_CAP,
    }


_ERA_TEXT: Final[re.Pattern[str]] = re.compile(
    r"urbe\s+condita|anno\s+domini|\ba\.\s?C\.|\bd\.\s?C\.|\bdenominación\b", re.IGNORECASE
)
"""Regla de texto propia, sin las pistas del analizador: ninguna frase de entrenamiento
puede hablar de eras ni de la «denominación» de un año."""


def check_no_years(cases: Sequence[Selected]) -> None:
    """Falla si una fila de entrenamiento cambia o muestra un año (o una fecha).

    Comprueba el hueco elegido en la frase original y en la frase nueva de cada
    caso escrito. El entrenamiento es solo de cantidades: un año sería una fuga
    del tipo reservado.
    """
    bad = 0
    for selected in cases:
        change = selected.change
        old = extract(selected.sentence)[change.index]
        new = extract(change.sentence)[change.index]
        if (
            selected.kind != "quantity"
            or looks_like_year(selected.sentence, old)
            or looks_like_year(change.sentence, new)
            or _ERA_TEXT.search(selected.sentence)
            or _ERA_TEXT.search(change.sentence)
        ):
            bad += 1
    if bad:
        raise ValueError(f"Q01: {bad} filas de entrenamiento cambian o muestran un año")


def fragment_rows(
    bucket: str, cases: list[tuple[str, Selected]], per_class: int
) -> tuple[list[Row], dict[str, int]]:
    """Filas de práctica o examen: párrafo + 4 rellenos del mismo cubo; ausencia repetida.

    Los rellenos salen de todos los artículos elegidos del cubo. Un caso ausente
    cuyo valor aparece en un relleno se rehace con otro valor; si no hay ninguno,
    cae. De cada tipo se quedan los primeros `per_class` ausentes, en orden de
    recorrido.
    """
    base = [
        case_row(f"wiki-{bucket}-{group[5:]}", group, selected, [selected.paragraph])
        for group, selected in cases
    ]
    pool = Pool(base)
    rows: list[Row] = []
    recheck: Counter[str] = Counter()
    absent_kept: Counter[str] = Counter()
    for row, (_, selected) in zip(base, cases, strict=True):
        premises = [selected.paragraph, *pool.pick(row, FILLERS)]
        if selected.klass == "absent":
            change = recheck_absent(selected, premises)
            if change is None:
                recheck["dropped_no_absent_value"] += 1
                continue
            if absent_kept[selected.kind] >= per_class:
                recheck["surplus_not_used"] += 1
                continue
            absent_kept[selected.kind] += 1
            recheck["kept" if change is selected.change else "reselected"] += 1
            row = row | {"hypothesis": change.sentence, "detail": change.detail}
        rows.append(row | {"premises": premises})
    return sorted(rows, key=lambda row: str(row["id"])), dict(sorted(recheck.items()))


def ragquas_rows(
    units_rows: Sequence[Mapping[str, object]],
) -> tuple[list[Row], dict[str, Any]]:
    """Negativos de RAGQuAS (informativos): grupo = respuesta, fragmentos = contextos."""
    units, counts = ragquas_units(units_rows)
    exclusions: Counter[str] = Counter()
    rows: list[Row] = []
    for unit in units:
        for selected in ragquas_cases(unit.unit_id, unit.answer, unit.contexts, exclusions):
            rows.append(
                case_row(
                    f"{unit.unit_id}-{selected.kind}-{selected.klass}",
                    unit.unit_id,
                    selected,
                    list(unit.contexts),
                )
                | {"source": "ragquas-constructed"}
            )
    rows.sort(key=lambda row: str(row["id"]))
    return rows, counts | {"exclusions": dict(sorted(exclusions.items()))}


def write_jsonl(path: Path, rows: Sequence[Row]) -> str:
    """Escribe las filas (una por línea, orden dado) y devuelve el SHA-256 del fichero."""
    payload = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode()
    path.write_bytes(payload)
    return hashlib.sha256(payload).hexdigest()


def table_counts(rows: Sequence[Row]) -> dict[str, dict[str, int]]:
    """Recuentos por tipo y clase, y por tipo, subtipo y clase."""
    by_class = Counter(f"{row['type']}:{row['class']}" for row in rows)
    by_subtype = Counter(f"{row['type']}:{row['subtype']}:{row['class']}" for row in rows)
    by_label = Counter(f"{row['type']}:{row['label']}" for row in rows)
    by_detail = Counter(f"{row['type']}:{row['class']}:{row['detail']}" for row in rows)
    return {
        "by_type_class": dict(sorted(by_class.items())),
        "by_type_subtype_class": dict(sorted(by_subtype.items())),
        "by_type_label": dict(sorted(by_label.items())),
        "by_detail": dict(sorted(by_detail.items())),
        "rows": {"total": len(rows), "groups": len({row["group"] for row in rows})},
    }


def generator_commit(repo_root: Path) -> dict[str, Any]:
    """Commit del generador y si el árbol tenía cambios sin commitear."""

    def _git(*args: str) -> str:
        result = subprocess.run(
            ["git", *args], cwd=repo_root, capture_output=True, text=True, check=False
        )
        return result.stdout.strip()

    return {
        "commit": _git("rev-parse", "HEAD"),
        "dirty": bool(_git("status", "--porcelain", "--untracked-files=no")),
    }


def build(out_dir: Path, root: Path | None = None) -> dict[str, Any]:
    """Genera los cuatro ficheros y su manifiesto; devuelve el resumen (solo recuentos)."""
    base = root if root is not None else default_root()
    paths = [ensure_file(relative, base) for relative in ESWIKI_FILES]
    ragquas_table = pq.read_table(ensure_file(RAGQUAS_FILE, base)).to_pylist()
    started = time.monotonic()
    index, index_counts = build_leak_index(base, ragquas_table)
    logger.info("Q01: índice anti-fuga 2 listo en %.0f s", time.monotonic() - started)

    stats = ScanStats()
    chosen = scan(paths, index, stats)
    logger.info("Q01: recorrido terminado en %.0f s", time.monotonic() - started)

    train, train_summary = train_rows(chosen["train"])
    practice, practice_recheck = fragment_rows(
        "practice", chosen["practice"], PER_CLASS["practice"]
    )
    exam, exam_recheck = fragment_rows("exam", chosen["exam"], PER_CLASS["exam"])
    ragquas, ragquas_summary = ragquas_rows(ragquas_table)

    out_dir.mkdir(parents=True, exist_ok=True)
    written = dict(zip(OUTPUTS, (train, practice, exam, ragquas), strict=True))
    outputs = {
        name: {"rows": len(rows), "sha256": write_jsonl(out_dir / name, rows)}
        for name, rows in written.items()
    }
    manifest = {"outputs": outputs, "bucket_salt": BUCKET_SALT}
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    summary: dict[str, Any] = {
        "generator": generator_commit(REPO_ROOT)
        | {
            "command": "uv run python -m eval.construct build "
            "--summary eval/results/q-2026-12-12/q01-construidos.json",
            "note": "commit is the base HEAD; dirty=true means the generator was not yet "
            "committed. A rebuild after the commit gives the same output sha256.",
        },
        "sources": [
            {"dataset_id": e.dataset_id, "file": e.relative_path, "sha256": e.sha256}
            for e in REGISTRY
            if e.dataset_id in ("eswiki-corpus", "ragquas")
        ],
        "buckets": {
            "rule": "sha256(salt + title) mod 4 -> train, practice, exam, reserve",
            "salt": BUCKET_SALT,
            "reserve": "only the title is hashed; its text is never processed or written",
        },
        "quotas": {
            "practice_per_type_and_class": PER_CLASS["practice"],
            "exam_per_type_and_class": PER_CLASS["exam"],
            "absent_margin": ABSENT_MARGIN,
            "train_pool_per_class": TRAIN_POOL_PER_CLASS,
            "train_cap_including_filler_copies": TRAIN_CAP,
        },
        "scan": {
            "rows_read": stats.rows_read,
            "row_groups_read": stats.row_groups_read,
            "articles_by_bucket": dict(sorted(stats.articles.items())),
            "outcome": dict(sorted(stats.outcome.items())),
        },
        "exclusions_wikipedia": dict(sorted(stats.exclusions.items())),
        "leak_pass_2": {
            "index": index.sizes,
            "texts_by_source": index_counts,
            "dropped_articles_by_bucket": dict(sorted(stats.leak_dropped.items())),
            "dropped_by_bucket_and_reason": {
                bucket: dict(sorted(reasons.items()))
                for bucket, reasons in sorted(stats.leak_reasons.items())
            },
            "method": {
                "shingle_letters": SHINGLE,
                "shingle_hits": SHINGLE_HITS,
                "short_text_rule": "exact sha256 of NFKC letters when fewer than 80 letters",
                "directions": "exam text inside article; article paragraph inside exam text",
            },
        },
        "train": train_summary | {"counts": table_counts(train)},
        "practice": {"counts": table_counts(practice), "absent_recheck": practice_recheck},
        "exam": {"counts": table_counts(exam), "absent_recheck": exam_recheck},
        "ragquas": ragquas_summary | {"counts": table_counts(ragquas)},
        "outputs": outputs,
    }
    logger.info("Q01: escritos %s", {name: data["rows"] for name, data in outputs.items()})
    return summary


def main(argv: list[str] | None = None) -> int:
    """`build`: genera los ficheros y, con `--summary`, escribe los recuentos en JSON."""
    parser = argparse.ArgumentParser(description="Q01: casos construidos del ciclo Q")
    commands = parser.add_subparsers(dest="command", required=True)
    build_parser = commands.add_parser("build", help="genera los ficheros fuera de Git")
    build_parser.add_argument("--out", type=Path, default=OUT_DIR)
    build_parser.add_argument("--root", type=Path, default=None, help="raíz de datos externos")
    build_parser.add_argument("--summary", type=Path, default=None)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    summary = build(args.out, args.root)
    text = json.dumps(summary, indent=2, ensure_ascii=False) + "\n"
    if args.summary is not None:
        args.summary.parent.mkdir(parents=True, exist_ok=True)
        args.summary.write_text(text, encoding="utf-8")
    sys.stdout.write(json.dumps(summary["outputs"], indent=2) + "\n")
    return 0
