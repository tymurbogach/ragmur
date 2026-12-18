"""El cliente de `core` falla de forma controlada ante respuestas raras."""

import json

import httpx
import pytest

from ragmur_answer.client.core import CoreClient, CoreRejectedError, CoreUnavailableError


def _client(handler: httpx.MockTransport) -> CoreClient:
    return CoreClient("http://core.test", 5, handler)


async def test_garbage_json_is_unavailable() -> None:
    client = _client(httpx.MockTransport(lambda _: httpx.Response(200, content=b"no json")))
    with pytest.raises(CoreUnavailableError):
        await client.search("k", "q", 5, None, None)


async def test_unexpected_shape_is_unavailable() -> None:
    client = _client(
        httpx.MockTransport(lambda _: httpx.Response(200, json={"results": [{"x": 1}]}))
    )
    with pytest.raises(CoreUnavailableError):
        await client.search("k", "q", 5, None, None)


async def test_4xx_keeps_status_and_body() -> None:
    client = _client(
        httpx.MockTransport(
            lambda _: httpx.Response(401, json={"code": "http_401", "detail": "no"})
        )
    )
    with pytest.raises(CoreRejectedError) as info:
        await client.verify("k", "a", ["c"], None)
    assert info.value.status_code == 401 and info.value.body["code"] == "http_401"


async def test_timeout_is_unavailable() -> None:
    def slow(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    with pytest.raises(CoreUnavailableError):
        await _client(httpx.MockTransport(slow)).search("k", "q", 5, None, None)


def _recording_client(seen: list[dict[str, object]]) -> CoreClient:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"results": []})

    return _client(httpx.MockTransport(handler))


async def test_search_sends_candidates_only_when_asked() -> None:
    seen: list[dict[str, object]] = []
    client = _recording_client(seen)
    await client.search("k", "q", 5, None, None)
    await client.search("k", "q", 5, None, None, 100)
    await client.search("k", "q", 8, None, None, 3)
    assert "candidates" not in seen[0]
    assert seen[1]["candidates"] == 100
    assert seen[2]["candidates"] == 8  # nunca menos que top_k
