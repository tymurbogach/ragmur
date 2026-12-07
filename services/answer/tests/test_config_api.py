"""`GET/PUT /v1/config/llm`: cambio de modelo en caliente con lista permitida."""

from httpx import AsyncClient
from services.answer.tests.support import FakeLLM

from ragmur_answer.core.config import Settings
from ragmur_answer.llm.runtime import LLMRuntime

KEY = {"X-API-Key": "rgm_test_key"}
ADMIN = {"Authorization": "Bearer admin-secret"}


async def test_config_requires_admin_token(client: AsyncClient) -> None:
    assert (await client.get("/v1/config/llm")).status_code == 401
    bad = await client.put(
        "/v1/config/llm", json={"model": "test/model-b"}, headers={"Authorization": "Bearer nope"}
    )
    assert bad.status_code == 401


async def test_config_disabled_without_admin_token(client: AsyncClient) -> None:
    client._transport.app.state.resources.settings.admin_token = None  # type: ignore[attr-defined]
    response = await client.get("/v1/config/llm", headers=ADMIN)
    assert response.status_code == 403


async def test_get_lists_active_and_allowed(client: AsyncClient) -> None:
    data = (await client.get("/v1/config/llm", headers=ADMIN)).json()
    assert data == {"model": "test/model-a", "allowed": ["test/model-a", "test/model-b"]}


async def test_swap_applies_to_next_request_with_its_own_base(
    client: AsyncClient, llm: FakeLLM
) -> None:
    await client.post("/v1/answer", json={"query": "x"}, headers=KEY)
    response = await client.put("/v1/config/llm", json={"model": "test/model-b"}, headers=ADMIN)
    assert response.status_code == 200 and response.json()["model"] == "test/model-b"
    await client.post("/v1/answer", json={"query": "x"}, headers=KEY)
    assert [(c["model"], c["api_base"]) for c in llm.calls] == [
        ("test/model-a", "http://llm-a.test"),
        ("test/model-b", "http://llm-b.test"),
    ]


async def test_model_outside_the_list_is_rejected(client: AsyncClient) -> None:
    response = await client.put("/v1/config/llm", json={"model": "evil/model"}, headers=ADMIN)
    assert response.status_code == 422
    assert (await client.get("/v1/config/llm", headers=ADMIN)).json()["model"] == "test/model-a"


def test_runtime_swap_back_restores_the_configured_base(settings: Settings) -> None:
    runtime = LLMRuntime(settings)
    runtime.swap("test/model-b")
    runtime.swap("test/model-a")
    assert runtime.current().llm_api_base == "http://llm-a.test"
