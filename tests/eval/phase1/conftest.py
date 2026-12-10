"""Ningún test de etapas sube pesos reales a Skynet."""

from __future__ import annotations

import pytest

from eval.phase1 import weights


@pytest.fixture(autouse=True)
def _no_weight_upload(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    """Sustituye la subida de pesos salvo en los tests del propio módulo."""
    if request.node.module.__name__.endswith("test_weights"):
        return
    monkeypatch.setattr(weights, "ensure", lambda host, run_id, image: None)
