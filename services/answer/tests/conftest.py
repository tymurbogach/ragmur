"""Fixtures de `answer`: aplicación en memoria, `core` simulado y LLM simulado."""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from services.answer.tests.support import FakeCore, FakeLLM

from ragmur_answer.api.deps import Resources
from ragmur_answer.client.core import CoreClient
from ragmur_answer.core.config import Settings, get_settings
from ragmur_answer.llm.runtime import LLMRuntime
from ragmur_answer.main import create_app


@pytest.fixture(autouse=True)
def fresh_settings() -> None:
    get_settings.cache_clear()


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        core_url="http://core.test",
        llm_model="test/model-a",
        llm_api_base="http://llm-a.test",
        llm_allowed_models=["test/model-b"],
        llm_model_bases={"test/model-b": "http://llm-b.test"},
        admin_token="admin-secret",
    )


@pytest.fixture
def core() -> FakeCore:
    return FakeCore()


@pytest.fixture
def llm(monkeypatch: pytest.MonkeyPatch) -> FakeLLM:
    fake = FakeLLM()
    monkeypatch.setattr("ragmur_answer.generation.generator.complete", fake)
    return fake


@pytest.fixture
def judge(monkeypatch: pytest.MonkeyPatch) -> FakeLLM:
    """LLM simulado del verificador, separado del que redacta."""
    fake = FakeLLM()
    fake.text = "SUPPORTED"
    monkeypatch.setattr("ragmur_answer.verification.judge.complete", fake)
    return fake


@pytest.fixture
async def client(
    settings: Settings, core: FakeCore, llm: FakeLLM, judge: FakeLLM
) -> AsyncIterator[AsyncClient]:
    app = create_app()
    core_client = CoreClient(
        settings.core_url, settings.core_timeout_seconds, httpx.MockTransport(core.handler)
    )
    app.state.resources = Resources(settings=settings, core=core_client, llm=LLMRuntime(settings))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://answer.test") as http:
        yield http
    await core_client.aclose()
