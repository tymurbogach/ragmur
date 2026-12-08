"""Y01: prepara los datos del ciclo Y (ver `training/PLAN.md`, sección «Ciclo Y»).

Salida fuera de Git en `training/.data/y/`: `train`, tres conjuntos de práctica
(`dev_*`), el examen (`exam_seahorse`, `exam_memerag_es`), el veto (`guard_eu`) y uno
informativo (`info_ragtruth`). En Git solo queda `training/data/manifest_y.json`, sin
ningún texto.

Una fila: `{"id", "source", "premises": [...], "hypothesis", "label", "group", "topic"}`.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any, Final

from eval import inferes
from ragmur.verification.splitter import _split_sentences
from training import prepare, prepare_x
from training.filler import Pool, digest

OUT_DIR: Final[Path] = Path("training/.data/y")
MANIFEST: Final[Path] = Path("training/data/manifest_y.json")
TASKS: Final[tuple[str, ...]] = ("QA", "Summary")
PASSAGES: Final[int] = 5
MIN_WORDS: Final[int] = 5
PRACTICE_PERCENT: Final[int] = 15
PRACTICE_SENTENCES: Final[int] = 2000
INFO_SENTENCES: Final[int] = 3000
SHINGLE: Final[int] = 80
SHINGLE_HITS: Final[int] = 3

Row = dict[str, Any]


def passages_of(source: Row) -> list[str]:
    """Texto de apoyo de RAGTruth: tres pasajes en `QA`, la noticia en `Summary`."""
    if source["task_type"] == "QA":
        parts = re.split(r"passage \d+:", source["source_info"]["passages"])
        return [part.strip() for part in parts if part.strip()]
    return [str(source["source_info"])]


def sentences(text: str) -> Iterator[tuple[int, int, str]]:
    """Frases del divisor del servicio, con su posición en el texto."""
    cursor = 0
    for part in _split_sentences(text):
        start = text.index(part, cursor)
        cursor = start + len(part)
        yield start, cursor, part


def label_of(start: int, end: int, labels: list[Row]) -> str:
    """Etiqueta de una frase según los errores marcados que la tocan."""
    kinds = [mark["label_type"] for mark in labels if mark["start"] < end and mark["end"] > start]
    if any("Conflict" in kind for kind in kinds):
        return "contradicted"
    return "unsupported" if kinds else "supported"


def ragtruth_pairs(
    responses: Iterable[Row], sources: dict[str, Row], split: str, excluded: set[str]
) -> list[Row]:
    """Una fila por frase de las respuestas buenas de `QA` y `Summary`."""
    pairs: list[Row] = []
    for response in responses:
        source_id = response["source_id"]
        source = sources[source_id]
        if (
            response["split"] != split
            or response["quality"] != "good"
            or source["task_type"] not in TASKS
            or source_id in excluded
        ):
            continue
        premises = passages_of(source)
        for number, (start, end, part) in enumerate(sentences(response["response"])):
            claim = " ".join(part.split())
            if len(claim.split()) < MIN_WORDS or claim.endswith(":"):
                continue
            pairs.append(
                {
                    "id": f"rt-{response['id']}#{number}",
                    "source": "ragtruth",
                    "premises": premises,
                    "hypothesis": claim,
                    "label": label_of(start, end, response["labels"]),
                    "group": source_id,
                    "topic": source_id,
                    "task": source["task_type"],
                }
            )
    return pairs


def _letters(text: str) -> str:
    return re.sub(r"\W+", "", text).lower()


def shared_sources(responses: Iterable[Row], sources: dict[str, Row]) -> set[str]:
    """Fuentes de `train` con trozos de texto que también están en fuentes de `test`."""
    split_of = {r["source_id"]: r["split"] for r in responses}
    usable = {i for i in split_of if sources[i]["task_type"] in TASKS}
    held_out = "|".join(
        _letters(passage)
        for i in sorted(usable)
        if split_of[i] == "test"
        for passage in passages_of(sources[i])
    )
    shared: set[str] = set()
    for source_id in usable:
        if split_of[source_id] != "train":
            continue
        for passage in passages_of(sources[source_id]):
            text = _letters(passage)
            if len(text) < SHINGLE:
                continue
            step = max(1, (len(text) - SHINGLE) // 8)
            hits = sum(
                text[k : k + SHINGLE] in held_out for k in range(0, len(text) - SHINGLE + 1, step)
            )
            if hits >= SHINGLE_HITS:
                shared.add(source_id)
    return shared


def is_practice(source_id: str) -> bool:
    """Aparta por hash una parte de las fuentes de RAGTruth `train` para la práctica."""
    return digest(source_id) % 100 < PRACTICE_PERCENT


def sample(rows: list[Row], count: int) -> list[Row]:
    """Muestra estable de `count` filas."""
    return sorted(rows, key=lambda row: digest(row["id"]))[:count]


def drop_leaks(train: list[Row], held_out: Iterable[Row], extra: set[str]) -> list[Row]:
    """Quita del entrenamiento la fila que comparta algún texto con lo apartado."""
    forbidden = set(extra)
    for row in held_out:
        forbidden.update(prepare_x.text_key(premise) for premise in row["premises"])
    return [
        row
        for row in train
        if not any(prepare_x.text_key(premise) in forbidden for premise in row["premises"])
    ]


def join_passages(row: Row) -> Row:
    """Para entrenar, los pasajes van juntos en un solo texto."""
    return row | {"premises": ["\n\n".join(row["premises"])]}


def with_fillers(rows: list[Row]) -> list[Row]:
    """Añade relleno hasta cinco fragmentos. RAGTruth `QA` ya trae los suyos."""
    pool = Pool(rows)
    return [
        row
        if row.get("task") == "QA"
        else row | {"premises": [*row["premises"], *pool.pick(row, PASSAGES - 1)]}
        for row in rows
    ]


def seahorse_rows(
    rows: list[dict[str, str]],
    articles: dict[str, tuple[str, str]],
    sources: set[str],
    excluded: set[str],
) -> list[Row]:
    """Los pares de SEAHORSE de X, con el artículo como tema."""
    pairs = prepare_x.seahorse_pairs(rows, articles, sources, excluded)
    return [pair | {"topic": pair["group"]} for pair in pairs]


def inferes_rows(rows: list[dict[str, str]]) -> list[Row]:
    """Los pares de InferES de X, con su tema."""
    return [
        pair | {"topic": row["Topic"]}
        for pair, row in zip(prepare_x.inferes_pairs(rows), rows, strict=True)
    ]


def read_jsonl(path: Path) -> list[Row]:
    """Lee un fichero con una fila JSON por línea."""
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle]


def main() -> None:
    """Une, comprueba las fugas y escribe los ficheros y el manifiesto."""
    parser = argparse.ArgumentParser(description="Y01: datos del ciclo Y")
    parser.add_argument("--data-dir", type=Path, default=prepare_x.DEFAULT_DATA_DIR)
    args = parser.parse_args()
    data: Path = args.data_dir

    seahorse = {
        split: prepare_x.read_seahorse(data / "seahorse" / f"{split}.tsv")
        for split in ("train", "validation", "test")
    }
    wanted = {row["gem_id"] for rows in seahorse.values() for row in rows}
    articles = {
        **prepare_x.xlsum_articles(data / "xlsum_es", wanted),
        **prepare_x.mlsum_articles(data / "mlsum_es", wanted),
        **prepare_x.wiki_articles(data / "wiki_lingua_es" / "wikilingua_GEM_v2.tar.gz", wanted),
    }
    rates = {split: prepare_x.join_rates(rows, articles) for split, rows in seahorse.items()}
    failed = [
        (split, source)
        for split, by_source in rates.items()
        for source, rate in by_source.items()
        if rate["rate"] < prepare_x.MIN_JOIN_RATE
    ]
    if failed:
        raise ValueError(f"fuentes de SEAHORSE que no casan: {failed}")
    sources = set(prepare_x.SEAHORSE_SOURCES)

    dev_ids = {row["gem_id"] for row in seahorse["validation"]}
    exam_ids = {row["gem_id"] for row in seahorse["test"]}
    dev_seahorse = seahorse_rows(seahorse["validation"], articles, sources, set())
    exam_seahorse = seahorse_rows(seahorse["test"], articles, sources, set())

    parts = prepare.split(inferes.load_rows(prepare_x.INFERES_CSV, "train"))
    prepare.check_disjoint(parts)
    dev_inferes = inferes_rows(parts["validation"])
    # Del examen sellado de InferES solo salen huellas, para vigilar fugas.
    sealed = {prepare_x.text_key(row["Premise"]) for row in parts["exam"]}

    responses = read_jsonl(data / "ragtruth" / "response.jsonl")
    rt_sources = {s["source_id"]: s for s in read_jsonl(data / "ragtruth" / "source_info.jsonl")}
    shared = shared_sources(responses, rt_sources)
    rt_train = ragtruth_pairs(responses, rt_sources, "train", shared)
    rt_practice = [row for row in rt_train if is_practice(row["group"])]
    rt_test = ragtruth_pairs(responses, rt_sources, "test", set())

    memerag_es = prepare_x.memerag_pairs(data / "memerag" / "es.jsonl")
    guard = prepare_x.eu_pairs(prepare_x.EU_DEV)
    candidates = [
        *seahorse_rows(seahorse["train"], articles, sources, dev_ids | exam_ids),
        *inferes_rows(parts["train"]),
        *(row for row in rt_train if not is_practice(row["group"])),
    ]
    held_out = [*dev_seahorse, *dev_inferes, *rt_practice, *exam_seahorse]
    held_out += [*rt_test, *memerag_es, *guard]
    train = [join_passages(row) for row in drop_leaks(candidates, held_out, sealed)]

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    written = {
        "train": train,
        "dev_seahorse": with_fillers(dev_seahorse),
        "dev_inferes": with_fillers(dev_inferes),
        "dev_ragtruth": with_fillers(sample(rt_practice, PRACTICE_SENTENCES)),
        "exam_seahorse": with_fillers(exam_seahorse),
        "exam_memerag_es": memerag_es,
        "guard_eu": guard,
        "info_ragtruth": sample(rt_test, INFO_SENTENCES),
    }
    for name, rows in written.items():
        prepare_x.write_jsonl(OUT_DIR / f"{name}.jsonl", rows)
    manifest = {
        "join": rates,
        "ragtruth_sources_shared_with_test": len(shared),
        "dropped_for_leaks": len(candidates) - len(train),
        "parts": {name: prepare_x.describe(rows) for name, rows in written.items()},
    }
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    sys.stdout.write(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
