"""El cliente de `core` falla de forma controlada ante respuestas raras."""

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
