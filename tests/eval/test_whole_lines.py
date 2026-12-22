"""Brazo `whole_lines`: continuaciones que empiezan en un inicio de línea."""

from __future__ import annotations

from pathlib import Path

import pytest

from eval import whole_lines
from ragmur.ingestion import chunker


def test_line_end_with_no_other_line_in_the_overlap_starts_after_the_chunk() -> None:
    text = "a" * 50 + "\n" + "b" * 50
    assert whole_lines.whole_line_start(text, 20, 51) == 51


def test_a_line_inside_the_overlap_is_where_the_continuation_starts() -> None:
    text = "uno dos\ntres cuatro\ncinco\n"
    assert whole_lines.whole_line_start(text, 3, len(text)) == text.index("tres")


def test_blank_lines_before_the_continuation_are_skipped() -> None:
    text = "uno\n\n\ndos\n"
    assert whole_lines.whole_line_start(text, 1, 6) == 6


def test_a_cut_inside_a_line_keeps_the_word_boundary_rule() -> None:
    text = "una frase larga que sigue sin salto de línea"
    assert whole_lines.whole_line_start(text, 10, 30) == whole_lines.WORD_START(text, 10, 30)


def test_the_production_rule_is_back_after_the_block() -> None:
    with whole_lines.applied(True):
        assert chunker._snap_to_word_start is whole_lines.whole_line_start
    assert chunker._snap_to_word_start is whole_lines.WORD_START


def test_the_production_rule_is_back_after_an_error() -> None:
    with pytest.raises(RuntimeError), whole_lines.applied(True):
        raise RuntimeError
    assert chunker._snap_to_word_start is whole_lines.WORD_START


def test_long_rows_never_open_a_chunk_mid_line_and_lose_no_text(tmp_path: Path) -> None:
    rows = "".join(f"- 2030-02-{n:02d} | Globex {n} | {'y' * 160} | {n}\n" for n in range(1, 21))
    path = tmp_path / "lista.md"
    text = f"# Lista\n\n{rows}"
    path.write_text(text, encoding="utf-8")
    production = whole_lines.split_markdown(path, whole_lines=False)
    lines = whole_lines.split_markdown(path, whole_lines=True)
    assert any(text[c.start - 1] != "\n" for c in production if c.start)
    assert all(text[c.start - 1] == "\n" for c in lines if c.start)
    covered = set().union(*(range(c.start, c.end) for c in lines))
    assert covered == set(range(len(text)))
