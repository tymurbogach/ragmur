"""MessIRve-es para el ciclo J: particiones, índice enriquecido y sellado del examen.

Las consultas son del autocompletado de Google y la respuesta es el párrafo de
Wikipedia de su fragmento destacado. Licencia CC BY-NC 4.0: el texto se escribe
solo bajo ``eval/.datasets/`` (fuera de Git) y en Git entran ids y huellas.

El examen (``exam``) está sellado: `prepare` lee sus consultas en memoria solo
para deduplicar y escribir su fichero, y no emite su texto. Después, solo
`load_split` con ``allow_exam=True`` lo abre.

Uso: ``uv run python -m eval.external.messirve``
"""

from __future__ import annotations

import gzip
import hashlib
import json
import random
import sys
import unicodedata
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import pyarrow.parquet as _parquet  # type: ignore[import-untyped]

from eval.external.registry import default_root, ensure_file

SEED: Final = 20261216
SIZES: Final[Mapping[str, int]] = {"p1": 750, "p2": 1500, "exam": 1500}
MIN_PASSAGES: Final = 300_000
MIN_DISTRACTORS: Final = 100_000
N_DECOYS: Final = 200

_TRAIN: Final = "messirve/es/train-00000-of-00001.parquet"
_TEST: Final = "messirve/es/test-00000-of-00001.parquet"
_CORPUS: Final = "eswiki_corpus/data/corpus-{:05d}-of-00011.parquet"
_CORPUS_FILES: Final = 11
_MIRACL_TRAIN: Final = "miracl_es_qrels/miracl-v1.0-es/topics/topics.miracl-v1.0-es-train.tsv"

REPO_ROOT: Final = Path(__file__).resolve().parents[2]
OUT_DIR: Final = REPO_ROOT / "eval" / ".datasets" / "router"
MANIFEST: Final = REPO_ROOT / "eval" / "external" / "messirve_split.json"


class SealedExamError(Exception):
    """Alguien intentó abrir el examen sin pedirlo de forma explícita."""


@dataclass(frozen=True, slots=True)
class Query:
    """Una consulta con su párrafo de oro (``docid`` = ``artículo#párrafo``)."""

    id: str
    query: str
    docid: str

    @property
    def article(self) -> str:
        return article_of(self.docid)


def article_of(docid: str) -> str:
    """Artículo de un párrafo ``X#Y``."""
    return docid.split("#", 1)[0]


