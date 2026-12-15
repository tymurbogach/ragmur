"""`ANSWER_UNSUPPORTED_POLICY`: qué pasa con las frases sin respaldo."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from services.answer.tests.support import FakeCore, FakeLLM, search_body

from ragmur_answer.core.config import Settings
from ragmur_answer.generation.policy import remove_sentences

KEY = {"X-API-Key": "rgm_test_key"}
QUERY = {"query": "¿Qué plazo y qué coste tiene?"}
ANSWER = "El plazo es de 48 horas [1].\nEl envío es gratis [2]."
SENTENCES = ["El plazo es de 48 horas.", "El envío es gratis."]


def _verify(*verdicts: str) -> dict[str, Any]:
    return {
        "claims": [
            {"text": text, "verdict": verdict, "score": 0.5, "best_chunk_id": None}
            for text, verdict in zip(SENTENCES, verdicts, strict=True)
        ],
        "summary": {"supported": 1, "weak": 0, "unsupported": 1, "contradicted": 0},
    }


@pytest.fixture
def two_sentences(core: FakeCore, llm: FakeLLM, settings: Settings) -> None:
    llm.text = ANSWER
    core.search = lambda _: httpx.Response(200, json=search_body("uno", "dos"))
    settings.answer_unsupported_policy = "remove"


@pytest.mark.parametrize(
    ("text", "bad", "expected"),
    [
        (ANSWER, {1}, "El plazo es de 48 horas [1]."),
        (ANSWER, {0}, "El envío es gratis [2]."),
        (ANSWER, {0, 1}, ""),
        ("El plazo es de 48 horas. [1] El envío es gratis. [2]", {0}, "El envío es gratis. [2]"),
        (
            "- El plazo es de 48 horas [1].\n- El envío es gratis [2].",
            {1},
            "- El plazo es de 48 horas [1].",
        ),
    ],
)
def test_remove_sentences_keeps_the_rest_with_its_citations(
    text: str, bad: set[int], expected: str
) -> None:
    claims = SENTENCES
    if text.startswith("- "):
        claims = ["- El plazo es de 48 horas.", "- El envío es gratis."]
    assert remove_sentences(text, claims, bad) == expected


def test_remove_sentences_fails_closed_when_a_sentence_is_not_found() -> None:
    assert remove_sentences(ANSWER, ["Otra cosa."], {0}) == ""


async def test_default_policy_only_marks(client: AsyncClient, core: FakeCore, llm: FakeLLM) -> None:
    llm.text = ANSWER
    core.verify = lambda _: httpx.Response(200, json=_verify("supported", "unsupported"))
    data = (await client.post("/v1/answer", json=QUERY, headers=KEY)).json()
    assert data["answer"] == ANSWER
    assert [c["removed"] for c in data["verification"]["claims"]] == [False, False]


@pytest.mark.usefixtures("two_sentences")
@pytest.mark.parametrize("verdict", ["unsupported", "contradicted"])
async def test_remove_drops_the_sentence_and_its_citation(
    client: AsyncClient, core: FakeCore, verdict: str
) -> None:
    core.verify = lambda _: httpx.Response(200, json=_verify("weak", verdict))
    data = (await client.post("/v1/answer", json=QUERY, headers=KEY)).json()
    assert data["answer"] == "El plazo es de 48 horas [1]."
    assert [c["number"] for c in data["citations"]] == [1]
    assert [c["removed"] for c in data["verification"]["claims"]] == [False, True]


@pytest.mark.usefixtures("two_sentences")
async def test_remove_with_nothing_left_returns_no_text(
    client: AsyncClient, core: FakeCore
) -> None:
    core.verify = lambda _: httpx.Response(200, json=_verify("unsupported", "unsupported"))
    data = (await client.post("/v1/answer", json=QUERY, headers=KEY)).json()
    assert data["answer"] is None and data["citations"] == []
    assert data["abstained"] is False


@pytest.mark.usefixtures("two_sentences")
async def test_remove_withholds_the_answer_when_it_cannot_verify(
    client: AsyncClient, core: FakeCore
) -> None:
    core.verify = lambda _: httpx.Response(503)
    data = (await client.post("/v1/answer", json=QUERY, headers=KEY)).json()
    assert data["verification_status"] == "unavailable"
    assert data["answer"] is None and data["citations"] == []


@pytest.mark.usefixtures("two_sentences")
async def test_remove_drops_the_sentences_the_llm_did_not_judge(
    client: AsyncClient, core: FakeCore, settings: Settings, judge: FakeLLM
) -> None:
    core.verify = lambda _: httpx.Response(200, json=_verify("supported", "supported"))
    settings.llm_verifier_max_claims = 1
    data = (await client.post("/v1/answer", json={**QUERY, "verifier": "llm"}, headers=KEY)).json()
    assert data["verification_status"] == "partial"
    assert data["answer"] == "El plazo es de 48 horas [1]."


@pytest.mark.usefixtures("two_sentences")
async def test_remove_refuses_to_skip_verification(client: AsyncClient, core: FakeCore) -> None:
    response = await client.post("/v1/answer", json={**QUERY, "verify": False}, headers=KEY)
    assert response.status_code == 422
    assert core.requests == []
