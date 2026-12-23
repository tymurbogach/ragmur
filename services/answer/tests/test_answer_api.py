"""`POST /v1/answer`: camino correcto y errores, con `core` y LLM simulados."""

import httpx
import pytest
from httpx import AsyncClient
from services.answer.tests.support import CHUNK_A, FakeCore, FakeLLM, search_body

from ragmur_answer.llm.provider import (
    LLMAuthError,
    LLMConfigError,
    LLMRateLimited,
    LLMTimeout,
)

KEY = {"X-API-Key": "rgm_test_key"}
BODY = {"query": "¿Cuál es el plazo de entrega?"}


async def test_answer_with_citations_and_verification(
    client: AsyncClient, core: FakeCore, llm: FakeLLM
) -> None:
    response = await client.post("/v1/answer", json=BODY, headers=KEY)
    assert response.status_code == 200
    data = response.json()
    assert data["answer"] == "El plazo de entrega es de 48 horas [1]."
    assert data["abstained"] is False
    assert data["citations"][0]["number"] == 1
    assert data["citations"][0]["chunk_id"] == CHUNK_A
    assert data["citations"][0]["text"] == "El plazo de entrega es de 48 horas."
    assert data["verification_status"] == "ok"
    assert data["verification"]["summary"]["supported"] == 1
    assert data["provider"] == "test/model-a"
    assert set(data["timings_ms"]) >= {"retrieval", "generation", "verification", "total"}
    assert len(llm.calls) == 1


async def test_api_key_is_forwarded_to_core_and_nothing_else(
    client: AsyncClient, core: FakeCore
) -> None:
    await client.post("/v1/answer", json={**BODY, "owner_id": "u1", "top_k": 3}, headers=KEY)
    assert {r.headers["x-api-key"] for r in core.requests} == {"rgm_test_key"}
    assert {r.url.path for r in core.requests} == {"/v1/search", "/v1/verify"}
    assert core.bodies("/v1/search")[0] == {"query": BODY["query"], "top_k": 3, "owner_id": "u1"}
    assert core.bodies("/v1/verify")[0]["owner_id"] == "u1"
    assert core.bodies("/v1/verify")[0]["chunk_ids"] == [CHUNK_A]


async def test_citation_markers_are_not_sent_to_core_for_verification(
    client: AsyncClient, core: FakeCore, llm: FakeLLM
) -> None:
    llm.text = "El plazo de entrega es de 48 horas [1]. El transporte no va incluido [1, 2]."
    data = (await client.post("/v1/answer", json=BODY, headers=KEY)).json()
    # El usuario recibe el texto con sus citas; el verificador recibe el texto limpio.
    assert data["answer"] == llm.text
    assert core.bodies("/v1/verify")[0]["answer"] == (
        "El plazo de entrega es de 48 horas. El transporte no va incluido."
    )


async def test_answer_made_only_of_markers_skips_verification(
    client: AsyncClient, core: FakeCore, llm: FakeLLM
) -> None:
    llm.text = "[1]"
    data = (await client.post("/v1/answer", json=BODY, headers=KEY)).json()
    assert data["answer"] == "[1]"
    assert data["verification_status"] == "skipped" and data["verification"] is None
    assert core.bodies("/v1/verify") == []


async def test_owner_id_has_the_same_limit_as_core(client: AsyncClient, core: FakeCore) -> None:
    accepted = {**BODY, "owner_id": "u" * 256}
    assert (await client.post("/v1/answer", json=accepted, headers=KEY)).status_code == 200
    assert core.bodies("/v1/search")[0]["owner_id"] == "u" * 256
    rejected = {**BODY, "owner_id": "u" * 257}
    assert (await client.post("/v1/answer", json=rejected, headers=KEY)).status_code == 422


@pytest.mark.parametrize(("path", "status"), [("/nope", 404), ("/v1/answer", 405)])
async def test_routing_errors_use_the_error_format(
    client: AsyncClient, path: str, status: int
) -> None:
    response = await client.get(path)
    assert response.status_code == status
    assert response.json()["code"] == f"http_{status}"


async def test_missing_api_key_is_401_and_calls_nothing(
    client: AsyncClient, core: FakeCore
) -> None:
    response = await client.post("/v1/answer", json=BODY)
    assert response.status_code == 401
    assert response.json()["code"] == "http_401"
    assert core.requests == []


async def test_no_info_abstains_without_verification(
    client: AsyncClient, core: FakeCore, llm: FakeLLM
) -> None:
    llm.text = "NO_INFO"
    data = (await client.post("/v1/answer", json=BODY, headers=KEY)).json()
    assert data["answer"] is None and data["abstained"] is True
    assert data["verification_status"] == "skipped"
    assert core.bodies("/v1/verify") == []


