"""Modo `verifier=llm`: el juez por frase y su uso en `POST /v1/answer`."""

import asyncio

import httpx
import pytest
from httpx import AsyncClient
from pydantic import ValidationError
from services.answer.tests.support import FakeCore, FakeLLM, verify_body

from ragmur_answer.core.config import Settings
from ragmur_answer.llm.provider import LLMRateLimited
from ragmur_answer.llm.runtime import LLMRuntime
from ragmur_answer.verification import claims as claims_module
from ragmur_answer.verification.judge import build_messages, parse_label

KEY = {"X-API-Key": "rgm_test_key"}
BODY = {"query": "¿Cuál es el plazo de entrega?", "verifier": "llm"}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("SUPPORTED", "supported"),
        ("**Unsupported**.", "unsupported"),
        ("<think>puede que no</think>\ncontradicted", "contradicted"),
        ("The sentence is SUPPORTED", None),
        ("SUPPORTED UNSUPPORTED", None),
        ("", None),
    ],
)
def test_parse_label_accepts_only_one_label(text: str, expected: str | None) -> None:
    assert parse_label(text) == expected


def test_messages_delimit_fragments_and_sentence() -> None:
    user = build_messages("Frase.", ["uno", "dos"])[1].content
    assert '<fragmento n="2">\ndos\n</fragmento>' in user
    assert user.endswith("<frase>\nFrase.\n</frase>")


def test_verifier_model_must_be_in_the_allowed_list() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, llm_model="test/a", llm_verifier_model="test/other")


def test_verifier_model_takes_its_own_api_base(settings: Settings) -> None:
    own = settings.model_copy(update={"llm_verifier_model": "test/model-b"})
    runtime = LLMRuntime(own)
    verifier = runtime.verifier(runtime.current())
    assert (verifier.llm_model, verifier.llm_api_base) == ("test/model-b", "http://llm-b.test")


@pytest.mark.parametrize(
    ("verifier_model", "verifier_key", "expected_key", "keeps_headers"),
    [
        ("test/model-c", None, "writer-key", True),
        ("other/model", None, None, False),
        ("other/model", "verifier-key", "verifier-key", False),
        ("test/model-b", None, None, False),  # mismo proveedor, otra dirección base
    ],
)
def test_writer_secrets_stay_with_their_destination(
    settings: Settings,
    verifier_model: str,
    verifier_key: str | None,
    expected_key: str | None,
    keeps_headers: bool,
) -> None:
    own = Settings(
        _env_file=None,
        llm_model="test/model-a",
        llm_api_base="http://llm-a.test",
        llm_allowed_models=[verifier_model],
        llm_model_bases={
            "test/model-b": "http://llm-b.test",
            "test/model-c": "http://llm-a.test",
        },
        llm_api_key="writer-key",
        llm_extra_headers={"x-secret": "1"},
        llm_think=False,
        llm_verifier_model=verifier_model,
        llm_verifier_api_key=verifier_key,
    )
    runtime = LLMRuntime(own)
    verifier = runtime.verifier(runtime.current())
    key = verifier.llm_api_key.get_secret_value() if verifier.llm_api_key else None
    assert key == expected_key
    assert (verifier.llm_extra_headers == {"x-secret": "1"}) is keeps_headers
    assert (verifier.llm_think is False) is keeps_headers


async def test_llm_verdict_replaces_nli_and_keeps_it_aside(
    client: AsyncClient, core: FakeCore, judge: FakeLLM
) -> None:
    judge.text = "CONTRADICTED"
    data = (await client.post("/v1/answer", json=BODY, headers=KEY)).json()
    assert data["verifier"] == "llm" and data["verification_status"] == "ok"
    claim = data["verification"]["claims"][0]
    assert claim["verdict"] == "contradicted" and claim["nli_verdict"] == "supported"
    assert claim["score"] is None and claim["best_chunk_id"] is None
    assert data["verification"]["summary"]["contradicted"] == 1
    prompt = judge.calls[0]["messages"][1].content
    assert "El plazo de entrega es de 48 horas." in prompt


async def test_default_mode_is_nli_and_does_not_call_the_judge(
    client: AsyncClient, judge: FakeLLM
) -> None:
    body = {"query": BODY["query"]}
    data = (await client.post("/v1/answer", json=body, headers=KEY)).json()
    assert data["verifier"] == "nli"
    assert data["verification"]["claims"][0]["score"] == 0.97
    assert judge.calls == []


async def test_llm_mode_keeps_owner_scope(
    client: AsyncClient, core: FakeCore, judge: FakeLLM
) -> None:
    await client.post("/v1/answer", json={**BODY, "owner_id": "u1"}, headers=KEY)
    assert core.bodies("/v1/search")[0]["owner_id"] == "u1"
    assert core.bodies("/v1/verify")[0]["owner_id"] == "u1"
    assert len(judge.calls) == 1


async def test_unreadable_label_never_supports(client: AsyncClient, judge: FakeLLM) -> None:
    judge.text = "Yes, it looks supported."
    data = (await client.post("/v1/answer", json=BODY, headers=KEY)).json()
    assert data["verification"]["claims"][0]["verdict"] == "unsupported"


async def test_llm_error_keeps_the_answer_without_verdicts(
    client: AsyncClient, judge: FakeLLM
) -> None:
    judge.error = LLMRateLimited("busy")
    response = await client.post("/v1/answer", json=BODY, headers=KEY)
    data = response.json()
    assert response.status_code == 200 and data["answer"]
    assert data["verification_status"] == "unavailable" and data["verification"] is None


async def test_claims_over_the_limit_make_it_partial(
    client: AsyncClient, core: FakeCore, settings: Settings, judge: FakeLLM
) -> None:
    body = verify_body()
    body["claims"] = [body["claims"][0], {**body["claims"][0], "text": "Otra frase."}]
    core.verify = lambda _: httpx.Response(200, json=body)
    settings.llm_verifier_max_claims = 1
    data = (await client.post("/v1/answer", json=BODY, headers=KEY)).json()
    assert data["verification_status"] == "partial"
    assert [c["verdict"] for c in data["verification"]["claims"]] == ["supported", None]
    assert len(judge.calls) == 1


async def test_deadline_stops_the_judge(monkeypatch: pytest.MonkeyPatch) -> None:
    async def slow(*_: object, **__: object) -> None:
        await asyncio.sleep(5)

    monkeypatch.setattr(claims_module, "judge_sentence", slow)
    results = await claims_module.judge_claims(
        ["a", "b"],
        ["texto"],
        settings=Settings(_env_file=None, llm_model="test/a"),
        max_claims=5,
        timeout_seconds=0.01,
    )
    assert results == [None, None]


async def test_invalid_verifier_is_422(client: AsyncClient, core: FakeCore) -> None:
    response = await client.post("/v1/answer", json={"query": "q", "verifier": "otro"}, headers=KEY)
    assert response.status_code == 422
    assert core.requests == []
