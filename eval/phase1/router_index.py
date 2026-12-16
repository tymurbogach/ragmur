"""Construye el índice del ciclo J. Corre dentro del contenedor de cálculo en Skynet.

Cada párrafo ``X#Y`` entra por el troceador y los modelos reales de `core` como
un documento propio. Los ids son deterministas y el avance se guarda por lote,
así que una ejecución cortada se reanuda donde quedó.
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import json
import logging
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Final
from uuid import UUID

from eval.phase1.router_common import (
    COLLECTION,
    DECOY_PREFIX,
    SPACES,
    document_id,
    point_id,
)
from eval.phase1.search_ext_compute import chunk_and_embed, split_points_for_upsert
from eval.phase1.search_ext_data import decoy_text, passage_text

logger = logging.getLogger(__name__)

BATCH: Final = 512
UPSERT_CONCURRENCY: Final = 24


def batches(path: Path, size: int) -> Iterator[list[dict[str, Any]]]:
    batch: list[dict[str, Any]] = []
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        for line in stream:
            batch.append(json.loads(line))
            if len(batch) == size:
                yield batch
                batch = []
    if batch:
        yield batch


async def index_rows(
    rows: list[tuple[str, str]],
    space: str,
    client: Any,
    settings: Any,
    models: Any,
) -> int:
    """Trocea, incrusta y guarda pares ``(docid, texto)``. Devuelve los fragmentos."""
    from ragmur.ingestion.chunker import split_document
    from ragmur.retrieval import store

    tenant, owner = SPACES[space]
    items: list[tuple[UUID, UUID, str | None, str, str]] = [
        (point_id(docid, space, 0), document_id(docid, space), owner, text, docid)
        for docid, text in rows
    ]
    embedded = await chunk_and_embed(items, tenant, settings, models, split_document)
    prefix = "" if space == "main" else DECOY_PREFIX
    points = [
        store.VectorPoint(
            id=point_id(docid, space, chunk.ordinal),
            document_id=doc_uuid,
            owner_id=owner,
            filename=f"{prefix}{docid}",
            text=chunk.text,
            ordinal=chunk.ordinal,
            start=chunk.start,
            end=chunk.end,
            locator=chunk.locator,
            dense=dense,
            sparse_indices=sparse.indices,
            sparse_values=sparse.values,
        )
        for doc_uuid, _owner, docid, chunk, dense, sparse in embedded
    ]
    # `upsert_points` exige un documento por petición: se agrupan y se envían en paralelo.
    by_document: dict[UUID, list[Any]] = {}
    for point in points:
        by_document.setdefault(point.document_id, []).append(point)
    gate = asyncio.Semaphore(UPSERT_CONCURRENCY)

    async def save(group: list[Any]) -> None:
        async with gate:
            for sub_batch in split_points_for_upsert(group):
                await store.upsert_points(tenant, client, COLLECTION, sub_batch)

    await asyncio.gather(*(save(group) for group in by_document.values()))
    return len(points)


async def run(data: Path) -> None:
    from ragmur.core.config import get_settings
    from ragmur.retrieval import store
    from ragmur.retrieval.models import load_models

    settings = get_settings()
    models = await asyncio.to_thread(load_models, settings)
    client = store.create_client(settings.qdrant_url, 120)
    progress = data / "index-batches-done"
    done = int(progress.read_text()) if progress.is_file() else 0
    decoys = set(json.loads((data / "decoys.json").read_text(encoding="utf-8")))
    started = time.time()
    seen = 0
    try:
        for space in SPACES:
            await store.ensure_collection(
                SPACES[space][0],
                client,
                COLLECTION,
                models.dense.dimension,
                {"model": "ragmur-cycle-j"},
            )
        decoy_rows: list[tuple[str, str]] = []
        for number, batch in enumerate(batches(data / "passages.jsonl.gz", BATCH)):
            rows = [(str(row["docid"]), passage_text(row["title"], row["text"])) for row in batch]
            decoy_rows += [(docid, decoy_text(text)) for docid, text in rows if docid in decoys]
            if number < done:
                continue
            await index_rows(rows, "main", client, settings, models)
            progress.write_text(str(number + 1))
            seen += len(rows)
            if number % 10 == 0:
                rate = seen / max(time.time() - started, 1e-6)
                logger.warning("indexados %d párrafos (%.0f/s)", (number + 1) * BATCH, rate)
        if len(decoy_rows) != len(decoys):
            raise ValueError(f"{len(decoy_rows)} señuelos encontrados de {len(decoys)}")
        for space in ("tenant_b", "owner_o2"):
            await index_rows(decoy_rows, space, client, settings, models)
    finally:
        await client.close()
    logger.warning("índice terminado en %.0f s", time.time() - started)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.router_index")
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.WARNING, filename=str(args.log), format="%(asctime)s %(message)s"
    )
    logging.getLogger("eval.phase1.search_ext_compute").setLevel(logging.ERROR)
    try:
        asyncio.run(run(args.data))
    except Exception as exc:
        logger.exception("el índice falló")
        (args.data / "index-error").write_text(f"{type(exc).__name__}: {exc}\n")
        return 1
    (args.data / "index-done").write_text("ok\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
