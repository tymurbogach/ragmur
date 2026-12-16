"""Trabajos con modelos de `core` para la medición NoMIRACL. Corre en Skynet.

``rank`` trocea los pasajes de cada pregunta con el troceador real, los puntúa con
el reordenador real y deja los 5 mejores fragmentos. ``verify`` pasa respuestas por
la función de la ruta `/v1/verify` de producción, con Qdrant y PostgreSQL sustituidos
por los fragmentos que vio el redactor.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final
from uuid import NAMESPACE_OID, uuid4, uuid5

from eval.phase1.search_ext_data import passage_text

TOP_K: Final = 5


def rank(cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from ragmur.core.config import get_settings
    from ragmur.ingestion.chunker import split_document
    from ragmur.ingestion.extractors.core import ExtractionResult, Fragment
    from ragmur.retrieval.models import load_models

    settings = get_settings()
    reranker = load_models(settings).reranker
    if reranker is None:
        raise RuntimeError("el contenedor no trae reordenador")
    ranked: list[dict[str, Any]] = []
    for case in cases:
        chunks: list[dict[str, Any]] = []
        for passage in case["passages"]:
            text = passage_text(passage["title"], passage["text"])
            document = split_document(
                ExtractionResult(
                    [Fragment(text, {"type": "offset", "start": 0, "end": len(text)})]
                ),
                uuid5(NAMESPACE_OID, passage["docid"]),
                uuid4(),
                None,
                size=settings.chunk_size,
                overlap=settings.chunk_overlap,
            )
            chunks += [
                {"docid": passage["docid"], "label": passage["label"], "text": chunk.text}
                for chunk in document.chunks
            ]
        scores = reranker.score(
            case["question"], [chunk["text"] for chunk in chunks], settings.reranker_batch_size
        )
        order = sorted(range(len(chunks)), key=lambda i: scores[i], reverse=True)[:TOP_K]
        ranked.append(
            {
                "id": case["id"],
                "kind": case["kind"],
                "question": case["question"],
                "chunks": [chunks[i] | {"score": float(scores[i])} for i in order],
            }
        )
    return ranked


class _Sessions:
    """Sustituto de la sesión de base de datos: el único documento está indexado."""

    def __init__(self, document: Any) -> None:
        self.document = document

    def __call__(self) -> _Sessions:
        return self

    async def __aenter__(self) -> _Sessions:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def scalars(self, _query: object) -> Any:
        return SimpleNamespace(all=lambda: [self.document])


async def verify(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from fastapi import HTTPException

    from ragmur.api.routes import verify as route
    from ragmur.api.schemas import VerifyRequest
    from ragmur.core.config import get_settings
    from ragmur.retrieval import store
    from ragmur.verification.nli import load_verifier

    verifier = load_verifier(get_settings())
    results: list[dict[str, Any]] = []
    for item in items:
        document = uuid4()
        points = [
            SimpleNamespace(id=uuid4(), payload={"document_id": str(document), "text": text})
            for text in item["premises"]
        ]

        async def retrieve_points(*_args: Any, _points: Any = points, **_kwargs: Any) -> Any:
            return _points

        setattr(store, "retrieve_points", retrieve_points)  # noqa: B010 - proceso desechable
        resources: Any = SimpleNamespace(
            qdrant=None,
            sessions=_Sessions(document),
            verifier=verifier,
            verifier_en=None,
            models=SimpleNamespace(lock=asyncio.Lock()),
        )
        try:
            request = VerifyRequest(answer=item["answer"], chunk_ids=[p.id for p in points])
            response = await route.verify(request, uuid4(), resources)
        except (HTTPException, ValueError) as exc:
            status = exc.status_code if isinstance(exc, HTTPException) else 422
            if status != 422:
                raise
            results.append({"id": item["id"], "status": "rejected", "verdicts": []})
            continue
        results.append(
            {"id": item["id"], "status": "ok", "verdicts": [c.verdict for c in response.claims]}
        )
    return results


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.nomiracl_jobs")
    parser.add_argument("job", choices=["rank", "verify"])
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    data = json.loads(args.source.read_text(encoding="utf-8"))
    result = rank(data) if args.job == "rank" else asyncio.run(verify(data))
    args.target.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
