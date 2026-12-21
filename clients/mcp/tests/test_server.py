"""Servidor MCP en memoria, con el cliente oficial del SDK y un proxy falso."""

from __future__ import annotations

import json

import httpx
from mcp import Client

from ragmur_mcp.client import RagmurClient
from ragmur_mcp.server import build_server
from ragmur_mcp.tunnel import FixedEndpoint

HIT = {
    "chunk_id": "c1",
    "document_id": "d1",
    "filename": "manual.pdf",
    "locator": {"page": 2},
    "text": "La caldera se purga cada seis meses.",
    "score": 0.91,
    "score_type": "reranker",
}


class Endpoint(FixedEndpoint):
    closed = False

    async def close(self) -> None:
        self.closed = True


def proxy(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/v1/search":
        top_k = json.loads(request.content)["top_k"]
        return httpx.Response(200, json={"results": [HIT] * top_k})
    if request.url.path == "/v1/documents":
        return httpx.Response(503, json={"code": "http_503", "detail": "core unreachable"})
    return httpx.Response(404)


def server_with(endpoint: Endpoint) -> Client:
    client = RagmurClient(endpoint, 5.0, transport=httpx.MockTransport(proxy))
    return Client(build_server(client))


async def test_tools_are_listed_as_read_only() -> None:
    async with server_with(Endpoint("http://127.0.0.1:1")) as client:
        tools = (await client.list_tools()).tools

    assert sorted(tool.name for tool in tools) == ["ask", "list_documents", "search"]
    for tool in tools:
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False
        assert tool.output_schema is not None


async def test_search_returns_structured_passages() -> None:
    async with server_with(Endpoint("http://127.0.0.1:1")) as client:
        result = await client.call_tool("search", {"query": "purga", "top_k": 2})

    assert result.is_error is False
    assert result.structured_content is not None
    passages = result.structured_content["passages"]
    assert len(passages) == 2 and passages[0]["filename"] == "manual.pdf"


async def test_proxy_errors_reach_the_agent_as_tool_errors() -> None:
    async with server_with(Endpoint("http://127.0.0.1:1")) as client:
        result = await client.call_tool("list_documents", {})

    assert result.is_error is True
    text = " ".join(getattr(block, "text", "") for block in result.content)
    assert "core unreachable" in text


async def test_top_k_above_the_cap_is_rejected_before_any_call() -> None:
    async with server_with(Endpoint("http://127.0.0.1:1")) as client:
        result = await client.call_tool("search", {"query": "purga", "top_k": 21})

    assert result.is_error is True


async def test_shutdown_closes_the_endpoint() -> None:
    endpoint = Endpoint("http://127.0.0.1:1")
    async with server_with(endpoint) as client:
        await client.list_tools()
    assert endpoint.closed
