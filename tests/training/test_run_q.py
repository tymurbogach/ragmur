"""Tests del candado de una lectura del examen del ciclo Q."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from training import run_q, select_q


def test_lock_opens_records_and_blocks_a_second_read(tmp_path: Path) -> None:
    lock = tmp_path / "exam" / "lock.json"
    run_q.open_lock(lock)
    scores = lock.parent / "b1-fp32" / "exam_mface.scores.json"
    scores.parent.mkdir()
    scores.write_text("{}", encoding="utf-8")
    run_q.record(lock, [scores])
    assert select_q.check_exam_lock(lock)["runs"] == 1
    with pytest.raises(RuntimeError, match="ya se leyó"):
        run_q.open_lock(lock)


def test_lock_without_scores_can_be_reopened(tmp_path: Path) -> None:
    lock = tmp_path / "lock.json"
    run_q.open_lock(lock)
    state = run_q.open_lock(lock)
    assert state == {"runs": 1, "scores": {}}
    assert json.loads(lock.read_text(encoding="utf-8"))["runs"] == 1


def test_lock_refuses_when_scores_exist_without_a_lock_entry(tmp_path: Path) -> None:
    lock = tmp_path / "lock.json"
    (tmp_path / "b1-fp32").mkdir()
    (tmp_path / "b1-fp32" / "exam_mface.scores.json").write_text("{}", encoding="utf-8")
    with pytest.raises(RuntimeError, match="ya hay puntuaciones"):
        run_q.open_lock(lock)
