"""Cliente del proxy: caminos buenos y un error por cada fallo que el agente debe entender."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from ragmur_mcp.client import RagmurClient, RagmurError
from ragmur_mcp.tunnel import FixedEndpoint, TunnelError

BASE = "http://127.0.0.1:8200"
DOC = {
    "id": "0b7c0f4e-6f3a-4c55-9d43-0d0d6f1c2a11",
    "owner_id": None,
    "filename": "manual.pdf",
    "mime_type": "application/pdf",
    "status": "ready",
    "page_count": 3,
    "chunk_count": 7,
    "error": None,
    "diagnostic": None,
    "created_at": "2026-12-21T10:00:00Z",
    "updated_at": "2026-12-21T10:00:05Z",
}
HIT = {
    "chunk_id": "c1",
    "document_id": DOC["id"],
    "filename": "manual.pdf",
    "locator": {"page": 2},
    "text": "La caldera se purga cada seis meses.",
    "score": 0.91,
    "score_type": "reranker",
    "dense_rank": 1,
    "sparse_rank": 3,
}
ANSWER = {
    "answer": "Cada seis meses [1].",
    "abstained": False,
    "citations": [
        {
            "number": 1,
            "chunk_id": "c1",
            "document_id": DOC["id"],
            "filename": "manual.pdf",
            "locator": {"page": 2},
            "text": HIT["text"],
        }
    ],
    "verification_status": "ok",
    "verifier": "nli",
    "verification": {
        "summary": {"supported": 1},
        "claims": [
            {
                "text": "Cada seis meses.",
                "verdict": "supported",
                "score": 0.97,
                "best_chunk_id": "c1",
            }
        ],
    },
    "weak_evidence": False,
    "doubtful": None,
    "provider": "ollama",
    "timings_ms": {"total": 1234.0},
}

Handler = Callable[[httpx.Request], httpx.Response]


class Closable(FixedEndpoint):
    closed = False

    async def close(self) -> None:
        self.closed = True


def make(handler: Handler, endpoint: FixedEndpoint | None = None) -> RagmurClient:
    return RagmurClient(
        endpoint or FixedEndpoint(BASE + "/"),
        timeout_seconds=5.0,
        transport=httpx.MockTransport(handler),
    )


async def test_list_documents_follows_the_cursor_and_sends_the_ui_header() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if "cursor" not in request.url.params:
            return httpx.Response(200, json={"items": [DOC], "next_cursor": "next"})
        return httpx.Response(
            200, json={"items": [DOC | {"filename": "b.txt"}], "next_cursor": None}
        )

    documents = await make(handler).list_documents()

    assert [d.filename for d in documents] == ["manual.pdf", "b.txt"]
    assert [r.url.params.get("cursor") for r in seen] == [None, "next"]
    assert all(r.url.path == "/v1/documents" and r.url.params["limit"] == "100" for r in seen)
    assert all(r.headers["X-Ragmur-UI"] == "1" for r in seen)
    assert all("X-API-Key" not in r.headers for r in seen)


async def test_search_asks_for_100_reranked_candidates() -> None:
    sent: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST" and request.url.path == "/v1/search"
        sent.update(json.loads(request.content))
        return httpx.Response(
            200, json={"results": [HIT], "timings_ms": {}, "rrf_k": 60, "branch_limit": 100}
        )

    passages = await make(handler).search("¿cada cuánto se purga?", 3)

    assert sent == {
        "query": "¿cada cuánto se purga?",
        "top_k": 3,
        "candidates": 100,
        "rerank": True,
    }
    assert passages[0].locator == {"page": 2} and passages[0].score_type == "reranker"


async def test_answer_keeps_citations_verification_and_warnings() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content) == {"query": "¿cada cuánto?"}
        return httpx.Response(200, json=ANSWER)

    answer = await make(handler).answer("¿cada cuánto?")

    assert answer.citations[0].number == 1
    assert answer.verification is not None
    assert answer.verification.claims[0].verdict == "supported"
    assert answer.weak_evidence is False
    assert "timings_ms" not in answer.model_dump()


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (httpx.Response(403, text="<html>403</html>"), "refused the call (403"),
        (
            httpx.Response(401, json={"code": "http_401", "detail": "Invalid API key"}),
            "Invalid API key",
        ),
        (httpx.Response(404, text="<html>404</html>"), "no route for /v1/search"),
        (httpx.Response(421, text=""), "only localhost"),
        (
            httpx.Response(422, json={"detail": [{"msg": "top_k must not exceed candidates"}]}),
            "top_k must not exceed candidates",
        ),
        (httpx.Response(429, headers={"retry-after": "7"}, json={}), "Retry in 7 seconds"),
        (
            httpx.Response(503, json={"code": "http_503", "detail": "core unreachable"}),
            "core unreachable",
        ),
        (httpx.Response(200, text="not json"), "not JSON"),
        (httpx.Response(200, json={"unexpected": True}), "unexpected body"),
    ],
)
async def test_errors_become_readable_messages(response: httpx.Response, expected: str) -> None:
    with pytest.raises(RagmurError) as caught:
        await make(lambda _: response).search("q", 5)
    assert expected in str(caught.value)


async def test_connection_and_timeout_errors_are_explained() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(RagmurError, match="Cannot reach the Ragmur proxy"):
        await make(refuse).list_documents()
    with pytest.raises(RagmurError, match="did not answer within 5 s"):
        await make(slow).answer("q")


async def test_tunnel_failure_is_explained() -> None:
    class Broken(FixedEndpoint):
        async def url(self) -> str:
            raise TunnelError("cannot open the SSH tunnel to skynet: Connection refused")

    client = make(lambda _: httpx.Response(200, json={}), Broken(BASE))
    with pytest.raises(RagmurError, match=r"Connection refused\. Is Skynet on"):
        await client.list_documents()


async def test_aclose_closes_the_endpoint() -> None:
    endpoint = Closable(BASE)
    await make(lambda _: httpx.Response(200, json={}), endpoint).aclose()
    assert endpoint.closed
