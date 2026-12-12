"""`training.score_m`: la opción `--dtype` sigue el camino del servicio."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

from training import score_m


def test_dtype_defaults_to_float32() -> None:
    args = score_m.parse_args(["in.jsonl", "--output", "out", "--model", "m"])
    assert args.dtype == "float32"


def test_dtype_accepts_float16_and_rejects_others() -> None:
    args = score_m.parse_args(["in.jsonl", "--output", "out", "--model", "m", "--dtype", "float16"])
    assert args.dtype == "float16"
    with pytest.raises(SystemExit):
        score_m.parse_args(["in.jsonl", "--output", "out", "--model", "m", "--dtype", "bfloat16"])


def test_float16_is_rejected_for_minicheck() -> None:
    argv = ["in.jsonl", "--output", "out", "--model", "m", "--kind", "minicheck"]
    with pytest.raises(SystemExit):
        score_m.parse_args([*argv, "--dtype", "float16"])
    assert score_m.parse_args(argv).dtype == "float32"


def test_load_forwards_dtype_to_service_verifier(monkeypatch: pytest.MonkeyPatch) -> None:
    """`load` construye el `NliVerifier` del servicio con la precisión pedida."""
    from ragmur.core.config import Settings
    from ragmur.verification import nli

    settings = Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://localhost/db",
        api_key_hmac_secret="test-secret",
        embedding_device="cpu",
    )
    monkeypatch.setattr("ragmur.core.config.get_settings", lambda: settings)
    built = Mock()
    monkeypatch.setattr(nli, "NliVerifier", built)
    score_m.load("nli", "./modelo", "0" * 64, None, None, "float16")
    assert built.call_args.kwargs["dtype"] == "float16"
    score_m.load("nli", "./modelo", "0" * 64, None)
    assert built.call_args.kwargs["dtype"] == "float32"


def test_main_forwards_dtype_and_records_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`main` pasa `--dtype` a `load` y lo guarda en la salida sin cambiar su forma."""
    source = tmp_path / "set.jsonl"
    source.write_text(
        json.dumps(
            {"id": "a", "label": "supported", "group": "g", "hypothesis": "h", "premises": ["p"]}
        )
        + "\n",
        encoding="utf-8",
    )
    verifier = Mock()
    verifier.max_length = 512
    verifier.score_pairs.return_value = [(0.9, 0.05)]
    calls: list[tuple[Any, ...]] = []

    def fake_load(*args: Any) -> Mock:
        calls.append(args)
        return verifier

    monkeypatch.setattr(score_m, "load", fake_load)
    output = tmp_path / "out"
    score_m.main([str(source), "--output", str(output), "--model", "m", "--dtype", "float16"])
    assert calls == [("nli", "m", "main", None, None, "float16")]
    report = json.loads((output / "set.scores.json").read_text(encoding="utf-8"))
    assert report["dtype"] == "float16"
    assert set(report) == {
        "model",
        "kind",
        "max_length",
        "joined",
        "dtype",
        "seconds",
        "latency",
        "peak_gib",
        "rows",
    }
    assert report["rows"][0]["entailment"] == 0.9
