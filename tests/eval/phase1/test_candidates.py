"""Registro cerrado de candidatos NLI (V02)."""

import pytest

from eval.phase1 import candidates


def test_registry_is_closed() -> None:
    """Solo `base`, `C1`, `C2`, `C3` y `C4`; cada uno con sus campos."""
    assert sorted(candidates.CANDIDATES) == ["C1", "C2", "C3", "C4", "base"]
    for spec in candidates.CANDIDATES.values():
        assert spec.model and spec.revision and spec.label_kind and spec.license
        assert len(spec.revision) == 40
        assert (spec.tokenizer is None) == (spec.tokenizer_revision is None)


def test_c1_and_c3_share_sentencepiece_tokenizer() -> None:
    """C1 y C3 usan el tokenizador de `FacebookAI/xlm-roberta-large`."""
    for candidate_id in ("C1", "C3"):
        spec = candidates.CANDIDATES[candidate_id]
        assert spec.tokenizer == "FacebookAI/xlm-roberta-large"
        assert spec.tokenizer_revision == "c23d21b0620b635a76227c604d44e43a9f0ee389"
        assert spec.label_kind == "three-way"
    assert (
        candidates.XLM_ROBERTA_SENTENCEPIECE_SHA256
        == "cfc8146abe2a0488e9e2a0c56de7952f7c11ab059eca145a0a727afce0db2865"
    )


def test_c4_is_binary_and_mit() -> None:
    """C4 es binario (`entailment` frente a `not_entailment`) y MIT."""
    spec = candidates.CANDIDATES["C4"]
    assert spec.model == "MoritzLaurer/bge-m3-zeroshot-v2.0"
    assert spec.revision == "9abf1c8aaeb82a2447809c20753ed0b106b76652"
    assert spec.label_kind == "binary"
    assert spec.tokenizer is None
    assert spec.license == "MIT"


def test_resolve_defaults_to_base_and_rejects_unknown() -> None:
    """Vacío significa `base`; un `id` fuera del registro es `ValueError`."""
    assert candidates.resolve_candidate(None).id == "base"
    assert candidates.resolve_candidate("  ").id == "base"
    assert candidates.resolve_candidate("C2").model.endswith("mnli-xnli")
    with pytest.raises(ValueError, match="desconocido"):
        candidates.resolve_candidate("C9")
