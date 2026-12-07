"""Ayudantes de los tests de `answer`: `core` simulado, LLM simulado y cuerpos de ejemplo."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx

from ragmur_answer.llm.provider import Completion

CHUNK_A = "11111111-1111-1111-1111-111111111111"
CHUNK_B = "22222222-2222-2222-2222-222222222222"
DOC = "99999999-9999-9999-9999-999999999999"


def search_body(*texts: str) -> dict[str, Any]:
    """Respuesta de `/v1/search` con un fragmento por texto."""
    ids = [CHUNK_A, CHUNK_B]
    return {
        "results": [
            {
                "chunk_id": ids[index],
                "document_id": DOC,
                "filename": f"doc{index}.pdf",
                "locator": {"type": "page", "start": index + 1, "end": index + 1},
                "text": text,
                "score": 0.9,
                "score_type": "reranker",
                "dense_rank": 1,
                "sparse_rank": 1,
            }
            for index, text in enumerate(texts)
        ],
        "timings_ms": {},
        "rrf_k": 2,
        "branch_limit": 30,
    }


def verify_body(verdict: str = "supported") -> dict[str, Any]:
    """Respuesta de `/v1/verify` con una frase."""
    return {
        "claims": [
            {
                "text": "El plazo es de 48 horas.",
                "verdict": verdict,
                "score": 0.97,
                "best_chunk_id": CHUNK_A,
            }
        ],
        "summary": {"supported": 1, "weak": 0, "unsupported": 0, "contradicted": 0},
    }


class FakeCore:
    """`core` simulado: registra las peticiones y devuelve respuestas fijadas."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.search: Callable[[httpx.Request], httpx.Response] = lambda _: httpx.Response(
            200, json=search_body("El plazo de entrega es de 48 horas.")
        )
        self.verify: Callable[[httpx.Request], httpx.Response] = lambda _: httpx.Response(
            200, json=verify_body()
        )
        self.health = 200

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == "/v1/search":
            return self.search(request)
        if request.url.path == "/v1/verify":
            return self.verify(request)
        if request.url.path == "/health":
            return httpx.Response(self.health, json={"status": "ok"})
        return httpx.Response(404)

    def bodies(self, path: str) -> list[dict[str, Any]]:
        """Cuerpos JSON enviados a una ruta de `core`."""
        return [json.loads(r.content) for r in self.requests if r.url.path == path]


class FakeLLM:
    """LLM simulado: sustituye a `complete` y guarda con qué ajustes se llamó."""

    def __init__(self) -> None:
        self.text = "El plazo de entrega es de 48 horas [1]."
        self.error: Exception | None = None
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, messages: Any, *, settings: Any, **kwargs: Any) -> Completion:
        self.calls.append(
            {"messages": messages, "model": settings.llm_model, "api_base": settings.llm_api_base}
        )
        if self.error is not None:
            raise self.error
        return Completion(
            text=self.text,
            model=str(settings.llm_model),
            prompt_tokens=10,
            completion_tokens=5,
            latency_ms=1.0,
            attempts=1,
        )