@pytest.mark.parametrize("detect", [True, False])
async def test_a_verbal_refusal_abstains_only_with_the_detector(
    detect: bool, client: AsyncClient, llm: FakeLLM, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_settings = client._transport.app.state.resources.settings  # type: ignore[attr-defined]
    monkeypatch.setattr(app_settings, "answer_refusal_detector", detect)
    llm.text = "Los fragmentos no mencionan el plazo."
    data = (await client.post("/v1/answer", json=BODY, headers=KEY)).json()
    assert data["abstained"] is detect
    assert (data["answer"] is None) is detect


async def test_no_results_abstains_without_calling_llm(
    client: AsyncClient, core: FakeCore, llm: FakeLLM
) -> None:
    core.search = lambda _: httpx.Response(200, json=search_body())
    data = (await client.post("/v1/answer", json=BODY, headers=KEY)).json()
    assert data["abstained"] is True and data["answer"] is None
    assert llm.calls == []


async def test_verify_false_skips_verification(client: AsyncClient, core: FakeCore) -> None:
    data = (await client.post("/v1/answer", json={**BODY, "verify": False}, headers=KEY)).json()
    assert data["verification_status"] == "skipped" and data["verification"] is None
    assert core.bodies("/v1/verify") == []


async def test_invented_citation_numbers_are_dropped(client: AsyncClient, llm: FakeLLM) -> None:
    llm.text = "Dato inventado [7] y real [1]."
    data = (await client.post("/v1/answer", json=BODY, headers=KEY)).json()
    assert [c["number"] for c in data["citations"]] == [1]


async def test_core_rejection_passes_through(
    client: AsyncClient, core: FakeCore, llm: FakeLLM
) -> None:
    core.search = lambda _: httpx.Response(
        429, json={"code": "http_429", "detail": "Rate limited"}, headers={"retry-after": "7"}
    )
    response = await client.post("/v1/answer", json=BODY, headers=KEY)
    assert response.status_code == 429
    assert response.headers["retry-after"] == "7"
    assert response.json()["code"] == "http_429"
    assert llm.calls == []


async def test_core_down_is_502(client: AsyncClient, core: FakeCore) -> None:
    def boom(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    core.search = boom
    response = await client.post("/v1/answer", json=BODY, headers=KEY)
    assert response.status_code == 502
    assert response.json()["code"] == "core_unavailable"


async def test_verify_down_keeps_the_answer(client: AsyncClient, core: FakeCore) -> None:
    core.verify = lambda _: httpx.Response(503, json={"code": "http_503", "detail": "x"})
    data = (await client.post("/v1/answer", json=BODY, headers=KEY)).json()
    assert data["answer"] and data["verification_status"] == "unavailable"
    assert data["verification"] is None


async def test_verify_rejected_keeps_the_answer(client: AsyncClient, core: FakeCore) -> None:
    core.verify = lambda _: httpx.Response(422, json={"code": "http_422", "detail": "x"})
    data = (await client.post("/v1/answer", json=BODY, headers=KEY)).json()
    assert data["answer"] and data["verification_status"] == "rejected"


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (LLMConfigError("x"), 503, "llm_not_configured"),
        (LLMTimeout("x"), 504, "llm_timeout"),
        (LLMRateLimited("x", retry_after=3.0), 429, "llm_rate_limited"),
        (LLMAuthError("secret-detail"), 502, "llm_unavailable"),
    ],
)
async def test_llm_errors_map_to_stable_codes(
    client: AsyncClient, llm: FakeLLM, error: Exception, status: int, code: str
) -> None:
    llm.error = error
    response = await client.post("/v1/answer", json=BODY, headers=KEY)
    assert response.status_code == status
    assert response.json()["code"] == code
    assert "secret-detail" not in response.text


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"query": "  "},
        {"query": "x", "top_k": 0},
        {"query": "x", "extra": 1},
        {"query": "x", "document_ids": []},
    ],
)
async def test_invalid_requests_are_422(client: AsyncClient, payload: dict[str, object]) -> None:
    response = await client.post("/v1/answer", json=payload, headers=KEY)
    assert response.status_code == 422
    assert response.json()["code"] == "http_422"


async def test_oversized_body_is_413(client: AsyncClient) -> None:
    response = await client.post(
        "/v1/answer", content=b"x" * 70_000, headers={**KEY, "content-type": "application/json"}
    )
    assert response.status_code == 413


async def test_health_and_ready(client: AsyncClient, core: FakeCore) -> None:
    assert (await client.get("/health")).json() == {"status": "ok"}
    assert (await client.get("/ready")).status_code == 200
    core.health = 503
    assert (await client.get("/ready")).status_code == 503
