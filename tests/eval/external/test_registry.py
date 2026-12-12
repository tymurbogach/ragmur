"""Tests del registro de conjuntos externos (ficheros inventados, sin red)."""

from hashlib import sha256
from pathlib import Path

import pytest
from eval.external.registry import ExternalFile, RegistryError

from eval.external import registry


def _entry(tmp_path: Path, name: str, content: bytes) -> ExternalFile:
    """Crea un fichero inventado y su entrada de registro con el hash real."""
    (tmp_path / name).write_bytes(content)
    return ExternalFile(
        dataset_id="fake-set",
        relative_path=name,
        language="es",
        sha256=sha256(content).hexdigest(),
        source="fichero inventado para el test",
    )


def test_verify_passes_when_intact(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(registry, "REGISTRY", (_entry(tmp_path, "a.txt", b"hola"),))
    assert registry.verify(tmp_path) == []


def test_verify_reports_missing_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        registry,
        "REGISTRY",
        (
            ExternalFile(
                dataset_id="fake-set",
                relative_path="falta.txt",
                language="es",
                sha256="0" * 64,
                source="fichero inventado para el test",
            ),
        ),
    )
    problems = registry.verify(tmp_path)
    assert len(problems) == 1
    assert problems[0].startswith("missing: falta.txt")


def test_verify_reports_hash_change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "a.txt").write_bytes(b"contenido cambiado")
    monkeypatch.setattr(
        registry,
        "REGISTRY",
        (
            ExternalFile(
                dataset_id="fake-set",
                relative_path="a.txt",
                language="es",
                sha256=sha256(b"contenido original").hexdigest(),
                source="fichero inventado para el test",
            ),
        ),
    )
    problems = registry.verify(tmp_path)
    assert len(problems) == 1
    assert problems[0].startswith("hash mismatch: a.txt")


def test_ensure_raises_on_problems(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(registry, "REGISTRY", ())
    registry.ensure(tmp_path)  # Sin entradas no hay problemas.
    monkeypatch.setattr(
        registry,
        "REGISTRY",
        (
            ExternalFile(
                dataset_id="fake-set",
                relative_path="falta.txt",
                language="es",
                sha256="0" * 64,
                source="fichero inventado para el test",
            ),
        ),
    )
    with pytest.raises(RegistryError, match=r"missing: falta\.txt"):
        registry.ensure(tmp_path)


def test_ensure_without_names_skips_q_datasets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Preparar una etapa R no exige los ficheros del ciclo Q (Q01)."""
    r_entry = _entry(tmp_path, "r.txt", b"r")
    missing_q = ExternalFile(
        dataset_id="mface",
        relative_path="mface/falta.csv",
        language="multi",
        sha256="0" * 64,
        source="fichero inventado para el test",
    )
    monkeypatch.setattr(registry, "REGISTRY", (r_entry, missing_q))
    registry.ensure(tmp_path)
    assert registry.r_datasets() == {"fake-set"}
    with pytest.raises(RegistryError, match=r"missing: mface/falta\.csv"):
        registry.ensure(tmp_path, names={"mface"})
    assert registry.verify(tmp_path, names={"fake-set"}) == []
    assert registry.verify(tmp_path) == ["missing: mface/falta.csv"]


def test_q_datasets_are_registered() -> None:
    ids = {entry.dataset_id for entry in registry.REGISTRY}
    assert ids >= registry.Q_DATASETS
    eswiki = [e for e in registry.REGISTRY if e.dataset_id == "eswiki-corpus"]
    assert len(eswiki) == 11
