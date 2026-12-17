"""Buscador del ciclo J. Corre dentro del contenedor de cálculo en Skynet.

Expone por HTTP el mismo camino que `POST /v1/search` de `core` (incrustación,
RRF en `store.hybrid_search`, reordenador y corte a ``top_k``) sobre el índice
desechable. El tenant y el dueño salen del espacio pedido, nunca de otro campo.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, Literal

import uvicorn
from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict, Field

from eval.phase1.router_common import COLLECTION, SPACES, count_foreign, docid_of


class SearchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1)
    top_k: int = Field(default=10, ge=1, le=100)
    candidates: int = Field(default=30, ge=1, le=100)
    space: Literal["main", "tenant_b", "owner_o2"] = "main"
    # `false` devuelve el orden de la fusión RRF, sin reordenador (ciclo P, techo de la búsqueda).
    rerank: bool = True


class HitOut(BaseModel):
    chunk_id: str
    docid: str
    text: str
    score: float
    score_type: Literal["reranker"] = "reranker"


class SearchOut(BaseModel):
    results: list[HitOut]
    candidates: list[str]
    foreign: int
    ms: float


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    from ragmur.core.config import get_settings
    from ragmur.retrieval import store
    from ragmur.retrieval.models import load_models

    settings = get_settings()
    app.state.settings = settings
    app.state.models = await asyncio.to_thread(load_models, settings)
    if app.state.models.reranker is None:
        raise RuntimeError("el contenedor no trae reordenador")
    app.state.client = store.create_client(settings.qdrant_url, 60)
    app.state.lock = asyncio.Lock()
    try:
        yield
    finally:
        await app.state.client.close()


app = FastAPI(lifespan=lifespan)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/search")
async def search(body: SearchIn) -> SearchOut:
    from ragmur.retrieval import store

    state: Any = app.state
    settings, models = state.settings, state.models
    tenant, owner = SPACES[body.space]
    started = time.perf_counter()
    async with state.lock:
        dense = (
            await asyncio.to_thread(models.dense.embed, [body.query], settings.embedding_batch_size)
        )[0]
        sparse = await asyncio.to_thread(models.sparse.query_embed, body.query)
        points = await store.hybrid_search(
            tenant,
            state.client,
            COLLECTION,
            dense,
            sparse.indices,
            sparse.values,
            owner_id=owner,
            document_ids=None,
            candidates=body.candidates,
            rrf_k=settings.rrf_k,
        )
        scores: list[float] = [0.0] * len(points)
        if points and body.rerank:
            scores = await asyncio.to_thread(
                models.reranker.score,
                body.query,
                [str(point.payload["text"]) for point in points],
                settings.reranker_batch_size,
            )
    pairs = list(zip(points, scores, strict=True))
    ranked = sorted(pairs, key=lambda pair: pair[1], reverse=True) if body.rerank else pairs
    return SearchOut(
        results=[
            HitOut(
                chunk_id=str(point.id),
                docid=docid_of(str(point.payload["filename"])),
                text=str(point.payload["text"]),
                score=score,
            )
            for point, score in ranked[: body.top_k]
        ],
        candidates=[docid_of(str(point.payload["filename"])) for point in points],
        foreign=count_foreign((point.payload for point in points), body.space),
        ms=(time.perf_counter() - started) * 1000,
    )


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="warning")
