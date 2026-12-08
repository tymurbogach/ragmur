"""X01: prepara los datos del ciclo X (ver `training/PLAN.md`, sección «Ciclo X»).

Entrada: los conjuntos descargados fuera de Git (`--data-dir`) y los ficheros de InferES
y EU dev que ya usa `eval/`. Salida, también fuera de Git, en `training/.data/x/`:

- `train.jsonl`: pares de entrenamiento con su fuente.
- `dev_seahorse.jsonl` y `dev_inferes.jsonl`: práctica (época, brazo y umbral).
- `exam_memerag_es.jsonl` y `exam_memerag_en.jsonl`: examen y referencia en inglés.
- `guard_eu.jsonl`: veto de no regresión.

En Git solo queda `training/data/manifest_x.json`: conteos, huellas y la tasa de unión,
sin ningún texto.

Una fila: `{"id", "source", "premises": [...], "hypothesis", "label", "group"}`. La
etiqueta `not_supported` significa «neutral o contradicha, no se sabe cuál».
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import pickle
import sys
import tarfile
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Final

from eval import inferes
from training import prepare

OUT_DIR: Final[Path] = Path("training/.data/x")
MANIFEST: Final[Path] = Path("training/data/manifest_x.json")
DEFAULT_DATA_DIR: Final[Path] = Path.home() / ".local/share/ragmur/external-benchmarks"
INFERES_CSV: Final[Path] = Path("eval/.datasets/inferes/train.csv")
EU_DEV: Final[Path] = Path("eval/.datasets/phase1/prepared/eu_dev.json")
SEAHORSE_SOURCES: Final[tuple[str, ...]] = ("xlsum_spanish", "mlsum_es", "wiki_lingua_spanish_es")
ATTRIBUTION: Final[dict[str, str]] = {"Yes": "supported", "No": "not_supported"}
EFE_LABELS: Final[dict[str, str]] = {"compatible": "supported", "contradiction": "contradicted"}
MIN_JOIN_RATE: Final[float] = 0.98

Row = dict[str, Any]


def text_key(text: str) -> str:
    """Huella de un texto sin contar espacios ni mayúsculas."""
    return prepare.premise_key(text)


def source_of(gem_id: str) -> str:
    """Fuente de un `gem_id` de SEAHORSE (`xlsum_spanish-validation-3` → `xlsum_spanish`)."""
    for source in SEAHORSE_SOURCES:
        if gem_id.startswith(source + "-"):
            return source
    raise ValueError(f"fuente desconocida en {gem_id!r}")


def read_seahorse(path: Path) -> list[dict[str, str]]:
    """Filas en español de un TSV de SEAHORSE."""
    csv.field_size_limit(10**7)
    with path.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    return [row for row in rows if row["worker_lang"].startswith("es")]


def xlsum_articles(folder: Path, wanted: set[str]) -> dict[str, tuple[str, str]]:
    """`gem_id` → (artículo, resumen de referencia). El id es la línea contada desde 1."""
    found: dict[str, tuple[str, str]] = {}
    for split, name in (("validation", "val"), ("test", "test")):
        with (folder / f"spanish_{name}.jsonl").open(encoding="utf-8") as handle:
            for index, line in enumerate(handle, start=1):
                gem_id = f"xlsum_spanish-{split}-{index}"
                if gem_id in wanted:
                    record = json.loads(line)
                    found[gem_id] = (record["text"], record["summary"])
    return found


def mlsum_articles(folder: Path, wanted: set[str]) -> dict[str, tuple[str, str]]:
    """`gem_id` → (artículo, resumen de referencia) desde los parquet de GEM."""
    # `pyarrow` llega con `datasets`; solo hace falta aquí.
    import pyarrow.parquet as pq  # type: ignore[import-untyped]

    found: dict[str, tuple[str, str]] = {}
    for name in ("validation-0000", "test-0000"):
        table = pq.read_table(folder / f"{name}.parquet", columns=["gem_id", "text", "target"])
        for record in table.to_pylist():
            if record["gem_id"] in wanted:
                found[record["gem_id"]] = (record["text"], record["target"])
    return found


class _PlainUnpickler(pickle.Unpickler):
    """Lee un pickle descargado sin permitir ningún objeto: solo datos básicos.

    Un pickle puede ejecutar código al abrirlo. Al rechazar cualquier clase o función,
    solo quedan listas, diccionarios, textos y números.
    """

    def find_class(self, module: str, name: str) -> Any:
        raise pickle.UnpicklingError(f"el fichero pide {module}.{name}: no se permite")


def plain_unpickle(data: bytes) -> Any:
    """Abre un pickle que solo contiene datos básicos."""
    return _PlainUnpickler(io.BytesIO(data)).load()


def wiki_articles(archive: Path, wanted: set[str]) -> dict[str, tuple[str, str]]:
    """`gem_id` → (artículo, resumen de referencia) desde la versión v2 de GEM.

    El número del id es la posición entre los pares español-español del fichero
    multilingüe. Solo la versión v2 casa: la versión «cleaned» posterior quitó filas.
    """
    found: dict[str, tuple[str, str]] = {}
    pending = {"val", "test"}
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            split = next(
                (s for s in pending if member.name.endswith(f"wikilingua_multilingual.{s}.pk")),
                None,
            )
            handle = tar.extractfile(member) if split else None
            if split is None or handle is None:
                continue
            spanish = [
                r
                for r in plain_unpickle(handle.read())
                if r["source"] == "es" and r["target"] == "es"
            ]
            for index, record in enumerate(spanish):
                gem_id = f"wiki_lingua_spanish_es-{split}-{index}"
                if gem_id in wanted:
                    found[gem_id] = (record["document"].strip(), record["summary"].strip())
            pending.discard(split)
            if not pending:
                break
    return found


def join_rates(
    rows: Iterable[dict[str, str]], articles: dict[str, tuple[str, str]]
) -> dict[str, dict[str, float]]:
    """Por fuente, qué parte de las filas `reference` casa con el resumen del artículo."""
    total: Counter[str] = Counter()
    good: Counter[str] = Counter()
    for row in rows:
        if row["model"] != "reference":
            continue
        source = source_of(row["gem_id"])
        total[source] += 1
        article = articles.get(row["gem_id"])
        if article is not None and text_key(article[1]) == text_key(row["summary"]):
            good[source] += 1
    return {
        source: {"reference_rows": n, "matched": good[source], "rate": good[source] / n}
        for source, n in sorted(total.items())
    }


def seahorse_pairs(
    rows: Iterable[dict[str, str]],
    articles: dict[str, tuple[str, str]],
    sources: set[str],
    excluded: set[str],
) -> list[Row]:
    """Pares artículo-resumen con respuesta «Sí» o «No» de las fuentes admitidas."""
    pairs: list[Row] = []
    for number, row in enumerate(rows):
        label = ATTRIBUTION.get(row["question4"])
        gem_id = row["gem_id"]
        if label is None or gem_id in excluded or source_of(gem_id) not in sources:
            continue
        article = articles.get(gem_id)
        if article is None or not article[0].strip() or not row["summary"].strip():
            continue
        pairs.append(
            {
                "id": f"{gem_id}#{number}",
                "source": "seahorse",
                "premises": [article[0]],
                "hypothesis": row["summary"].strip(),
                "label": label,
                "group": gem_id,
            }
        )
    return pairs


def inferes_pairs(rows: Iterable[dict[str, str]]) -> list[Row]:
    """Filas de InferES ya repartidas por `training.prepare.split`."""
    return [
        {
            "id": row["ID"],
            "source": "inferes",
            "premises": [row["Premise"]],
            "hypothesis": row["Hypothesis"],
            "label": inferes.LABELS[row["Label"]],
            "group": text_key(row["Premise"]),
        }
        for row in rows
    ]


def efe_pairs(records: Iterable[dict[str, Any]]) -> list[Row]:
    """Titulares contradictorios: solo `compatible` y `contradiction`."""
    pairs: list[Row] = []
    for number, record in enumerate(records):
        label = EFE_LABELS.get(str(record["label"]))
        body, headline = str(record["body"]).strip(), str(record["headline"]).strip()
        if label is None or not body or not headline:
            continue
        pairs.append(
            {
                "id": f"efe-{number}",
                "source": "efe",
                "premises": [body],
                "hypothesis": headline,
                "label": label,
                "group": text_key(body),
            }
        )
    return pairs


def memerag_pairs(path: Path) -> list[Row]:
    """Una fila por frase; las «difíciles de decidir» quedan fuera."""
    labels = {"Supported": "supported", "Not Supported": "not_supported"}
    pairs: list[Row] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            record = json.loads(line)
            premises = [passage["text"] for passage in record["context"]]
            for sentence in record["answer"]:
                label = labels.get(sentence["factuality"])
                if label is None:
                    continue
                pairs.append(
                    {
                        "id": f"{record['query_id']}#{sentence['sentence_id']}",
                        "source": "memerag",
                        "premises": premises,
                        "hypothesis": sentence["sentence"].strip(),
                        "label": label,
                        "group": str(record["query_id"]),
                    }
                )
    return pairs


def eu_pairs(path: Path) -> list[Row]:
    """EU dev tal como lo deja `eval/phase1`."""
    return [
        {
            "id": record["id"],
            "source": "eu",
            "premises": [record["premise"]],
            "hypothesis": record["hypothesis"],
            "label": record["label"],
            "group": record["document_id"],
        }
        for record in json.loads(path.read_text(encoding="utf-8"))
    ]


def drop_leaks(train: list[Row], held_out: Iterable[Row], extra: set[str]) -> list[Row]:
    """Quita del entrenamiento todo texto base que aparezca en práctica o examen."""
    forbidden = set(extra)
    for row in held_out:
        forbidden.update(text_key(premise) for premise in row["premises"])
    return [row for row in train if text_key(row["premises"][0]) not in forbidden]


def describe(rows: list[Row]) -> dict[str, Any]:
    """Conteos y huella de los ids (sin texto)."""
    return {
        "pairs": len(rows),
        "by_source_label": dict(
            sorted(Counter(f"{r['source']}:{r['label']}" for r in rows).items())
        ),
        "ids_sha256": hashlib.sha256("\n".join(sorted(r["id"] for r in rows)).encode()).hexdigest(),
    }


def write_jsonl(path: Path, rows: list[Row]) -> None:
    """Escribe una fila JSON por línea."""
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def main() -> None:
    """Une, comprueba y escribe los ficheros y el manifiesto."""
    parser = argparse.ArgumentParser(description="X01: datos del ciclo X")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    args = parser.parse_args()
    data: Path = args.data_dir

    seahorse = {
        split: read_seahorse(data / "seahorse" / f"{split}.tsv")
        for split in ("train", "validation")
    }
    wanted = {row["gem_id"] for rows in seahorse.values() for row in rows}
    articles = {
        **xlsum_articles(data / "xlsum_es", wanted),
        **mlsum_articles(data / "mlsum_es", wanted),
        **wiki_articles(data / "wiki_lingua_es" / "wikilingua_GEM_v2.tar.gz", wanted),
    }
    rates = join_rates([*seahorse["train"], *seahorse["validation"]], articles)
    sources = {source for source, rate in rates.items() if rate["rate"] >= MIN_JOIN_RATE}
    if not sources:
        raise ValueError(f"ninguna fuente de SEAHORSE pasa la comprobación: {rates}")

    dev_ids = {row["gem_id"] for row in seahorse["validation"]}
    dev_seahorse = seahorse_pairs(seahorse["validation"], articles, sources, set())

    inferes_parts = prepare.split(inferes.load_rows(INFERES_CSV, "train"))
    prepare.check_disjoint(inferes_parts)
    dev_inferes = inferes_pairs(inferes_parts["validation"])
    # Del examen sellado de InferES solo salen huellas, para vigilar fugas.
    sealed = {text_key(row["Premise"]) for row in inferes_parts["exam"]}

    memerag_es = memerag_pairs(data / "memerag" / "es.jsonl")
    memerag_en = memerag_pairs(data / "memerag" / "en.jsonl")
    guard = eu_pairs(EU_DEV)
    with (data / "es_contradiction" / "train.json").open(encoding="utf-8") as handle:
        efe = efe_pairs(json.loads(line) for line in handle if line.strip())
    candidates = [
        *seahorse_pairs(seahorse["train"], articles, sources, dev_ids),
        *inferes_pairs(inferes_parts["train"]),
        *efe,
    ]
    train = drop_leaks(candidates, [*dev_seahorse, *dev_inferes, *memerag_es, *guard], sealed)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    parts = {
        "train": train,
        "dev_seahorse": dev_seahorse,
        "dev_inferes": dev_inferes,
        "exam_memerag_es": memerag_es,
        "exam_memerag_en": memerag_en,
        "guard_eu": guard,
    }
    for name, rows in parts.items():
        write_jsonl(OUT_DIR / f"{name}.jsonl", rows)
    manifest = {
        "join": rates,
        "seahorse_sources": sorted(sources),
        "dropped_for_leaks": len(candidates) - len(train),
        "parts": {name: describe(rows) for name, rows in parts.items()},
    }
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    sys.stdout.write(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
