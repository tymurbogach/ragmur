"""Subconjuntos fijos: muestreo determinista con datos inventados.

Ningún test toca datos reales ni sellados: los ids son cadenas inventadas.
"""

import pytest
from eval.external.subsets import sample_distractors


def test_mismo_seed_mismo_resultado() -> None:
    """La misma semilla da siempre la misma lista."""
    ids = [f"doc-{i}" for i in range(50)]
    assert sample_distractors(ids, [], 10, 20261204) == sample_distractors(ids, [], 10, 20261204)


def test_orden_de_entrada_no_importa() -> None:
    """El resultado no depende del orden en que lleguen los ids."""
    ids = [f"doc-{i}" for i in range(50)]
    assert sample_distractors(list(reversed(ids)), [], 10, 20261204) == sample_distractors(
        ids, [], 10, 20261204
    )


def test_excluidos_nunca_salen() -> None:
    """Los ids de `exclude` no aparecen aunque se pidan muchos."""
    ids = [f"doc-{i}" for i in range(20)]
    exclude = {"doc-0", "doc-1", "doc-2"}
    chosen = sample_distractors(ids, exclude, 17, 20261204)
    assert len(chosen) == 17
    assert not (set(chosen) & exclude)


def test_cero_devuelve_vacio() -> None:
    """Pedir cero distractores devuelve lista vacía."""
    assert sample_distractors(["a", "b"], [], 0, 20261204) == []


def test_sin_candidatos_bastantes_falla() -> None:
    """Si no hay bastantes, falla en lugar de devolver una lista corta."""
    with pytest.raises(ValueError):
        sample_distractors(["a", "b"], ["a"], 2, 20261204)
    with pytest.raises(ValueError):
        sample_distractors(["a"], [], -1, 20261204)
