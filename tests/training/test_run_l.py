"""Tests del lanzador del ciclo L (sin Skynet: se sustituyen las órdenes remotas)."""

from __future__ import annotations

from pathlib import Path

import pytest

from eval.phase1 import skynet
from training import run_l, run_q, run_x, select_q


def test_cycle_names_skynet_resources_and_data() -> None:
    assert run_l.L.container.startswith("ragmur-p1-")
    assert run_l.L.data == "/tmp/code/training/.data/l"
    assert "training/.data/l" in run_l.L.code


def test_practice_scores_mdeberta_fp16_on_the_q04_sets(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(run_x, "execute", lambda cycle, *command: calls.append(command))
    monkeypatch.setattr(skynet, "remote", lambda *args, **kwargs: '{"rows": []}')
    paths = run_l.score(
        run_l.MDEBERTA_TAG, "float16", run_q.PRACTICE, run_q.MDEBERTA, None, tmp_path
    )
    command = calls[0]
    assert command[command.index("--dtype") + 1] == "float16"
    assert command[command.index("--revision") + 1] == run_q.MDEBERTA[1]
    assert "--max-length" not in command
    assert [p.name for p in paths] == [f"{name}.scores.json" for name in run_q.PRACTICE]
    assert all(p.read_text(encoding="utf-8") == '{"rows": []}' for p in paths)


def test_exam_scores_both_models_once_and_locks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    scored: list[str] = []
    monkeypatch.setattr(run_x, "execute", lambda cycle, *command: scored.append(command[-1]))
    monkeypatch.setattr(skynet, "remote", lambda *args, **kwargs: '{"rows": []}')
    lock = tmp_path / "exam" / "lock.json"
    run_l.exam(lock)
    state = select_q.check_exam_lock(lock)
    assert sorted(state["scores"]) == [
        "b1-fp16/exam_esxnli_b.scores.json",
        "mdeberta-fp16/exam_esxnli_b.scores.json",
    ]
    assert scored == ["float16", "float16"]
    with pytest.raises(RuntimeError, match="ya se leyó"):
        run_l.exam(lock)
