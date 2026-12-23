"""Registro cerrado de candidatos NLI (V02)."""

import pytest

from eval.phase1 import candidates


def test_registry_is_closed() -> None:
    """Solo `base`, `mdeberta`, `C2` y `C4`; cada uno con sus campos."""
    from ragmur.core.config import is_local_model

    assert sorted(candidates.CANDIDATES) == ["C2", "C4", "base", "mdeberta"]
    for spec in candidates.CANDIDATES.values():
        assert spec.model and spec.revision and spec.label_kind and spec.license
        # Hugging Face: hash de confirmación; carpeta local: SHA-256 de los pesos.
        assert len(spec.revision) == (64 if is_local_model(spec.model) else 40)


def test_c4_is_binary_and_mit() -> None:
    """C4 es binario (`entailment` frente a `not_entailment`) y MIT."""
    spec = candidates.CANDIDATES["C4"]
    assert spec.model == "MoritzLaurer/bge-m3-zeroshot-v2.0"
    assert spec.revision == "9abf1c8aaeb82a2447809c20753ed0b106b76652"
    assert spec.label_kind == "binary"
    assert spec.license == "MIT"


def test_resolve_defaults_to_base_and_rejects_unknown() -> None:
    """Vacío significa `base`; un `id` fuera del registro es `ValueError`."""
    assert candidates.resolve_candidate(None).id == "base"
    assert candidates.resolve_candidate("  ").id == "base"
    assert candidates.resolve_candidate("C2").model.endswith("mnli-xnli")
    with pytest.raises(ValueError, match="desconocido"):
        candidates.resolve_candidate("C9")


def test_base_es_el_modelo_por_defecto_del_servicio() -> None:
    from ragmur.core.config import Settings

    fields = Settings.model_fields
    spec = candidates.CANDIDATES["base"]
    assert spec.model == fields["nli_model"].default
    assert spec.revision == fields["nli_revision"].default
