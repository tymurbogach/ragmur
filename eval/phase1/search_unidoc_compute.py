"""Cálculo de UniDoc-Bench (corre en el contenedor de cálculo con GPU).

Lee el preparado (casos con páginas de evidencia + lista de PDF), ingiere cada
PDF por el pipeline REAL del servicio (el mismo `extract_pdf` y el mismo
`Indexer.index`, con los límites de la configuración sin tocar) y aplica las
comprobaciones R05a adaptadas a cada PDF. Después puntúa cada pregunta en
cuatro etapas (densa, BM25, híbrida RRF y reordenador) y suma las sondas de
aislamiento, como el motor `search_ext_compute`.

Reanudación: el portátil guarda filas y aislamiento en su parcial; con
`--resume` el cálculo salta las preguntas ya puntuadas. La ingesta se repite
entera (es idempotente: el indexador limpia antes de escribir).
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
from pathlib import Path
from typing import Any, Final
from uuid import UUID, uuid4

logger = logging.getLogger(__name__)

EMBED_BATCH: Final[int] = 64


def build_parser() -> argparse.ArgumentParser:
    """Define la línea de órdenes del cálculo."""
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.search_unidoc_compute")
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--pdf-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--log", type=Path, default=None)
    parser.add_argument("--resume", type=Path, default=None)
    return parser


async def main(argv: list[str] | None = None) -> int:
    """Ingiere los PDF, puntúa las preguntas y escribe filas con rangos."""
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
        logger.warning("search_unidoc_compute: no se pudo escribir search-ext-pid")
    # El pid y el log van ANTES de las importaciones pesadas (torch): aunque
    # el arranque tarde, la vigilancia del portátil ya ve señales de vida y
    # no declara el cálculo muerto. Que todo importe ya lo comprobó el
    # portátil (`ensure_compute_imports`) justo tras copiar el código.
    from eval.external import unidoc_sample
    from eval.phase1 import search_data, search_ext_compute, search_ext_data
    from eval.phase1.pdf_ingest import (
        CONTROL_RATIO_MAX,
        EXTRACTED_FRACTION_MIN,
        control_ratio,
        has_mojibake,
        locator_error,
    )
    from eval.phase1.search_ext_data import (
        CANDIDATES,
        EXAM_OWNER,
        N_B_PROBES,
        N_MARKED_DECOYS,
        N_NOISE_DECOYS,
        OTHER_OWNER,
        PROGRESS_EVERY,
        TOP_K,
    )
    from ragmur.core.config import get_settings
    from ragmur.ingestion.indexer import Indexer
    from ragmur.retrieval import store
    from ragmur.retrieval.models import load_models

    try:
        with gzip.open(args.prepared, mode="rt", encoding="utf-8") as stream:
            prepared = json.load(stream)
        cases: list[dict[str, Any]] = prepared["cases"]
        pdfs: dict[str, list[str]] = prepared["pdfs"]
        logger.warning(
            "search_unidoc_compute: %d preguntas, %d PDF (%s)",
            len(cases),
            sum(len(names) for names in pdfs.values()),
            prepared.get("meta", {}),
        )
        resumed_rows: list[dict[str, Any]] = []
        resumed_iso: dict[str, int] = search_ext_data.zero_iso()
        _resumed_ingested: set[str] = set()
        resumed_b_done = 0
        if args.resume is not None and args.resume.is_file():
            resumed_rows, resumed_iso, _resumed_ingested, resumed_b_done = (
                search_ext_compute.extract_resume(
                    json.loads(args.resume.read_text(encoding="utf-8"))
                )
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
            "search_unidoc_compute: %d preguntas (%d ya puntuadas), dispositivo %s",
            len(cases),
            len(resumed_rows),
            settings.resolved_device,
        )

        client = store.create_client(settings.qdrant_url, 60)
        try:
            await store.ping(client)
            tenant_main, tenant_decoy = uuid4(), uuid4()
            # La colección la crea el propio Indexer (el camino real del
            # servicio): es desechable porque el Qdrant es desechable.
            collection = settings.qdrant_collection
            indexer = Indexer(client, models, settings)
            uuid_to_doc: dict[str, str] = {}
            doc_of_uuid: dict[str, str] = {}
            for domain in sorted(pdfs):
                for name in sorted(pdfs[domain]):
                    doc_id = f"{domain}/{Path(name).stem}"
                    doc_uuid = search_ext_data.uuid_for_doc(f"unidoc:{doc_id}")
                    uuid_to_doc[str(doc_uuid)] = doc_id
                    doc_of_uuid[doc_id] = str(doc_uuid)
            gt_by_case = {str(case["id"]): set(case["gt_pages"]) for case in cases}
            evidence_by_doc: dict[str, set[str]] = {}
            for pages in gt_by_case.values():
                for page in pages:
                    evidence_by_doc.setdefault(_doc_of_page(page), set()).add(page)

            index_started = time.time()
            pdf_rows: list[dict[str, Any]] = []
            chunk_ids_by_doc: dict[str, list[str]] = {}
            page_of_point: dict[str, tuple[str, int]] = {}
            text_of_evidence: list[tuple[str, int, str]] = []
            other_point_ids: list[str] = []
            ingested: set[str] = set()
            for domain in sorted(pdfs):
                for name in sorted(pdfs[domain]):
                    doc_id = f"{domain}/{Path(name).stem}"
                    observation = await _ingest_pdf(
                        args.pdf_root,
                        doc_id,
                        name,
                        indexer,
                        settings,
                        client,
                        collection,
                        tenant_main,
                        doc_of_uuid[doc_id],
                        locator_error,
                        has_mojibake,
                        control_ratio,
                        CONTROL_RATIO_MAX,
                        EXTRACTED_FRACTION_MIN,
                    )
                    pdf_rows.append(observation)
                    doc_uuid = UUID(doc_of_uuid[doc_id])
                    point_ids = await store.list_document_point_ids(
                        tenant_main, client, collection, doc_uuid, EXAM_OWNER
                    )
                    ordered_ids = sorted(str(point_id) for point_id in point_ids)
                    chunk_ids_by_doc[doc_of_uuid[doc_id]] = ordered_ids
                    ingested.add(doc_id)
                    if observation["verdict"] == "ready" and ordered_ids:
                        points = await store.retrieve_points(
                            tenant_main,
                            client,
                            collection,
                            [UUID(point_id) for point_id in ordered_ids],
                            EXAM_OWNER,
                        )
                        evidence_pages = evidence_by_doc.get(doc_id, set())
                        for point in points:
                            page = unidoc_sample.locator_page(point.payload.get("locator"))
                            text = point.payload.get("text", "")
                            if page is None or not isinstance(text, str):
                                continue
                            page_of_point[str(point.id)] = (doc_id, page)
                            if unidoc_sample.page_id(doc_id, page) in evidence_pages:
                                text_of_evidence.append((doc_id, page, text))
                            else:
                                other_point_ids.append(str(point.id))
                    logger.warning(
                        "search_unidoc_compute: %s %s (%d/%d)",
                        observation["verdict"],
                        doc_id,
                        len(ingested),
                        sum(len(names) for names in pdfs.values()),
                    )
            index_s = time.time() - index_started
            logger.warning("search_unidoc_compute: índice en %.0f s", index_s)
            mine = {point_id for ids in chunk_ids_by_doc.values() for point_id in ids}
            noise_ids = sorted(other_point_ids, key=lambda pid: page_of_point[pid])[:N_NOISE_DECOYS]
            noise_points = (
                await store.retrieve_points(
                    tenant_main,
                    client,
                    collection,
                    [UUID(pid) for pid in noise_ids],
                    EXAM_OWNER,
                )
                if noise_ids
                else []
            )
            text_of_noise = [
                (
                    page_of_point[str(point.id)][0],
                    page_of_point[str(point.id)][1],
                    str(point.payload.get("text", "")),
                )
                for point in noise_points
            ]
            decoy_b = await _index_decoys(
                text_of_evidence,
                text_of_noise,
                tenant_main,
                tenant_decoy,
                settings,
                models,
                client,
                collection,
                unidoc_sample,
                search_ext_compute,
                search_ext_data,
                N_MARKED_DECOYS,
                N_NOISE_DECOYS,
                EXAM_OWNER,
                OTHER_OWNER,
            )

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
                        tenant_decoy, client, collection, chunks_sample, None
                    )
                )
                iso["cross_owner_reads"] += 1
                iso["cross_owner_read_leaks"] += len(
                    await store.retrieve_points(
                        tenant_main, client, collection, chunks_sample, OTHER_OWNER
                    )
                )
                if control:
                    iso["control_read"] = len(
                        await store.retrieve_points(
                            tenant_main, client, collection, chunks_sample, None
                        )
                    )

            search_started = time.time()
            for number, case in enumerate(pending):
                question_started = time.perf_counter()
                case_id = str(case["id"])
                own = EXAM_OWNER
                wrong = OTHER_OWNER
                dense_query = models.dense.embed(
                    [str(case["question"])], settings.embedding_batch_size
                )[0]
                sparse_query = models.sparse.query_embed(str(case["question"]))
                dense_hits = await store.branch_search(
                    tenant_main,
                    client,
                    collection,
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
                    collection,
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
                    collection,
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
                        str(case["question"]),
                        [str(point.payload["text"]) for point in fused],
                        settings.reranker_batch_size,
                    )
                    ordered = sorted(
                        zip(fused, scores, strict=True), key=lambda pair: pair[1], reverse=True
                    )
                    reranked = _page_ids(
                        [point for point, _ in ordered[:TOP_K]], uuid_to_doc, unidoc_sample
                    )
                row = {
                    "id": case_id,
                    "dense": _page_ids(list(dense_hits), uuid_to_doc, unidoc_sample),
                    "bm25": _page_ids(list(sparse_hits), uuid_to_doc, unidoc_sample),
                    "fusion": _page_ids(list(fused), uuid_to_doc, unidoc_sample),
                    "rerank": reranked,
                    "ms": round((time.perf_counter() - question_started) * 1000, 1),
                }
                rows.append(row)
                other = await store.branch_search(
                    tenant_main,
                    client,
                    collection,
                    branch="dense",
                    dense=dense_query,
                    sparse_indices=sparse_query.indices,
                    sparse_values=sparse_query.values,
                    owner_id=wrong,
                    document_ids=None,
                    limit=CANDIDATES,
                )
                doc_key = doc_of_uuid.get(str(case_by_id[case_id].get("doc_id", "")))
                sample = [UUID(point_id) for point_id in chunk_ids_by_doc.get(str(doc_key), [])][:5]
                if not sample:
                    first_uuid = next(iter(chunk_ids_by_doc.values()), [])
                    sample = [UUID(point_id) for point_id in first_uuid[:5]]
                await accumulate_probes(
                    sample, list(fused), list(other), own, number == 0 and iso["control_read"] < 1
                )
                done = len(resumed_rows) + len(rows)
                if done % PROGRESS_EVERY == 0 or done == len(cases):
                    logger.warning("search_unidoc_compute: puntuadas %d %s", done, dict(iso))
                    _write_out(
                        args.out,
                        settings,
                        sum(len(names) for names in pdfs.values()),
                        index_s,
                        time.time() - search_started,
                        iso,
                        ingested,
                        resumed_b_done,
                        resumed_rows + rows,
                        pdf_rows,
                    )
            b_cases = cases[: min(N_B_PROBES, len(cases))]
            b_done = resumed_b_done
            for case in b_cases[resumed_b_done:]:
                dense_query = models.dense.embed(
                    [str(case["question"])], settings.embedding_batch_size
                )[0]
                sparse_query = models.sparse.query_embed(str(case["question"]))
                found = await store.hybrid_search(
                    tenant_decoy,
                    client,
                    collection,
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
                    _write_out(
                        args.out,
                        settings,
                        sum(len(names) for names in pdfs.values()),
                        index_s,
                        time.time() - search_started,
                        iso,
                        ingested,
                        b_done,
                        resumed_rows + rows,
                        pdf_rows,
                    )
            search_s = time.time() - search_started
            merged, _overlap = search_ext_data.merge_rows(resumed_rows, rows)
            positions = {str(case["id"]): position for position, case in enumerate(cases)}
            merged.sort(key=lambda row: positions[str(row["id"])])
            _write_out(
                args.out,
                settings,
                sum(len(names) for names in pdfs.values()),
                index_s,
                search_s,
                iso,
                ingested,
                b_done,
                merged,
                pdf_rows,
            )
        finally:
            await client.close()
    except Exception as exc:
        detail = "".join(traceback.format_exception_only(exc)).strip().splitlines()
        message = detail[-1] if detail else f"{type(exc).__name__}: {exc}"
        try:
            (args.out.parent / "search-ext-error").write_text(f"{message}\n", encoding="utf-8")
        except OSError:
            logger.warning("search_unidoc_compute: no se pudo escribir search-ext-error")
        logger.warning("search_unidoc_compute falló: %s", message)
        return 1
    (args.out.parent / "search-ext-done").write_text("ok\n", encoding="utf-8")
    sys.stdout.write(
        f"search_unidoc_compute: {len(cases)} casos en {time.time() - started_all:.0f} s\n"
    )
    return 0


def _doc_of_page(page_id: str) -> str:
    """Documento (`dominio/doc`) de un id de página de evidencia."""
    parts = page_id.split("/")
    if len(parts) != 3:
        raise ValueError(f"id de página inesperado: {page_id!r}")
    return "/".join(parts[:2])


def _page_ids(points: list[Any], uuid_to_doc: dict[str, str], unidoc_sample: Any) -> list[str]:
    """Traduce puntos a ids de página en orden, quitando duplicados."""
    from eval.phase1.search_ext_data import dedup

    page_ids: list[str] = []
    for point in points:
        doc_id = uuid_to_doc.get(str(point.payload["document_id"]))
        page = unidoc_sample.locator_page(point.payload.get("locator"))
        if doc_id is None or page is None:
            continue
        page_ids.append(unidoc_sample.page_id(doc_id, page))
    return dedup(page_ids)


async def _ingest_pdf(
    pdf_root: Path,
    doc_id: str,
    name: str,
    indexer: Any,
    settings: Any,
    client: Any,
    collection: str,
    tenant: UUID,
    doc_uuid_str: str,
    locator_error: Any,
    has_mojibake: Any,
    control_ratio: Any,
    control_max: float,
    extracted_min: float,
) -> dict[str, Any]:
    """Ingiere un PDF por el pipeline real y aplica las comprobaciones R05a."""
    from eval.phase1.search_ext_data import EXAM_OWNER
    from ragmur.ingestion.extractors.core import (
        ExtractionError,
        UnsupportedDocumentError,
        extract_pdf,
    )
    from ragmur.retrieval import store

    started = time.perf_counter()
    path = pdf_root / name
    base = {"domain": doc_id.split("/")[0], "pdf": f"{doc_id}.pdf"}
    try:
        extraction = extract_pdf(
            path,
            settings.max_extracted_chars,
            settings.max_pdf_pages,
            settings.pdf_min_chars_per_page,
        )
    except UnsupportedDocumentError as exc:
        return {
            **base,
            "pages": 0,
            "chunks": 0,
            "seconds": round(time.perf_counter() - started, 1),
            "indexed_chars": 0,
            "extracted_chars": 0,
            "verdict": "unsupported",
            "reason": str(exc)[:300],
        }
    except ExtractionError as exc:
        return {
            **base,
            "pages": 0,
            "chunks": 0,
            "seconds": round(time.perf_counter() - started, 1),
            "indexed_chars": 0,
            "extracted_chars": 0,
            "verdict": "unsupported",
            "reason": str(exc)[:300],
        }
    pages = extraction.page_count or 0
    for fragment in extraction.fragments:
        problem = locator_error(fragment.locator, pages)
        if problem is not None:
            return {
                **base,
                "pages": pages,
                "chunks": 0,
                "seconds": round(time.perf_counter() - started, 1),
                "indexed_chars": 0,
                "extracted_chars": sum(len(part.text) for part in extraction.fragments),
                "verdict": "fail",
                "reason": problem[:300],
            }
    doc_uuid = UUID(doc_uuid_str)
    try:
        await indexer.index(tenant, doc_uuid, EXAM_OWNER, Path(name).name, extraction)
        before = await store.count_document_points(tenant, client, collection, doc_uuid, EXAM_OWNER)
        await indexer.index(tenant, doc_uuid, EXAM_OWNER, Path(name).name, extraction)
        after = await store.count_document_points(tenant, client, collection, doc_uuid, EXAM_OWNER)
    except Exception as exc:
        return {
            **base,
            "pages": pages,
            "chunks": 0,
            "seconds": round(time.perf_counter() - started, 1),
            "indexed_chars": 0,
            "extracted_chars": sum(len(part.text) for part in extraction.fragments),
            "verdict": "fail",
            "reason": f"error al indexar: {exc}"[:300],
        }
    if before != after:
        return {
            **base,
            "pages": pages,
            "chunks": before,
            "seconds": round(time.perf_counter() - started, 1),
            "indexed_chars": 0,
            "extracted_chars": sum(len(part.text) for part in extraction.fragments),
            "verdict": "fail",
            "reason": f"la reingesta duplicó puntos: {before} frente a {after}",
        }
    point_ids = await store.list_document_point_ids(
        tenant, client, collection, doc_uuid, EXAM_OWNER
    )
    points = await store.retrieve_points(tenant, client, collection, sorted(point_ids), EXAM_OWNER)
    texts = [str(point.payload.get("text", "")) for point in points]
    for text in texts:
        if has_mojibake(text):
            return {
                **base,
                "pages": pages,
                "chunks": len(texts),
                "seconds": round(time.perf_counter() - started, 1),
                "indexed_chars": sum(len(text) for text in texts),
                "extracted_chars": sum(len(part.text) for part in extraction.fragments),
                "verdict": "fail",
                "reason": "texto con marcadores de mojibake",
            }
        if control_ratio(text) > control_max:
            return {
                **base,
                "pages": pages,
                "chunks": len(texts),
                "seconds": round(time.perf_counter() - started, 1),
                "indexed_chars": sum(len(text) for text in texts),
                "extracted_chars": sum(len(part.text) for part in extraction.fragments),
                "verdict": "fail",
                "reason": "controles por encima del 1 %",
            }
    indexed_chars = sum(len(text) for text in texts)
    extracted_chars = sum(len(part.text) for part in extraction.fragments)
    diagnostic = "; ".join(extraction.warnings)
    if indexed_chars < int(extracted_min * extracted_chars) and not diagnostic:
        return {
            **base,
            "pages": pages,
            "chunks": len(texts),
            "seconds": round(time.perf_counter() - started, 1),
            "indexed_chars": indexed_chars,
            "extracted_chars": extracted_chars,
            "verdict": "fail",
            "reason": f"solo {indexed_chars} caracteres indexados de {extracted_chars}",
        }
    return {
        **base,
        "pages": pages,
        "chunks": len(texts),
        "seconds": round(time.perf_counter() - started, 1),
        "indexed_chars": indexed_chars,
        "extracted_chars": extracted_chars,
        "verdict": "ready",
        "reason": diagnostic[:300],
    }


async def _index_decoys(
    evidence: list[tuple[str, int, str]],
    other: list[tuple[str, int, str]],
    tenant_main: UUID,
    tenant_decoy: UUID,
    settings: Any,
    models: Any,
    client: Any,
    collection: str,
    unidoc_sample: Any,
    search_ext_compute: Any,
    search_ext_data: Any,
    n_marked: int,
    n_noise: int,
    exam_owner: str,
    other_owner: str,
) -> set[str]:
    """Copias marcadas de páginas de evidencia (más ruido) en B y en A/o2."""
    from ragmur.retrieval import store

    marked = sorted(evidence)[:n_marked]
    noise = sorted(other)[:n_noise]
    texts = [f"{text}\n\n{search_ext_data.DECOY_MARKER}" for _, _, text in [*marked, *noise]]
    dense_all: list[list[float]] = []
    sparse_all: list[Any] = []
    for start in range(0, len(texts), EMBED_BATCH):
        batch = texts[start : start + EMBED_BATCH]
        dense_all.extend(models.dense.embed(batch, settings.embedding_batch_size))
        sparse_all.extend(models.sparse.embed(batch, settings.embedding_batch_size))
    decoy_b: set[str] = set()
    entries = [*marked, *noise]
    for space, tenant, owner in (
        ("B", tenant_decoy, exam_owner),
        ("Ao2", tenant_main, other_owner),
    ):
        points = [
            store.VectorPoint(
                id=search_ext_data.uuid_for_decoy_point(doc_id, space, ordinal),
                document_id=search_ext_data.uuid_for_doc(f"unidoc:{doc_id}"),
                owner_id=owner,
                filename="decoy.txt",
                text=text,
                ordinal=ordinal,
                start=0,
                end=len(text),
                locator={"type": "page", "start": page, "end": page},
                dense=dense,
                sparse_indices=sparse.indices,
                sparse_values=sparse.values,
            )
            for (doc_id, page, _), text, dense, sparse, ordinal in zip(
                entries, texts, dense_all, sparse_all, range(len(entries)), strict=True
            )
        ]
        # Qdrant exige un solo documento y dueño por lote: se agrupa antes
        # de partir por tamaño, como el motor `search_ext_compute`.
        grouped: dict[tuple[str, str | None], list[Any]] = {}
        for point in points:
            grouped.setdefault((str(point.document_id), point.owner_id), []).append(point)
        for group in grouped.values():
            for sub_batch in search_ext_compute.split_points_for_upsert(group):
                await store.upsert_points(tenant, client, collection, sub_batch)
        if space == "B":
            decoy_b.update(str(point.id) for point in points)
    return decoy_b


def _write_out(
    path: Path,
    settings: Any,
    n_docs: int,
    index_s: float,
    search_s: float,
    iso: dict[str, int],
    ingested: set[str],
    b_done: int,
    rows: list[dict[str, Any]],
    pdf_rows: list[dict[str, Any]],
) -> None:
    """Escribe el avance o el resultado final con filas, iso y tabla de PDF."""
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
                "pdf_rows": pdf_rows,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
