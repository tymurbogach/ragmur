"""Construcción de casos con conflicto y su detección, sin modelo."""

import random

import pytest

from eval.phase1 import conflict


@pytest.mark.parametrize(
    ("gold", "expected"),
    [
        ("en 1987", "1987"),
        ("48 horas.", "48"),
        ("de 1987 a 1990", None),
        ("tres", None),
        ("3,75", None),
        ("12.500", None),
    ],
)
def test_number_of(gold: str, expected: str | None) -> None:
    assert conflict.number_of(gold) == expected


def test_with_conflict_replaces_another_fragment_and_keeps_the_good_one() -> None:
    texts = ["Abrió en 1987.", "Otra cosa.", "Y otra."]
    out = conflict.with_conflict(texts, 0, "1987", random.Random(1))
    assert out is not None
    assert out[0] == "Abrió en 1987."
    assert out.count("Abrió en 1994.") == 1


def test_with_conflict_refuses_when_the_other_year_is_already_there() -> None:
    assert conflict.with_conflict(["en 1987", "en 1994"], 0, "1987", random.Random(1)) is None


def test_declares_needs_both_numbers() -> None:
    assert conflict.declares("Uno dice 1987 [1] y otro 1994 [3].", "1987")
    assert not conflict.declares("Abrió en 1987 [1].", "1987")
    assert not conflict.declares(None, "1987")
