"""Aviso `weak_evidence` de `/v1/answer`: la nota del reordenador decide."""

from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from services.answer.tests.support import FakeCore, FakeLLM, search_body, verify_body

from ragmur_answer.core.config import Settings

KEY = {"X-API-Key": "rgm_test_key"}
BODY = {"query": "¿Cuál es el plazo de entrega?"}


def scored(core: FakeCore, *scores: float, score_type: str = "reranker") -> None:
    body: dict[str, Any] = search_body(*(f"Fragmento {index}." for index in range(len(scores))))
    for item, score in zip(body["results"], scores, strict=True):
        item["score"], item["score_type"] = score, score_type
    core.search = lambda _: httpx.Response(200, json=body)


@pytest.mark.parametrize(
    ("scores", "expected"),
    [((0.2, -3.0), True), ((0.75, -3.0), False), ((-1.0, 4.2), False)],
)
async def test_the_best_chunk_decides(
    client: AsyncClient, core: FakeCore, scores: tuple[float, ...], expected: bool
) -> None:
    scored(core, *scores)
    data = (await client.post("/v1/answer", json=BODY, headers=KEY)).json()
    assert data["answer"] == "El plazo de entrega es de 48 horas [1]."
    assert data["weak_evidence"] is expected


async def test_fusion_scores_are_not_comparable(client: AsyncClient, core: FakeCore) -> None:
    scored(core, 0.03, score_type="rrf")
    data = (await client.post("/v1/answer", json=BODY, headers=KEY)).json()
    assert data["weak_evidence"] is None


async def test_no_warning_without_an_answer(
    client: AsyncClient, core: FakeCore, llm: FakeLLM
) -> None:
    scored(core, -5.0)
    llm.text = "NO_INFO"
    data = (await client.post("/v1/answer", json=BODY, headers=KEY)).json()
    assert data["answer"] is None and data["weak_evidence"] is None


async def test_no_warning_when_the_policy_removes_the_whole_answer(
    client: AsyncClient, core: FakeCore, settings: Settings
) -> None:
    settings.answer_unsupported_policy = "remove"
    scored(core, -5.0)
    core.verify = lambda _: httpx.Response(200, json=verify_body("unsupported"))
    data = (await client.post("/v1/answer", json=BODY, headers=KEY)).json()
    assert data["answer"] is None and data["weak_evidence"] is None


async def test_an_empty_threshold_turns_the_warning_off(
    client: AsyncClient, core: FakeCore, settings: Settings
) -> None:
    settings.answer_weak_evidence_score = None
    scored(core, -5.0)
    data = (await client.post("/v1/answer", json=BODY, headers=KEY)).json()
    assert data["answer"] and data["weak_evidence"] is None


@pytest.mark.parametrize(("value", "expected"), [("", None), ("1.5", 1.5)])
def test_threshold_comes_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, value: str, expected: float | None
) -> None:
    monkeypatch.setenv("ANSWER_WEAK_EVIDENCE_SCORE", value)
    assert Settings(_env_file=None).answer_weak_evidence_score == expected


def test_default_threshold_is_the_measured_cut() -> None:
    assert Settings(_env_file=None).answer_weak_evidence_score == 0.75


async def test_a_search_response_without_score_type_still_answers(
    client: AsyncClient, core: FakeCore
) -> None:
    body = search_body("El plazo de entrega es de 48 horas.")
    del body["results"][0]["score_type"]
    core.search = lambda _: httpx.Response(200, json=body)
    response = await client.post("/v1/answer", json=BODY, headers=KEY)
    assert response.status_code == 200
    assert response.json()["weak_evidence"] is None


@pytest.mark.parametrize(
    ("question", "english", "expected"),
    [
        ("What is the delivery time for the orders from the shop?", 1.75, 1.75),
        ("¿Cuál es el plazo de entrega para los pedidos de la tienda?", 1.75, 0.75),
        ("plazo", 1.75, 0.75),
        ("What is the delivery time for the orders from the shop?", None, 0.75),
    ],
)
def test_the_cut_depends_on_the_language(
    question: str, english: float | None, expected: float
) -> None:
    from ragmur_answer.generation.evidence import cut_for

    settings = Settings(_env_file=None, answer_weak_evidence_score_en=english)
    assert cut_for(settings, question, []) == expected


def test_turning_the_warning_off_turns_it_off_in_english_too() -> None:
    from ragmur_answer.generation.evidence import cut_for

    settings = Settings(
        _env_file=None, answer_weak_evidence_score=None, answer_weak_evidence_score_en=1.75
    )
    assert cut_for(settings, "What is the delivery time for the orders?", []) is None
