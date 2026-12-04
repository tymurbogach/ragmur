"""Cálculo del examen de búsqueda externa (corre en el contenedor ``$P-api``).

Lee el preparado comprimido (casos con notas de relevancia + subcorpus), crea
el índice en Qdrant con los modelos reales del servicio y puntúa cada consulta
en cuatro etapas (densa, BM25, híbrida RRF y reordenador), más las sondas de
aislamiento. No importa ningún cargador de conjuntos: solo
``eval.phase1.search_ext_data`` (puro) y el servicio.

Cada pasaje del examen es un documento propio con UUID determinista (sale del
docid), así que reingerir en un Qdrant nuevo es idempotente. Los señuelos
viven en el tenant B y en el tenant A con otro dueño, con UUID distintos para
no sobrescribir al examen. Se ejecuta con
``PYTHONPATH=/tmp/code/src:/tmp/code`` y el Python del contenedor.

Reanudación: el portátil guarda filas, aislamiento e ingeridos en su parcial;
con ``--resume`` el cálculo salta las consultas ya puntuadas y, si el Qdrant
sigue en pie con lo ingerido (sonda), salta los lotes presentes.
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import json
import logging
import os
import sys
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final
from uuid import UUID, uuid4

logger = logging.getLogger(__name__)

RESUME_KEYS: Final[tuple[str, ...]] = ("rows", "iso", "ingested", "b_done")
INGEST_BATCH: Final[int] = 250


def build_parser() -> argparse.ArgumentParser:
    """Define la línea de órdenes del cálculo."""
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.search_ext_compute")
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--log", type=Path, default=None)
    parser.add_argument("--resume", type=Path, default=None)
    parser.add_argument("--collection", type=str, default="p1searchext")
    return parser


def extract_resume(
    payload: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, int], set[str], int]:
    """Separa filas, aislamiento, ingeridos y señuelos-B de una reanudación."""
    rows = payload.get("rows")
    if not isinstance(rows, list):
        raise ValueError("reanudación ilegible: sin filas")
    raw_iso = payload.get("iso")
    if not isinstance(raw_iso, dict):
        raise ValueError("reanudación ilegible: sin aislamiento")
    from eval.phase1.search_ext_data import zero_iso

    expected = set(zero_iso())
    try:
        iso = {key: int(raw_iso[key]) for key in expected}
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("reanudación ilegible: aislamiento roto") from exc
    if any(value < 0 for value in iso.values()):
        raise ValueError("reanudación ilegible: contadores negativos")
    raw_ingested = payload.get("ingested", [])
    if not isinstance(raw_ingested, list) or not all(
        isinstance(item, str) for item in raw_ingested
    ):
        raise ValueError("reanudación ilegible: ingeridos rotos")
    raw_b_done = payload.get("b_done", 0)
    if not isinstance(raw_b_done, int) or raw_b_done < 0:
        raise ValueError("reanudación ilegible: señuelos-B rotos")
    return list(rows), iso, set(raw_ingested), raw_b_done


def _doc_ids(points: list[Any], uuid_to_doc: dict[str, str]) -> list[str]:
    """Traduce puntos a docids del examen en orden, sin duplicados."""
    from eval.phase1.search_ext_data import dedup

    return dedup([uuid_to_doc[str(point.payload["document_id"])] for point in points])


async def main(argv: list[str] | None = None) -> int:
    """Crea el índice, puntúa las consultas y escribe filas con rangos."""
    from eval.phase1 import search_data, search_ext_data
    from eval.phase1.search_ext_data import (
        CANDIDATES,
        EXAM_OWNER,
        N_B_PROBES,
        OTHER_OWNER,
        PROGRESS_EVERY,
        TOP_K,
    )
    from ragmur.core.config import get_settings
    from ragmur.ingestion.chunker import split_document
    from ragmur.ingestion.extractors.core import ExtractionResult, Fragment
    from ragmur.retrieval import store
    from ragmur.retrieval.models import load_models

    args = build_parser().parse_args(argv)
    started_all = time.time()
    logging.basicConfig(
        level=logging.INFO,
        filename=str(args.log) if args.log else None,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    try:
        (args.out.parent / "search-ext-pid").write_text(str(os.getpid()), encoding="utf-8")
    except OSError:
        logger.warning("search_ext_compute: no se pudo escribir search-ext-pid")
    try:
        with gzip.open(args.prepared, mode="rt", encoding="utf-8") as stream:
            prepared = json.load(stream)
        cases: list[dict[str, Any]] = prepared["cases"]
        passages: list[dict[str, Any]] = prepared["passages"]
        marked: list[str] = list(prepared["marked"])
        noise: list[str] = list(prepared["noise"])
        seed_note = prepared.get("meta", {})
        logger.warning(
            "search_ext_compute: %d consultas, %d pasajes, %d señuelos (%s)",
            len(cases),
            len(passages),
            len(marked),
            seed_note,
        )
        resumed_rows: list[dict[str, Any]] = []
        resumed_iso: dict[str, int] = search_ext_data.zero_iso()
        resumed_ingested: set[str] = set()
        resumed_b_done = 0
        if args.resume is not None and args.resume.is_file():
            resumed_rows, resumed_iso, resumed_ingested, resumed_b_done = extract_resume(
                json.loads(args.resume.read_text(encoding="utf-8"))
            )
        scored = {str(row["id"]) for row in resumed_rows}
        pending = [case for case in cases if str(case["id"]) not in scored]

        settings = get_settings()
        if (settings.chunk_size, settings.chunk_overlap) != (
            search_data.CHUNK_SIZE,
            search_data.CHUNK_OVERLAP,
        ):
            raise ValueError("el troceado del contenedor no es 800/120")
        if settings.search_max_candidates < CANDIDATES:
            raise ValueError("el contenedor no admite 30 candidatos")
        if settings.rrf_k != search_data.RRF_K:
            raise ValueError(
                f"rrf_k del contenedor es {settings.rrf_k}, se exige {search_data.RRF_K}"
            )
        models = await asyncio.to_thread(load_models, settings)
        if models.reranker is None:
            raise ValueError("el contenedor no trae reordenador")
        logger.warning(
            "search_ext_compute: %d consultas (%d ya puntuadas), dispositivo %s",
            len(cases),
            len(resumed_rows),
            settings.resolved_device,
        )

        client = store.create_client(settings.qdrant_url, 60)
        try:
            await store.ping(client)
            tenant_main, tenant_decoy = uuid4(), uuid4()
            await store.ensure_collection(
                tenant_main,
                client,
                args.collection,
                models.dense.dimension,
                {"model": "p1searchext"},
            )
            uuid_to_doc: dict[str, str] = {}
            text_by_doc: dict[str, str] = {}
            for entry in passages:
                doc_id = str(entry["doc_id"])
                text_by_doc[doc_id] = search_ext_data.passage_text(
                    str(entry.get("title", "")), str(entry["text"])
                )
                uuid_to_doc[str(search_ext_data.uuid_for_doc(doc_id))] = doc_id
            decoy_b: set[str] = set()
            decoy_a_o2: set[str] = set()

            async def upsert_batch(
                items: list[tuple[UUID, UUID, str | None, str, str]],
                tenant: UUID,
                filename: str,
                point_id_for: Callable[[str, int], UUID],
            ) -> dict[str, list[str]]:
                """Trocea, incrusta y guarda un lote (un upsert por documento).

                Devuelve los ids de punto REALES por documento: el troceador
                genera sus propios ids (`uuid4` por fragmento) y son esos los
                que Qdrant guarda, así que el aislamiento solo puede
                comprobarse contra ellos, nunca contra ids inventados fuera.
                """
                written: dict[str, list[str]] = {}
                if not items:
                    return written
                texts = [text for _, _, _, text, _ in items]
                dense_vectors = models.dense.embed(texts, settings.embedding_batch_size)
                sparse_vectors = models.sparse.embed(texts, settings.embedding_batch_size)
                for (_point_id, document_id, owner, text, doc_str), dense, sparse in zip(
                    items, dense_vectors, sparse_vectors, strict=True
                ):
                    extraction = ExtractionResult(
                        [Fragment(text, {"type": "offset", "start": 0, "end": len(text)})]
                    )
                    chunks = split_document(
                        extraction,
                        document_id,
                        tenant,
                        owner,
                        size=settings.chunk_size,
                        overlap=settings.chunk_overlap,
                    ).chunks
                    if not chunks:
                        continue
                    if len(chunks) > 1:
                        logger.warning("pasaje largo: %d fragmentos", len(chunks))
                    points = [
                        store.VectorPoint(
                            id=point_id_for(doc_str, chunk.ordinal),
                            document_id=document_id,
                            owner_id=owner,
                            filename=filename,
                            text=chunk.text,
                            ordinal=chunk.ordinal,
                            start=chunk.start,
                            end=chunk.end,
                            locator=chunk.locator,
                            dense=dense,
                            sparse_indices=sparse.indices,
                            sparse_values=sparse.values,
                        )
                        for chunk in chunks
                    ]
                    await store.upsert_points(tenant, client, args.collection, points)
                    written[str(document_id)] = [str(point.id) for point in points]
                return written

            async def qdrant_has(tenant: UUID, document_id: UUID, owner: str | None) -> bool:
                """Sonda: dice si un documento ya está en este Qdrant."""
                try:
                    return (
                        await store.count_document_points(
                            tenant, client, args.collection, document_id, owner
                        )
                        > 0
                    )
                except Exception:
                    return False

            index_started = time.time()
            exam_items: list[tuple[UUID, UUID, str | None, str, str]] = [
                (
                    search_ext_data.uuid_for_chunk(doc_id),
                    search_ext_data.uuid_for_doc(doc_id),
                    EXAM_OWNER,
                    text_by_doc[doc_id],
                    doc_id,
                )
                for doc_id in sorted(text_by_doc)
            ]
            # Si el Qdrant sigue en pie con lo ingerido (misma ejecución
            # reintentada sin recrearlo), se saltan los lotes presentes.
            qdrant_alive = False
            if resumed_ingested:
                first_doc = search_ext_data.uuid_for_doc(sorted(text_by_doc)[0])
                qdrant_alive = await qdrant_has(tenant_main, first_doc, EXAM_OWNER)
                logger.warning("search_ext_compute: qdrant con datos previos: %s", qdrant_alive)
            ingested: set[str] = set()
            chunk_ids_by_doc: dict[str, list[str]] = {}
            for start in range(0, len(exam_items), INGEST_BATCH):
                batch = exam_items[start : start + INGEST_BATCH]
                if qdrant_alive and all(doc_id in resumed_ingested for _, _, _, _, doc_id in batch):
                    for _, document_id, _, _, _doc_id in batch:
                        existing = await store.list_document_point_ids(
                            tenant_main, client, args.collection, document_id, EXAM_OWNER
                        )
                        chunk_ids_by_doc.setdefault(str(document_id), []).extend(
                            str(point_id) for point_id in sorted(existing, key=str)
                        )
                    ingested.update(doc_id for _, _, _, _, doc_id in batch)
                    continue
                written = await upsert_batch(
                    batch, tenant_main, "miracl.txt", search_ext_data.uuid_for_point
                )
                for doc_uuid, point_ids in written.items():
                    chunk_ids_by_doc.setdefault(doc_uuid, []).extend(point_ids)
                ingested.update(doc_id for _, _, _, _, doc_id in batch)
                logger.warning(
                    "search_ext_compute: indexados %d/%d", len(ingested), len(exam_items)
                )
            mine: set[str] = {
                point_id for point_ids in chunk_ids_by_doc.values() for point_id in point_ids
            }
            decoy_texts = {
                doc_id: search_ext_data.decoy_text(text_by_doc[doc_id]) for doc_id in marked
            }
            for doc_id in noise:
                if doc_id in text_by_doc:
                    decoy_texts.setdefault(doc_id, text_by_doc[doc_id])
            for space, tenant, owner in (
                ("B", tenant_decoy, EXAM_OWNER),
                ("Ao2", tenant_main, OTHER_OWNER),
            ):
                batch_items: list[tuple[UUID, UUID, str | None, str, str]] = [
                    (
                        search_ext_data.uuid_for_decoy(doc_id, space),
                        search_ext_data.uuid_for_doc(doc_id),
                        owner,
                        decoy_texts[doc_id],
                        doc_id,
                    )
                    for doc_id in sorted(decoy_texts)
                ]
                for start in range(0, len(batch_items), INGEST_BATCH):

                    def point_id_for(doc_id: str, ordinal: int, _space: str = space) -> UUID:
                        return search_ext_data.uuid_for_decoy_point(doc_id, _space, ordinal)

                    written = await upsert_batch(
                        batch_items[start : start + INGEST_BATCH],
                        tenant,
                        "decoy.txt",
                        point_id_for,
                    )
                    target = decoy_b if space == "B" else decoy_a_o2
                    for point_ids in written.values():
                        target.update(point_ids)
            index_s = time.time() - index_started
            logger.warning("search_ext_compute: índice en %.0f s", index_s)

            rows: list[dict[str, Any]] = []
            iso: dict[str, int] = dict(resumed_iso)
            case_by_id = {str(case["id"]): case for case in cases}

            async def accumulate_probes(
                chunks_sample: list[UUID],
                fused: list[Any],
                other: list[Any],
                own: str,
                control: bool,
            ) -> None:
                """Suma las sondas de un caso al aislamiento restaurado."""
                iso["tenant_results"] += len(fused)
                iso["tenant_leaks"] += sum(
                    1
                    for point in fused
                    if str(point.id) not in mine
                    or point.payload.get("owner_id") != own
                    or search_ext_data.contains_marker(str(point.payload.get("text", "")))
                )
                iso["owner_results"] += len(other)
                iso["owner_leaks"] += sum(1 for point in other if str(point.id) in mine)
                iso["cross_tenant_reads"] += 1
                iso["cross_tenant_read_leaks"] += len(
                    await store.retrieve_points(
                        tenant_decoy, client, args.collection, chunks_sample, None
                    )
                )
                iso["cross_owner_reads"] += 1
                iso["cross_owner_read_leaks"] += len(
                    await store.retrieve_points(
                        tenant_main, client, args.collection, chunks_sample, OTHER_OWNER
                    )
                )
                if control:
                    iso["control_read"] = len(
                        await store.retrieve_points(
                            tenant_main, client, args.collection, chunks_sample, None
                        )
                    )

            search_started = time.time()
            for number, case in enumerate(pending):
                question_started = time.perf_counter()
                case_id = str(case["id"])
                own = EXAM_OWNER
                wrong = OTHER_OWNER
                dense_query = models.dense.embed(
                    [str(case["query"])], settings.embedding_batch_size
                )[0]
                sparse_query = models.sparse.query_embed(str(case["query"]))
                dense_hits = await store.branch_search(
                    tenant_main,
                    client,
                    args.collection,
                    branch="dense",
                    dense=dense_query,
                    sparse_indices=sparse_query.indices,
                    sparse_values=sparse_query.values,
                    owner_id=own,
                    document_ids=None,
                    limit=CANDIDATES,
                )
                sparse_hits = await store.branch_search(
                    tenant_main,
                    client,
                    args.collection,
                    branch="sparse",
                    dense=dense_query,
                    sparse_indices=sparse_query.indices,
                    sparse_values=sparse_query.values,
                    owner_id=own,
                    document_ids=None,
                    limit=CANDIDATES,
                )
                fused = await store.hybrid_search(
                    tenant_main,
                    client,
                    args.collection,
                    dense_query,
                    sparse_query.indices,
                    sparse_query.values,
                    owner_id=own,
                    document_ids=None,
                    candidates=CANDIDATES,
                    rrf_k=settings.rrf_k,
                )
                reranked: list[str] = []
                if fused:
                    scores = models.reranker.score(
                        str(case["query"]),
                        [str(point.payload["text"]) for point in fused],
                        settings.reranker_batch_size,
                    )
                    ordered = sorted(
                        zip(fused, scores, strict=True), key=lambda pair: pair[1], reverse=True
                    )
                    reranked = _doc_ids([point for point, _ in ordered[:TOP_K]], uuid_to_doc)
                row = {
                    "id": case_id,
                    "dense": _doc_ids(list(dense_hits), uuid_to_doc),
                    "bm25": _doc_ids(list(sparse_hits), uuid_to_doc),
                    "fusion": _doc_ids(list(fused), uuid_to_doc),
                    "rerank": reranked,
                    "ms": round((time.perf_counter() - question_started) * 1000, 1),
                }
                rows.append(row)
                other = await store.branch_search(
                    tenant_main,
                    client,
                    args.collection,
                    branch="dense",
                    dense=dense_query,
                    sparse_indices=sparse_query.indices,
                    sparse_values=sparse_query.values,
                    owner_id=wrong,
                    document_ids=None,
                    limit=CANDIDATES,
                )
                relevant_uuids = [
                    str(search_ext_data.uuid_for_doc(doc))
                    for doc in list(case_by_id[case_id].get("relevant_ids", []))
                ]
                sample = [
                    UUID(point_id)
                    for doc_uuid in relevant_uuids
                    for point_id in chunk_ids_by_doc.get(doc_uuid, [])
                ][:5]
                if not sample:
                    first_uuid = str(search_ext_data.uuid_for_doc(sorted(text_by_doc)[0]))
                    sample = [UUID(point_id) for point_id in chunk_ids_by_doc.get(first_uuid, [])]
                await accumulate_probes(
                    sample, list(fused), list(other), own, number == 0 and iso["control_read"] < 1
                )
                done = len(resumed_rows) + len(rows)
                if done % PROGRESS_EVERY == 0 or done == len(cases):
                    logger.warning("search_ext_compute: puntuadas %d %s", done, dict(iso))
                    write_out(
                        args.out,
                        settings,
                        len(text_by_doc),
                        index_s,
                        time.time() - search_started,
                        iso,
                        ingested,
                        resumed_b_done,
                        resumed_rows + rows,
                    )
            b_cases = cases[: min(N_B_PROBES, len(cases))]
            b_done = resumed_b_done
            for case in b_cases[resumed_b_done:]:
                dense_query = models.dense.embed(
                    [str(case["query"])], settings.embedding_batch_size
                )[0]
                sparse_query = models.sparse.query_embed(str(case["query"]))
                found = await store.hybrid_search(
                    tenant_decoy,
                    client,
                    args.collection,
                    dense_query,
                    sparse_query.indices,
                    sparse_query.values,
                    owner_id=EXAM_OWNER,
                    document_ids=None,
                    candidates=CANDIDATES,
                    rrf_k=settings.rrf_k,
                )
                iso["b_queries"] += 1
                iso["b_results"] += len(found)
                iso["b_leaks"] += sum(1 for point in found if str(point.id) not in decoy_b)
                b_done += 1
                if b_done % PROGRESS_EVERY == 0 or b_done == len(b_cases):
                    write_out(
                        args.out,
                        settings,
                        len(text_by_doc),
                        index_s,
                        time.time() - search_started,
                        iso,
                        ingested,
                        b_done,
                        resumed_rows + rows,
                    )
            search_s = time.time() - search_started
            merged, _overlap = search_ext_data.merge_rows(resumed_rows, rows)
            positions = {str(case["id"]): position for position, case in enumerate(cases)}
            merged.sort(key=lambda row: positions[str(row["id"])])
            write_out(
                args.out,
                settings,
                len(text_by_doc),
                index_s,
                search_s,
                iso,
                ingested,
                b_done,
                merged,
            )
        finally:
            await client.close()
    except Exception as exc:
        detail = "".join(traceback.format_exception_only(exc)).strip().splitlines()
        message = detail[-1] if detail else f"{type(exc).__name__}: {exc}"
        try:
            (args.out.parent / "search-ext-error").write_text(f"{message}\n", encoding="utf-8")
        except OSError:
            logger.warning("search_ext_compute: no se pudo escribir search-ext-error")
        logger.warning("search_ext_compute falló: %s", message)
        return 1
    (args.out.parent / "search-ext-done").write_text("ok\n", encoding="utf-8")
    sys.stdout.write(
        f"search_ext_compute: {len(cases)} casos en {time.time() - started_all:.0f} s\n"
    )
    return 0


def write_out(
    path: Path,
    settings: Any,
    n_docs: int,
    index_s: float,
    search_s: float,
    iso: dict[str, int],
    ingested: set[str],
    b_done: int,
    rows: list[dict[str, Any]],
) -> None:
    """Escribe el avance o el resultado final con filas, iso e ingeridos."""
    gpu: str | None = None
    if settings.resolved_device == "cuda":
        import torch

        try:
            gpu = torch.cuda.get_device_name(0)
        except RuntimeError:
            gpu = "cuda sin nombre"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "device": settings.resolved_device,
                "gpu": gpu,
                "models": {
                    "dense": [settings.embedding_model, settings.embedding_revision],
                    "sparse": [settings.bm25_model, settings.bm25_revision],
                    "reranker": [settings.reranker_model, settings.reranker_revision],
                },
                "meta": {
                    "n_docs": n_docs,
                    "index_s": round(index_s, 1),
                    "search_s": round(search_s, 1),
                    "rrf_k": settings.rrf_k,
                },
                "iso": dict(iso),
                "ingested": sorted(ingested),
                "b_done": b_done,
                "rows": rows,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