def normalize(text: str) -> str:
    """Forma de comparación de una consulta: sin tildes, signos ni mayúsculas."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    kept = [
        char if char.isalnum() else " " for char in decomposed if not unicodedata.combining(char)
    ]
    return " ".join("".join(kept).split())


def _rank(value: str) -> str:
    return hashlib.sha256(f"{SEED}:{value}".encode()).hexdigest()


def eligible(rows: Iterable[Mapping[str, Any]], split: str) -> list[Query]:
    """Aplica el filtro del plan, igual en ``train`` y en ``test``."""
    return [
        Query(id=f"{split}:{row['id']}", query=str(row["query"]), docid=str(row["docid"]))
        for row in rows
        if row["match_score"] == 1
        and row["expanded_search"] is False
        and row["answer_type"] == "feat_snip"
    ]


def select(
    queries: Iterable[Query], blocked: Collection[str]
) -> tuple[list[Query], dict[str, int]]:
    """Deja una consulta por artículo, sin duplicadas ni bloqueadas, en orden fijo.

    ``blocked`` son consultas normalizadas que no pueden entrar (anti-fuga).
    Devuelve las consultas ordenadas por hash de artículo y los recuentos.
    """
    seen: set[str] = set()
    by_article: dict[str, Query] = {}
    counts = {"eligible": 0, "blocked": 0, "duplicate": 0}
    for query in sorted(queries, key=lambda item: _rank(item.id)):
        counts["eligible"] += 1
        key = normalize(query.query)
        if key in blocked:
            counts["blocked"] += 1
        elif key in seen:
            counts["duplicate"] += 1
        else:
            seen.add(key)
            by_article.setdefault(query.article, query)
    chosen = sorted(by_article.values(), key=lambda item: _rank(item.article))
    counts["articles"] = len(chosen)
    return chosen, counts


def partition(
    train: Sequence[Query],
    test: Sequence[Query],
    miracl_train: Collection[str],
    sizes: Mapping[str, int] = SIZES,
) -> tuple[dict[str, list[Query]], dict[str, dict[str, int]]]:
    """Construye P1, P2 y el examen. Falla si no hay artículos suficientes."""
    blocked = {normalize(text) for text in miracl_train}
    chosen_train, train_counts = select(train, blocked)
    train_texts = {normalize(query.query) for query in train}
    chosen_test, test_counts = select(test, blocked | train_texts)
    need_train = sizes["p1"] + sizes["p2"]
    if len(chosen_train) < need_train or len(chosen_test) < sizes["exam"]:
        raise ValueError(
            f"artículos insuficientes: train {len(chosen_train)}/{need_train}, "
            f"test {len(chosen_test)}/{sizes['exam']}"
        )
    splits = {
        "p1": chosen_train[: sizes["p1"]],
        "p2": chosen_train[sizes["p1"] : need_train],
        "exam": chosen_test[: sizes["exam"]],
    }
    articles = [query.article for split in splits.values() for query in split]
    if len(articles) != len(set(articles)):
        raise ValueError("un artículo aparece en más de una consulta")
    return splits, {"train": train_counts, "test": test_counts}


def fingerprint(queries: Sequence[Query]) -> str:
    """Huella de una partición: ids, textos y párrafos de oro en orden."""
    digest = hashlib.sha256()
    for query in queries:
        digest.update(json.dumps([query.id, query.query, query.docid]).encode())
    return digest.hexdigest()


def distractor_count(n_gold: int) -> int:
    """Párrafos aleatorios a añadir a los de los artículos de oro."""
    return max(MIN_DISTRACTORS, MIN_PASSAGES - n_gold)


def split_path(name: str, out_dir: Path = OUT_DIR) -> Path:
    return out_dir / f"{name}.json"


def load_split(
    name: str,
    *,
    allow_exam: bool = False,
    out_dir: Path = OUT_DIR,
    manifest: Path = MANIFEST,
) -> list[Query]:
    """Lee una partición preparada y comprueba su huella."""
    if name not in SIZES:
        raise ValueError(f"partición desconocida: {name!r}")
    if name == "exam" and not allow_exam:
        raise SealedExamError("el examen solo se abre en J04, con --allow-exam")
    rows = json.loads(split_path(name, out_dir).read_text(encoding="utf-8"))
    queries = [Query(id=row["id"], query=row["query"], docid=row["docid"]) for row in rows]
    expected = json.loads(manifest.read_text(encoding="utf-8"))["splits"][name]["sha256"]
    if fingerprint(queries) != expected:
        raise ValueError(f"la partición {name} no coincide con su huella")
    return queries


def _read_rows(path: Path) -> list[dict[str, Any]]:
    columns = ["id", "query", "docid", "match_score", "expanded_search", "answer_type"]
    rows: list[dict[str, Any]] = _parquet.read_table(path, columns=columns).to_pylist()
    return rows


def _miracl_queries(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [line.split("\t", 1)[1] for line in lines if "\t" in line]


def _write_passages(root: Path, articles: Collection[str], target: Path) -> tuple[int, int]:
    """Escribe los párrafos de los artículos de oro más los distractores."""
    paths = [ensure_file(_CORPUS.format(index), root) for index in range(_CORPUS_FILES)]
    total = 0
    gold_rows: list[int] = []
    for path in paths:
        for docid in _parquet.read_table(path, columns=["docid"])["docid"].to_pylist():
            if article_of(docid) in articles:
                gold_rows.append(total)
            total += 1
    gold = set(gold_rows)
    n_noise = distractor_count(len(gold))
    rng = random.Random(SEED)
    noise: set[int] = set()
    while len(noise) < n_noise:
        row = rng.randrange(total)
        if row not in gold:
            noise.add(row)
    wanted = gold | noise
    offset = 0
    tmp = target.with_name(target.name + ".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=5) as stream:
        for path in paths:
            file = _parquet.ParquetFile(path)
            for batch in file.iter_batches(batch_size=50_000, columns=["docid", "title", "text"]):
                for index, row in enumerate(batch.to_pylist(), start=offset):
                    if index in wanted:
                        stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                offset += batch.num_rows
    tmp.replace(target)
    return len(gold), n_noise


def prepare(root: Path, out_dir: Path = OUT_DIR, manifest: Path = MANIFEST) -> dict[str, Any]:
    """Escribe particiones, pasajes y manifiesto. Devuelve solo recuentos y huellas."""
    splits, counts = partition(
        eligible(_read_rows(ensure_file(_TRAIN, root)), "train"),
        eligible(_read_rows(ensure_file(_TEST, root)), "test"),
        _miracl_queries(root / _MIRACL_TRAIN),
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, queries in splits.items():
        payload = [{"id": q.id, "query": q.query, "docid": q.docid} for q in queries]
        split_path(name, out_dir).write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
    articles = {query.article for queries in splits.values() for query in queries}
    n_gold, n_noise = _write_passages(root, articles, out_dir / "passages.jsonl.gz")
    decoys = sorted(query.docid for query in splits["p1"])[:N_DECOYS]
    (out_dir / "decoys.json").write_text(json.dumps(decoys), encoding="utf-8")
    summary = {
        "dataset": "messirve-es",
        "seed": SEED,
        "counts": counts,
        "passages": {"gold_articles": n_gold, "distractors": n_noise, "total": n_gold + n_noise},
        "splits": {
            name: {
                "n": len(queries),
                "sha256": fingerprint(queries),
                "ids": [query.id for query in queries],
            }
            for name, queries in splits.items()
        },
    }
    manifest.write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    summary = prepare(default_root())
    public = {
        "counts": summary["counts"],
        "passages": summary["passages"],
        "splits": {
            name: {"n": info["n"], "sha256": info["sha256"]}
            for name, info in summary["splits"].items()
        },
    }
    sys.stdout.write(json.dumps(public, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
