"""Verificador MiniCheck con modelo y tokenizador simulados."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
import torch

from ragmur.verification.minicheck import MiniCheckVerifier, split_chunks, split_sentences


class FakeTokenizer:
    """Un token por palabra; el separador cuenta como un token."""

    sep_token = "</s>"
    eos_token = "</s>"

    def num_special_tokens_to_add(self, pair: bool = False) -> int:
        return 2

    def __call__(self, text: Any, **kwargs: Any) -> Any:
        if kwargs.get("add_special_tokens") is False:
            if isinstance(text, list):
                return {"input_ids": [[1] * len(t.split()) for t in text]}
            return {"input_ids": [1] * len(text.split())}
        self.last_texts = text
        batch = list(text)
        return _Batch({"input_ids": torch.ones((len(batch), 3), dtype=torch.long)})

    def decode(self, ids: list[int]) -> str:
        return " ".join("w" for _ in ids)


class _Batch(dict[str, Any]):
    def to(self, _device: str) -> "_Batch":
        return self


def _verifier(monkeypatch: pytest.MonkeyPatch, support: float = 0.9) -> MiniCheckVerifier:
    tokenizer = FakeTokenizer()
    model = Mock()
    model.config = SimpleNamespace(max_position_embeddings=514)
    model.side_effect = lambda **kw: SimpleNamespace(
        logits=torch.log(torch.tensor([[1 - support, support]] * kw["input_ids"].size(0)))
    )
    monkeypatch.setattr(
        "ragmur.verification.minicheck.AutoTokenizer.from_pretrained",
        Mock(return_value=tokenizer),
    )
    monkeypatch.setattr(
        "ragmur.verification.minicheck.AutoModelForSequenceClassification.from_pretrained",
        Mock(return_value=model),
    )
    return MiniCheckVerifier("model", "rev", "cpu", Path("/tmp"), chunk_tokens=400)


def test_context_and_binary_kind(monkeypatch: pytest.MonkeyPatch) -> None:
    verifier = _verifier(monkeypatch)
    assert verifier.max_length == 512
    assert verifier.label_kind == "binary"


def test_support_is_the_maximum_over_chunks_and_contradiction_is_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    verifier = _verifier(monkeypatch, support=0.8)
    premise = " ".join(f"Sentence number {i} says a thing." for i in range(200))
    scores = verifier.score_pairs([premise], ["A thing is said."], batch_size=4)
    assert len(scores) == 1
    assert scores[0][0] == pytest.approx(0.8, abs=1e-6)
    assert scores[0][1] == 0.0


def test_chunks_fit_with_the_claim_and_never_exceed_the_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    verifier = _verifier(monkeypatch)
    premise = " ".join(f"Sentence number {i} says a thing." for i in range(200))
    claim = "A thing is said by someone today."
    limit = verifier.max_length - verifier.special - len(claim.split())
    chunks = verifier.premise_chunks(premise, limit)
    assert len(chunks) > 1
    assert all(len(chunk.split()) <= limit for chunk in chunks)


def test_a_sentence_longer_than_the_limit_is_cut_by_tokens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    verifier = _verifier(monkeypatch)
    chunks = verifier.premise_chunks("word " * 1000, 400)
    assert [len(chunk.split()) for chunk in chunks] == [400, 400, 200]


def test_claim_is_never_truncated(monkeypatch: pytest.MonkeyPatch) -> None:
    verifier = _verifier(monkeypatch)
    verifier.score_pairs(["Some text here. More text there."], ["Claim words end"], 4)
    assert all(text.endswith("</s>Claim words end") for text in verifier.tokenizer.last_texts)


def test_rejects_blank_and_oversized_claims(monkeypatch: pytest.MonkeyPatch) -> None:
    verifier = _verifier(monkeypatch)
    with pytest.raises(ValueError, match="blank"):
        verifier.check_hypothesis("  ")
    with pytest.raises(ValueError, match="exceeds"):
        verifier.check_hypothesis("word " * 500)


def test_window_limit_and_alignment(monkeypatch: pytest.MonkeyPatch) -> None:
    verifier = _verifier(monkeypatch)
    verifier.max_windows = 2
    with pytest.raises(ValueError, match="Too many"):
        verifier.score_pairs(["x. " * 5 + "word " * 2000], ["claim"], 4)
    with pytest.raises(ValueError, match="align"):
        verifier.score_pairs(["a"], [], 4)
    assert verifier.score_pairs([], [], 4) == []


def test_sentence_helpers() -> None:
    assert split_sentences("One. Two!\nThree? Four") == ["One.", "Two!", "Three?", "Four"]
    assert list(split_chunks(["a", "b", "c"], [3, 3, 3], 6)) == [[0, 1], [2]]
    assert list(split_chunks(["a", "b"], [9, 1], 4)) == [[0], [1]]
