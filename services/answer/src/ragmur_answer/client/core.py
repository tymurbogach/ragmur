"""Cliente HTTP de `core`: el único camino de `answer` a los datos.

`answer` usa solo el contrato público (`POST /v1/search` y `POST /v1/verify`).
La clave de API del cliente viaja tal cual en `X-API-Key`: `core` deriva el
tenant de ella (regla 4). Este módulo nunca guarda ni registra la clave.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class CoreError(Exception):
    """Fallo al hablar con `core` que `answer` no puede resolver."""


class CoreUnavailableError(CoreError):
    """`core` no responde, agotó el plazo o contestó con un error 5xx."""


class CoreRejectedError(CoreError):
    """`core` rechazó la petición (4xx): se devuelve tal cual al cliente."""

    def __init__(self, status_code: int, body: dict[str, Any], retry_after: str | None) -> None:
        super().__init__(f"core rejected the request with {status_code}")
        self.status_code = status_code
        self.body = body
        self.retry_after = retry_after


@dataclass(frozen=True)
class Chunk:
    """Fragmento devuelto por `/v1/search`."""

    chunk_id: str
    document_id: str
    filename: str
    locator: dict[str, Any]
    text: str
    score: float
    score_type: str = "rrf"


@dataclass(frozen=True)
class VerifiedClaim:
    """Veredicto de una frase devuelto por `/v1/verify`."""

    text: str
    verdict: str
    score: float
    best_chunk_id: str | None


@dataclass(frozen=True)
class Verification:
    """Resultado de `/v1/verify`."""

    claims: list[VerifiedClaim]
    summary: dict[str, int]


class CoreClient:
    """Cliente asíncrono con un solo `httpx.AsyncClient` reutilizado."""

    def __init__(
        self,
        base_url: str,
        timeout_seconds: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._http = httpx.AsyncClient(
            base_url=base_url, timeout=timeout_seconds, transport=transport
        )

    async def aclose(self) -> None:
        """Cierra las conexiones al apagar el servicio."""
        await self._http.aclose()

    async def _post(self, path: str, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            response = await self._http.post(path, json=payload, headers={"X-API-Key": api_key})
        except httpx.HTTPError as exc:
            logger.warning("core request failed", extra={"path": path, "error": type(exc).__name__})
            raise CoreUnavailableError(f"core unreachable: {type(exc).__name__}") from exc
        if response.status_code >= 500:
            raise CoreUnavailableError(f"core answered {response.status_code}")
        if response.status_code >= 400:
            try:
                body = response.json()
            except ValueError:
                body = {"code": f"http_{response.status_code}", "detail": "Rejected by core"}
            raise CoreRejectedError(
                response.status_code,
                body if isinstance(body, dict) else {"detail": "Rejected by core"},
                response.headers.get("retry-after"),
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise CoreUnavailableError("core answered with invalid JSON") from exc
        if not isinstance(data, dict):
            raise CoreUnavailableError("core answered with an unexpected body")
        return data

    async def search(
        self,
        api_key: str,
        query: str,
        top_k: int,
        owner_id: str | None,
        document_ids: list[str] | None,
        candidates: int | None = None,
    ) -> list[Chunk]:
        """Recupera fragmentos con `POST /v1/search`."""
        payload: dict[str, Any] = {"query": query, "top_k": top_k}
        if candidates is not None:
            payload["candidates"] = max(candidates, top_k)
        if owner_id is not None:
            payload["owner_id"] = owner_id
        if document_ids is not None:
            payload["document_ids"] = document_ids
        data = await self._post("/v1/search", api_key, payload)
        try:
            return [
                Chunk(
                    chunk_id=str(item["chunk_id"]),
                    document_id=str(item["document_id"]),
                    filename=str(item["filename"]),
                    locator=dict(item["locator"]),
                    text=str(item["text"]),
                    score=float(item["score"]),
                    score_type=str(item.get("score_type", "rrf")),
                )
                for item in data["results"]
            ]
        except (KeyError, TypeError, ValueError) as exc:
            raise CoreUnavailableError("core search response has an unexpected shape") from exc

    async def verify(
        self, api_key: str, answer: str, chunk_ids: list[str], owner_id: str | None
    ) -> Verification:
        """Verifica una respuesta contra fragmentos con `POST /v1/verify`."""
        payload: dict[str, Any] = {"answer": answer, "chunk_ids": chunk_ids}
        if owner_id is not None:
            payload["owner_id"] = owner_id
        data = await self._post("/v1/verify", api_key, payload)
        try:
            return Verification(
                claims=[
                    VerifiedClaim(
                        text=str(item["text"]),
                        verdict=str(item["verdict"]),
                        score=float(item["score"]),
                        best_chunk_id=None
                        if item.get("best_chunk_id") is None
                        else str(item["best_chunk_id"]),
                    )
                    for item in data["claims"]
                ],
                summary={str(key): int(value) for key, value in data["summary"].items()},
            )
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise CoreUnavailableError("core verify response has an unexpected shape") from exc

    async def is_ready(self) -> bool:
        """Comprueba `GET /health` de `core` (sin clave)."""
        try:
            response = await self._http.get("/health")
        except httpx.HTTPError:
            return False
        return response.status_code == 200
