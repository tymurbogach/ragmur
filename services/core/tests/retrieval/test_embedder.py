from pathlib import Path
from typing import Any, ClassVar

import pytest

from ragmur.retrieval import embedder as module
from ragmur.retrieval.embedder import DenseEmbedder


class FakeModel:
    prompts: ClassVar[dict[str, str]] = {"web_search_query": "Instruct: search\nQuery: "}

    def __init__(self, *_: Any, **__: Any) -> None:
        self.calls: list[str | None] = []

    def get_embedding_dimension(self) -> int:
        return 1024

    def encode(self, texts: list[str], **kwargs: Any) -> Any:
        self.calls.append(kwargs["prompt_name"])

        class Vectors:
            def tolist(self) -> list[list[float]]:
                return [[0.0] * 3 for _ in texts]

        return Vectors()


def build(monkeypatch: pytest.MonkeyPatch, prompt_name: str | None) -> DenseEmbedder:
    monkeypatch.setattr(module, "SentenceTransformer", FakeModel)
    return DenseEmbedder("m", "r", "cpu", Path("."), prompt_name)


def test_documents_never_use_the_query_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    embedder = build(monkeypatch, "web_search_query")
    embedder.embed(["a"], 1)
    embedder.embed_query(["a"], 1)
    assert embedder.model.calls == [None, "web_search_query"]


def test_query_prompt_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    embedder = build(monkeypatch, None)
    embedder.embed_query(["a"], 1)
    assert embedder.model.calls == [None]


def test_unknown_query_prompt_fails_at_start(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(RuntimeError, match="no prompt named"):
        build(monkeypatch, "missing")
