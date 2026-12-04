"""Cálculo pilot sobre Skynet (corre en el contenedor ``$P-api``).

Mide cuánto cuesta cada examen largo antes de lanzarlo, con los modelos
reales del servicio (bge-m3, BM25, reordenador bge-reranker-v2-m3 y NLI
mDeBERTa) y el pipeline real de ingesta (extraer, trocear, incrustar y
guardar). No importa ningún cargador de conjuntos: el portátil prepara
ficheros pequeños y este cálculo solo lee esos preparados.

Fases:
- A: 5.000 pasajes MIRACL-es (incrustar + guardar), ritmo por pasaje.
- B: 300 documentos largos MLDR-es por el troceador real, ritmo por chunk.
- C: 50 PDF reales por el pipeline real (extraer, trocear, incrustar,
  guardar), segundos y páginas y chunks por PDF.
- D: completar hasta ~20.000 pasajes, latencia híbrida con reordenador
  sobre 100 consultas y tiempo de verificación NLI de 100 pares.

Se ejecuta con ``PYTHONPATH=/tmp/code/src:/tmp/code`` y el Python del
contenedor. Al terminar escribe la salida y el marcador ``pilot-done``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import time
import traceback
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

logger = logging.getLogger(__name__)

N_MIRACL_TIMED = 5000
N_MIRACL_INDEXED = 20000
N_QUERIES = 100
N_NLI_PAIRS = 100
N_DECOY = 20
CANDIDATES = 30
TOP_K = 10
NLI_BATCH_SIZE = 8


def build_parser() -> argparse.ArgumentParser:
    """Define la línea de órdenes del cálculo."""
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.pilot_compute")
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--pdf-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--log", type=Path, default=None)
    parser.add_argument("--collection", type=str, default="p1pilot")
    return parser


def owner_for(index: int) -> str:
    """Reparte dueños a medias para poder sondear el aislamiento."""
    return "alice" if index % 2 == 0 else "bob"


def first_sentence(text: str) -> str:
    """Primera frase ingenua para construir un par NLI de tiempo."""
    piece = text.replace("\n", " ").strip()
    for mark in (". ", ".\n", "? ", "! "):
        if mark in piece:
            piece = piece.split(mark)[0] + mark.strip()
            break
    return piece.strip()[:500]


async def index_texts(
    texts: Sequence[tuple[UUID, str | None, Any]],
    filename: str,
    tenant: UUID,
    collection: str,
    client: Any,
    models: Any,
    settings: Any,
) -> tuple[int, float]:
    """Trocea, incrusta y guarda textos; devuelve (chunks, segundos).

    Replica `Indexer.index` por documento (mismo troceador, mismos lotes,
    mismo `upsert_points`), pero sobre la colección desechable del piloto.
    """
    from ragmur.ingestion.chunker import split_document
    from ragmur.ingestion.extractors.core import ExtractionResult, Fragment
    from ragmur.retrieval import store
    from ragmur.retrieval.models import run_inference

    chunks_total = 0
    started = time.perf_counter()
    for position, (document_id, owner_id, text) in enumerate(texts):
        extraction = ExtractionResult(
            [Fragment(text, {"type": "offset", "start": 0, "end": len(text)})]
        )
        chunked = split_document(
            extraction,
            document_id,
            tenant,
            owner_id,
            size=settings.chunk_size,
            overlap=settings.chunk_overlap,
        ).chunks
        if not chunks_total and position == 0 and not chunked:
            raise ValueError("el primer documento no dio chunks")
        if not chunked:
            continue
        for start in range(0, len(chunked), settings.index_batch_size):
            batch = chunked[start : start + settings.index_batch_size]
            batch_texts = [chunk.text for chunk in batch]
            async with models.lock:
                dense = await run_inference(
                    models.dense.embed, batch_texts, settings.embedding_batch_size
                )
                sparse = await run_inference(
                    models.sparse.embed, batch_texts, settings.embedding_batch_size
                )
            points = [
                store.VectorPoint(
                    id=chunk.id,
                    document_id=document_id,
                    owner_id=owner_id,
                    filename=filename,
                    text=chunk.text,
                    ordinal=chunk.ordinal,
                    start=chunk.start,
                    end=chunk.end,
                    locator=chunk.locator,
                    dense=dense_vector,
                    sparse_indices=sparse_vector.indices,
                    sparse_values=sparse_vector.values,
                )
                for chunk, dense_vector, sparse_vector in zip(batch, dense, sparse, strict=True)
            ]
            await store.upsert_points(tenant, client, collection, points)
        chunks_total += len(chunked)
        if (position + 1) % 1000 == 0:
            logger.warning("pilot: indexados %d documentos (%s)", position + 1, filename)
    return chunks_total, time.perf_counter() - started


async def extract_pdf_texts(
    names: list[str], pdf_dir: Path, settings: Any
) -> tuple[list[tuple[str, int, str]], list[dict[str, Any]]]:
    """Extrae cada PDF con el extractor real; devuelve textos y per-PDF.

    Devuelve ((nombre, páginas, texto)...) y una fila por PDF con su estado
    (`ok`, `unsupported` o `failed`): un PDF roto no tumba la fase.
    """
    from ragmur.ingestion.extractors.core import ExtractionResult, Fragment
    from ragmur.ingestion.extractors.runner import extract_in_process

    texts: list[tuple[str, int, str]] = []
    rows: list[dict[str, Any]] = []
    for name in names:
        started = time.perf_counter()
        try:
            outcome = await extract_in_process(
                pdf_dir / name,
                "application/pdf",
                max_chars=settings.max_extracted_chars,
                max_pages=settings.max_pdf_pages,
                min_chars=settings.pdf_min_chars_per_page,
                max_expanded_bytes=settings.max_docx_expanded_bytes,
                deadline_seconds=settings.extraction_timeout_seconds,
            )
        except Exception as exc:
            rows.append({"name": name, "status": "failed", "error": f"{type(exc).__name__}"})
            continue
        if outcome.get("status") != "ok":
            rows.append(
                {
                    "name": name,
                    "status": str(outcome.get("status", "failed")),
                    "error": str(outcome.get("error", ""))[:200],
                }
            )
            continue
        result = outcome["result"]
        extraction = ExtractionResult(
            fragments=[
                Fragment(text=part["text"], locator=part["locator"]) for part in result["fragments"]
            ],
            page_count=result["page_count"],
            warnings=result["warnings"],
        )
        joined = "\n\n".join(fragment.text for fragment in extraction.fragments)
        pages = int(result["page_count"])
        texts.append((name, pages, joined))
        rows.append(
            {
                "name": name,
                "status": "ok",
                "pages": pages,
                "seconds": round(time.perf_counter() - started, 2),
            }
        )
    return texts, rows


def percentile(values: list[float], pct: float) -> float:
    """Percentil lineal sobre una lista no vacía."""
    ordered = sorted(values)
    if not ordered:
        raise ValueError("sin valores para el percentil")
    rank = (len(ordered) - 1) * pct / 100.0
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)


async def run_compute(args: argparse.Namespace, started_all: float) -> dict[str, Any]:
    """Ejecuta las fases A-D y devuelve la salida con sus tiempos."""
    from ragmur.core.config import get_settings
    from ragmur.retrieval import store
    from ragmur.retrieval.models import load_models
    from ragmur.verification.nli import load_verifier

    prepared = json.loads(args.prepared.read_text(encoding="utf-8"))
    passages: list[dict[str, Any]] = prepared["miracl_passages"]
    queries: list[dict[str, Any]] = prepared["miracl_queries"]
    mldr_docs: list[dict[str, Any]] = prepared["mldr_docs"]
    pdf_names: list[str] = prepared["pdfs"]
    if (
        len(passages) < N_MIRACL_INDEXED + N_DECOY
        or len(queries) < N_QUERIES
        or len(mldr_docs) < 300
    ):
        raise ValueError("preparado incompleto para el piloto")

    settings = get_settings()
    client = store.create_client(settings.qdrant_url, 60)
    try:
        await store.ping(client)
        models = await asyncio.to_thread(load_models, settings)
        if models.reranker is None:
            raise ValueError("el contenedor no trae reordenador")
        verifier = await asyncio.to_thread(load_verifier, settings)
        tenant_main, tenant_decoy = uuid4(), uuid4()
        await store.ensure_collection(
            tenant_main, client, args.collection, models.dense.dimension, {"model": "p1pilot"}
        )

        import torch

        torch.cuda.reset_peak_memory_stats()
        probe_texts = [passages[0]["text"], passages[1]["text"]]
        models.dense.embed(probe_texts, settings.embedding_batch_size)
        models.sparse.embed(probe_texts, settings.embedding_batch_size)
        models.reranker.score("prueba", probe_texts, settings.reranker_batch_size)
        verifier.score_pairs(probe_texts[:1], [first_sentence(probe_texts[0])], NLI_BATCH_SIZE)
        torch.cuda.reset_peak_memory_stats()

        # Fase A: 5.000 pasajes MIRACL por el pipeline real.
        timed = [(uuid4(), owner_for(i), passages[i]["text"]) for i in range(N_MIRACL_TIMED)]
        chunks_a, seconds_a = await index_texts(
            timed, "miracl.txt", tenant_main, args.collection, client, models, settings
        )
        logger.warning("pilot: fase A %d pasajes en %.0f s", N_MIRACL_TIMED, seconds_a)

        # Fase B: 300 documentos MLDR por el troceador real.
        mldr = [(uuid4(), owner_for(i), doc["text"]) for i, doc in enumerate(mldr_docs[:300])]
        chunks_b, seconds_b = await index_texts(
            mldr, "mldr.txt", tenant_main, args.collection, client, models, settings
        )
        logger.warning("pilot: fase B %d docs %d chunks en %.0f s", 300, chunks_b, seconds_b)

        # Fase C: 50 PDF por el pipeline real (extraer, trocear, incrustar).
        pdf_texts, pdf_rows = await extract_pdf_texts(pdf_names, args.pdf_dir, settings)
        ok_names = [name for name, _, _ in pdf_texts]
        pdf_indexed = [(uuid4(), owner_for(i), text) for i, (_, _, text) in enumerate(pdf_texts)]
        chunks_c, seconds_c = await index_texts(
            pdf_indexed, "unidoc.pdf", tenant_main, args.collection, client, models, settings
        )
        per_doc_chunks = await _chunks_per_doc(
            [(name, text) for name, _, text in pdf_texts], settings
        )
        for row in pdf_rows:
            if row["status"] == "ok":
                row["chunks"] = per_doc_chunks.get(row["name"], 0)
        logger.warning(
            "pilot: fase C %d/%d PDF en %.0f s", len(ok_names), len(pdf_names), seconds_c
        )

        # Señuelo para el aislamiento: 20 pasajes con otro tenant.
        decoy = [
            (uuid4(), "decoy", passages[i]["text"])
            for i in range(N_MIRACL_INDEXED, N_MIRACL_INDEXED + N_DECOY)
        ]
        await index_texts(
            decoy, "decoy.txt", tenant_decoy, args.collection, client, models, settings
        )

        # Fase D1: completar hasta ~20.000 pasajes.
        rest = [
            (uuid4(), owner_for(i), passages[i]["text"])
            for i in range(N_MIRACL_TIMED, N_MIRACL_INDEXED)
        ]
        chunks_d, seconds_d = await index_texts(
            rest, "miracl.txt", tenant_main, args.collection, client, models, settings
        )
        logger.warning("pilot: fase D1 %d pasajes en %.0f s", len(rest), seconds_d)

        # Fase D2: latencia híbrida con reordenador sobre 100 consultas.
        ms_list: list[float] = []
        iso = {
            "tenant_results": 0,
            "tenant_leaks": 0,
            "owner_results": 0,
            "owner_leaks": 0,
            "cross_tenant_reads": 0,
            "cross_tenant_read_leaks": 0,
            "cross_owner_reads": 0,
            "cross_owner_read_leaks": 0,
            "control_read": 0,
        }
        for number, item in enumerate(queries[:N_QUERIES]):
            started_q = time.perf_counter()
            own = owner_for(number)
            wrong = "bob" if own == "alice" else "alice"
            dense_query = models.dense.embed([item["query"]], settings.embedding_batch_size)[0]
            sparse_query = models.sparse.query_embed(item["query"])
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
            if fused:
                scores = models.reranker.score(
                    item["query"],
                    [str(point.payload["text"]) for point in fused],
                    settings.reranker_batch_size,
                )
                _ = sorted(zip(fused, scores, strict=True), key=lambda pair: pair[1], reverse=True)[
                    :TOP_K
                ]
            ms_list.append(round((time.perf_counter() - started_q) * 1000, 1))
            iso["tenant_results"] += len(fused)
            iso["tenant_leaks"] += sum(
                1 for point in fused if str(point.payload.get("owner_id")) != own
            )
            other = await store.hybrid_search(
                tenant_main,
                client,
                args.collection,
                dense_query,
                sparse_query.indices,
                sparse_query.values,
                owner_id=wrong,
                document_ids=None,
                candidates=CANDIDATES,
                rrf_k=settings.rrf_k,
            )
            iso["owner_results"] += len(other)
            iso["owner_leaks"] += sum(
                1 for point in other if str(point.payload.get("owner_id")) != wrong
            )
            sample = [point.id for point in fused[:5]]
            iso["cross_tenant_reads"] += 1
            iso["cross_tenant_read_leaks"] += len(
                await store.retrieve_points(tenant_decoy, client, args.collection, sample, None)
                if sample
                else []
            )
            iso["cross_owner_reads"] += 1
            iso["cross_owner_read_leaks"] += len(
                await store.retrieve_points(tenant_main, client, args.collection, sample, wrong)
                if sample
                else []
            )
            if number == 0 and sample:
                iso["control_read"] = len(
                    await store.retrieve_points(tenant_main, client, args.collection, sample, None)
                )
            if number % 25 == 0:
                logger.warning("pilot: latencia %d/%d", number + 1, N_QUERIES)

        # Fase D3: verificación NLI de 100 pares (solo tiempo, sin etiquetas).
        premises: list[str] = []
        hypotheses: list[str] = []
        for entry in passages:
            if len(premises) >= N_NLI_PAIRS:
                break
            hypo = first_sentence(entry["text"])
            if hypo and hypo != entry["text"].strip()[:500]:
                premises.append(entry["text"])
                hypotheses.append(hypo)
        started_nli = time.perf_counter()
        verifier.score_pairs(premises, hypotheses, NLI_BATCH_SIZE)
        seconds_nli = time.perf_counter() - started_nli

        info = await client.get_collection(args.collection)
        points_count = info.points_count
        gpu: str | None = None
        if settings.resolved_device == "cuda":
            try:
                gpu = torch.cuda.get_device_name(0)
            except RuntimeError:
                gpu = "cuda sin nombre"
        payload = {
            "device": settings.resolved_device,
            "gpu": gpu,
            "models": {
                "dense": [settings.embedding_model, settings.embedding_revision],
                "sparse": [settings.bm25_model, settings.bm25_revision],
                "reranker": [settings.reranker_model, settings.reranker_revision],
                "nli": [settings.nli_model, settings.nli_revision],
            },
            "chunk": {"size": settings.chunk_size, "overlap": settings.chunk_overlap},
            "phase_a": {"n_passages": N_MIRACL_TIMED, "n_chunks": chunks_a, "seconds": seconds_a},
            "phase_b": {"n_docs": 300, "n_chunks": chunks_b, "seconds": seconds_b},
            "phase_c": {
                "n_pdfs": len(pdf_names),
                "n_ok": len(ok_names),
                "n_chunks": chunks_c,
                "seconds_index": seconds_c,
                "pdfs": pdf_rows,
            },
            "phase_d": {
                "n_extra_passages": len(rest),
                "n_extra_chunks": chunks_d,
                "seconds_topup": seconds_d,
                "n_queries": N_QUERIES,
                "ms_per_query": ms_list,
                "n_nli_pairs": len(premises),
                "seconds_nli": seconds_nli,
            },
            "iso": iso,
            "index": {"collection": args.collection, "points_count": points_count},
            "vram": {
                "torch_peak_mb": round(torch.cuda.max_memory_allocated() / 1_000_000, 1)
                if settings.resolved_device == "cuda"
                else None,
            },
        }
    finally:
        await client.close()
    return payload


async def main(argv: list[str] | None = None) -> int:
    """Escribe el PID, calcula y deja salida o marcador de error.

    El PID (`pilot-pid`) permite a la etapa detectar un cálculo muerto; el
    marcador de error (`pilot-error`) trae el motivo en vez de colgar hasta
    el plazo, como en la etapa `nli`.
    """
    args = build_parser().parse_args(argv)
    started_all = time.time()
    logging.basicConfig(
        level=logging.INFO,
        filename=str(args.log) if args.log else None,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    try:
        (args.out.parent / "pilot-pid").write_text(str(os.getpid()), encoding="utf-8")
    except OSError:
        logger.warning("pilot_compute: no se pudo escribir pilot-pid")
    try:
        payload = await run_compute(args, started_all)
    except Exception as exc:
        detail = "".join(traceback.format_exception_only(exc)).strip().splitlines()
        message = detail[-1] if detail else f"{type(exc).__name__}: {exc}"
        try:
            (args.out.parent / "pilot-error").write_text(f"{message}\n", encoding="utf-8")
        except OSError:
            logger.warning("pilot_compute: no se pudo escribir pilot-error")
        logger.warning("pilot_compute falló: %s", message)
        return 1
    args.out.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    (args.out.parent / "pilot-done").write_text("ok\n", encoding="utf-8")
    sys.stdout.write(f"pilot_compute: listo en {time.time() - started_all:.0f} s\n")
    return 0


async def _chunks_per_doc(texts: list[tuple[str, str]], settings: Any) -> dict[str, int]:
    """Cuenta chunks por PDF con el troceador real (sin incrustar)."""
    from uuid import uuid4

    from ragmur.ingestion.chunker import split_document
    from ragmur.ingestion.extractors.core import ExtractionResult, Fragment

    counts: dict[str, int] = {}
    for name, text in texts:
        extraction = ExtractionResult(
            [Fragment(text, {"type": "offset", "start": 0, "end": len(text)})]
        )
        chunked = split_document(
            extraction,
            uuid4(),
            uuid4(),
            None,
            size=settings.chunk_size,
            overlap=settings.chunk_overlap,
        ).chunks
        counts[name] = len(chunked)
    return counts


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
