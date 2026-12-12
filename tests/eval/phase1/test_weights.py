"""Volumen de pesos de B1 por ejecución, sin red ni Skynet."""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path
from typing import Any

import pytest

from eval.phase1 import skynet, weights


def _local(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    folder = tmp_path / "b1"
    folder.mkdir()
    (folder / "model.safetensors").write_bytes(b"pesos")
    digest = hashlib.sha256(b"pesos").hexdigest()
    monkeypatch.setenv(weights.LOCAL_ENV, str(folder))
    monkeypatch.setattr(weights, "expected_sha256", lambda: digest)
    return digest


def test_mount_es_de_solo_lectura_y_con_prefijo() -> None:
    assert weights.mount_args("r1") == [
        "-v",
        "ragmur-p1-r1-weights:/tmp/models/verifiers:ro",
    ]


def test_la_ruta_por_defecto_cae_en_el_montaje() -> None:
    from ragmur.core.config import Settings

    default = str(Settings.model_fields["nli_model"].default)
    assert str(Path("/tmp") / default) == f"{weights.MOUNT}/{weights.FOLDER}"


def test_falla_si_los_pesos_locales_no_coinciden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _local(tmp_path, monkeypatch)
    monkeypatch.setattr(weights, "expected_sha256", lambda: "0" * 64)
    with pytest.raises(skynet.SkynetError, match="ausentes o distintos"):
        weights.ensure("host", "r1", "imagen")


def test_no_sube_si_el_volumen_ya_tiene_la_huella(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    digest = _local(tmp_path, monkeypatch)
    calls: list[tuple[str, ...]] = []

    def fake_remote(host: Any, *args: str, timeout: float = 120.0) -> str:
        calls.append(args)
        if args[:3] == ("docker", "volume", "ls"):
            return "ragmur-p1-r1-weights"
        return f"{digest}  /w/es-b1-epoch1/model.safetensors"

    monkeypatch.setattr(skynet, "remote", fake_remote)
    monkeypatch.setattr(subprocess, "Popen", pytest.fail)
    weights.ensure("host", "r1", "imagen")
    assert not any(args[:3] == ("docker", "volume", "create") for args in calls)


def test_sube_y_comprueba_la_huella(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    digest = _local(tmp_path, monkeypatch)
    uploaded = {"done": False}

    def fake_remote(host: Any, *args: str, timeout: float = 120.0) -> str:
        if args[:3] == ("docker", "volume", "ls"):
            return ""
        if "sha256sum" in args:
            return f"{digest}  x" if uploaded["done"] else ""
        return ""

    class FakePack:
        stdout = None

        def __init__(self, argv: list[str], stdout: Any) -> None:
            assert argv[0] == "tar"
            assert "--mode=a+rX" in argv

        def wait(self, timeout: float) -> int:
            return 0

    def fake_run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        assert "ragmur-p1-r1-weights:/w" in argv
        uploaded["done"] = True
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    monkeypatch.setattr(skynet, "remote", fake_remote)
    monkeypatch.setattr(subprocess, "Popen", FakePack)
    monkeypatch.setattr(subprocess, "run", fake_run)
    weights.ensure("host", "r1", "imagen")
    assert uploaded["done"]


def test_el_servicio_recibe_la_ruta_absoluta_del_montaje() -> None:
    assert weights.service_env() == [
        "-e",
        "NLI_MODEL=/tmp/models/verifiers/es-b1-epoch1",
        "-e",
        "NLI_DTYPE=float16",
    ]


def test_remove_volumes_solo_por_etiqueta(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, ...]] = []

    def fake_remote(host: Any, *args: str, timeout: float = 120.0) -> str:
        calls.append(args)
        if args[:3] == ("docker", "volume", "ls"):
            assert f"label={skynet.label('r1')}" in args
            return "ragmur-p1-r1-weights\nocupado"
        if args[-1] == "ocupado":
            raise skynet.SkynetError("en uso")
        return ""

    monkeypatch.setattr(skynet, "remote", fake_remote)
    assert skynet.remove_volumes("host", "r1") == ["ocupado"]
    assert ("docker", "volume", "rm", "ragmur-p1-r1-weights") in calls
