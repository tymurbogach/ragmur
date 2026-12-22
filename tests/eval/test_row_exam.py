"""Examen de filas: documentos inventados, casos y nota por valor exacto."""

from __future__ import annotations

import random

import pytest
from eval.row_exam import Case

from eval import row_exam


def test_documents_repeat_with_the_same_seed() -> None:
    first = row_exam.make_documents(seed=7, count=2)
    again = row_exam.make_documents(seed=7, count=2)
    assert [d.text for d in first] == [d.text for d in again]


@pytest.mark.parametrize("table", [True, False])
def test_rows_are_long_and_each_asked_value_is_unique(table: bool) -> None:
    rows = row_exam.make_rows(random.Random(3), table)
    assert all(150 <= len(row.line) <= 300 for row in rows)
    assert len({(row.company, row.role) for row in rows}) == len(rows)
    for field in row_exam.FIELDS:
        assert len({row.values[field] for row in rows}) == len(rows)


def test_document_rows_sit_where_the_starts_say() -> None:
    document = row_exam.make_documents(seed=5, count=1)[0]
    for start, row in zip(document.starts, document.rows, strict=True):
        assert document.text[start : start + len(row.line)] == row.line


def test_each_case_opens_with_the_previous_row_tail() -> None:
    exam = row_exam.build_exam(seed=11, count=2)
    assert exam["plain"]
    for case, chunks in exam["plain"]:
        assert len(chunks) == row_exam.TOP_K
        tail, rest = chunks[0].text.split("\n", 1)
        assert case.previous in tail
        assert case.gold in rest.split("\n", 1)[0]


def test_the_whole_lines_arm_shows_the_asked_row_and_opens_no_chunk_mid_line() -> None:
    exam = row_exam.build_exam(seed=11, count=2)
    for case, chunks in exam["whole_lines"]:
        assert case.gold in chunks[0].text
        assert all(chunk.text.startswith(("#", "- ", "| ")) for chunk in chunks)


def test_arms_share_the_same_cases() -> None:
    exam = row_exam.build_exam(seed=11, count=2)
    ids = [[case.case_id for case, _ in exam[arm]] for arm in row_exam.ARMS]
    assert ids[0] == ids[1] == ids[2]


CASE = Case(
    case_id="registro-01.md#2",
    filename="registro-01.md",
    field="salario",
    question="¿Qué salario ofrece la oferta de Analista QA de Acme Labs?",
    gold="24.350 €",
    previous="31.000 €",
    others=["19.900 €"],
    row_start=0,
)


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("Ofrece 24.350 euros [1].", "right"),
        ("Ofrece 24350 € [1].", "right"),
        ("Ofrece 31.000 € [1].", "previous_row"),
        ("Ofrece 19.900 € [1].", "other_row"),
        ("Ofrece 24.350 € o 31.000 € [1].", "mixed"),
        ("No lo dice con claridad [1].", "wrong"),
        (None, "abstained"),
    ],
)
def test_outcome_by_exact_value(answer: str | None, expected: str) -> None:
    assert row_exam.outcome(CASE, answer) == expected


def test_a_value_with_words_needs_every_distinct_word() -> None:
    value = "prueba técnica el 4 de mayo"
    assert row_exam.mentions("Está en prueba técnica desde el 4 de mayo.", value)
    assert not row_exam.mentions("Está en prueba técnica desde el 14 de mayo.", value)


def test_words_of_the_question_do_not_count_as_another_row() -> None:
    answer = "La oferta de Administrador Linux pide 4 años de experiencia en Go [1]."
    assert row_exam.mentions(answer, "4 años de Go")
    assert not row_exam.mentions(answer, "4 años de Linux")
