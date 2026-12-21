"""Cliente HTTP del proxy de la pantalla: listar, buscar y preguntar.

Solo lectura. El proxy de Skynet añade la clave del tenant; aquí solo viaja la
cabecera `X-Ragmur-UI`, que el proxy exige. Cada fallo sale como `RagmurError`,
con un mensaje que dice al agente qué pasó y qué hacer.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from ragmur_mcp.tunnel import Endpoint, TunnelError

logger = logging.getLogger(__name__)

UI_HEADER = {"X-Ragmur-UI": "1"}
PAGE_LIMIT = 100
# Los mismos candidatos que usa `answer`: el reordenador elige entre 100.
SEARCH_CANDIDATES = 100
MAX_TOP_K = 20
DETAIL_CHARS = 300


class RagmurError(Exception):
    """Fallo que el agente debe leer tal cual."""


class _Body(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Document(_Body):
    """Documento del tenant, sin su texto."""

    id: str
    filename: str
    status: str
    page_count: int | None = None
    chunk_count: int | None = None
    created_at: str


class Passage(_Body):
    """Fragmento devuelto por la búsqueda, con su origen y su nota."""

    chunk_id: str
    document_id: str
    filename: str
    locator: dict[str, Any]
    text: str
    score: float
    score_type: str


class Citation(_Body):
    """Fragmento citado como `[number]` en la respuesta."""

    number: int
    document_id: str
    filename: str
    locator: dict[str, Any]
    text: str


class Claim(_Body):
    """Veredicto de una frase de la respuesta."""

    text: str
    verdict: str | None
    removed: bool = False


class Verification(_Body):
    """Resumen y frases verificadas."""

    summary: dict[str, int]
    claims: list[Claim]


class Answer(_Body):
    """Respuesta de Ragmur con citas, verificación y avisos."""

    answer: str | None
    abstained: bool
    citations: list[Citation]
    verification_status: str
    verification: Verification | None
    weak_evidence: bool | None = None
    doubtful: bool | None = None


class _DocumentPage(_Body):
    items: list[Document]
    next_cursor: str | None


class _SearchBody(_Body):
    results: list[Passage]


def _detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.reason_phrase
    detail = body.get("detail") if isinstance(body, dict) else None
    if isinstance(detail, list):
        detail = "; ".join(str(item.get("msg", item)) for item in detail if isinstance(item, dict))
    return str(detail or response.reason_phrase)[:DETAIL_CHARS]


def _describe(response: httpx.Response, path: str) -> str:
    status = response.status_code
    detail = _detail(response)
    if status in (401, 403):
        return f"Ragmur refused the call ({status}: {detail}). Check the UI proxy key on Skynet."
    if status == 404:
        return f"The Ragmur proxy has no route for {path}. Deploy deploy/ui/nginx.conf on Skynet."
    if status == 421:
        return "The Ragmur proxy accepts only localhost or 127.0.0.1. Fix RAGMUR_MCP_URL."
    if status == 422:
        return f"Ragmur rejected the arguments: {detail}"
    if status == 429:
        wait = response.headers.get("retry-after", "a few")
        return f"Ragmur is busy. Retry in {wait} seconds."
    if status >= 500:
        return f"Ragmur failed ({status}): {detail}. Check that its services run on Skynet."
    return f"Ragmur answered {status}: {detail}"


class RagmurClient:
    """Un solo `httpx.AsyncClient` reutilizado entre llamadas."""

    def __init__(
        self,
        endpoint: Endpoint,
        timeout_seconds: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._endpoint = endpoint
        self._timeout = timeout_seconds
        self._http = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds, connect=10.0),
            headers=UI_HEADER,
            transport=transport,
        )

    async def aclose(self) -> None:
        """Cierra las conexiones y el túnel."""
        await self._http.aclose()
        await self._endpoint.close()

    async def _request(
        self,
        method: str,
        path: str,
        params: dict[str, str | int] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> Any:
        try:
            base = await self._endpoint.url()
        except TunnelError as exc:
            raise RagmurError(f"{exc}. Is Skynet on, and does `ssh` reach it?") from exc
        try:
            response = await self._http.request(method, base + path, params=params, json=payload)
        except httpx.TimeoutException as exc:
            raise RagmurError(f"Ragmur did not answer within {self._timeout:.0f} s.") from exc
        except httpx.HTTPError as exc:
            logger.warning("proxy request failed", extra={"path": path, "error": repr(exc)})
            raise RagmurError(
                f"Cannot reach the Ragmur proxy ({type(exc).__name__}). Is Ragmur running?"
            ) from exc
        if response.status_code >= 400:
            raise RagmurError(_describe(response, path))
        try:
            return response.json()
        except ValueError as exc:
            raise RagmurError("Ragmur answered with a body that is not JSON.") from exc

    async def list_documents(self) -> list[Document]:
        """Todos los documentos del tenant, página a página."""
        documents: list[Document] = []
        cursor: str | None = None
        while True:
            params: dict[str, str | int] = {"limit": PAGE_LIMIT}
            if cursor:
                params["cursor"] = cursor
            page = _parse(_DocumentPage, await self._request("GET", "/v1/documents", params))
            documents.extend(page.items)
            if page.next_cursor is None:
                return documents
            cursor = page.next_cursor

    async def search(self, query: str, top_k: int) -> list[Passage]:
        """Fragmentos más parecidos a la consulta, ya reordenados."""
        payload = {
            "query": query,
            "top_k": top_k,
            "candidates": SEARCH_CANDIDATES,
            "rerank": True,
        }
        body = await self._request("POST", "/v1/search", payload=payload)
        return _parse(_SearchBody, body).results

    async def answer(self, question: str) -> Answer:
        """Respuesta de Ragmur con citas y verificación."""
        body = await self._request("POST", "/v1/answer", payload={"query": question})
        return _parse(Answer, body)


def _parse[T: BaseModel](model: type[T], body: Any) -> T:
    try:
        return model.model_validate(body)
    except ValidationError as exc:
        raise RagmurError(f"Ragmur answered with an unexpected body ({model.__name__}).") from exc
