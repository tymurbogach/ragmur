"""Detector de idioma y regla de enrutado hacia el verificador en inglés."""

import pytest

from ragmur.api.routes.verify import english_route
from ragmur.verification.language import _ENGLISH, _SPANISH, detect_language


def test_word_lists_do_not_overlap() -> None:
    assert not (_ENGLISH & _SPANISH)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Paris is the capital of France.", "en"),
        ("The company was founded in 1998 by two engineers.", "en"),
        ("La capital de Francia es París.", "es"),
        ("El plazo de solicitud es de diez días hábiles.", "es"),
        ("Madrid.", "other"),
        ("1998 2004 3,5 %", "other"),
        ("", "other"),
    ],
)
def test_detect_language(text: str, expected: str) -> None:
    assert detect_language(text) == expected


def test_mixed_text_is_other() -> None:
    assert detect_language("the date of de la entrega") == "other"


def test_english_route_needs_english_premises_and_a_non_spanish_claim() -> None:
    english = ["The delivery deadline is 48 hours for all the orders."]
    spanish = ["El plazo de entrega es de 48 horas para todos los pedidos."]
    assert english_route("The deadline is 48 hours.", english)
    assert not english_route("El plazo es de 48 horas.", english)
    assert not english_route("The deadline is 48 hours.", spanish)
    assert not english_route("The deadline is 48 hours.", english + spanish)
    assert english_route("48 hours.", english)  # afirmación dudosa: manda el fragmento
    assert not english_route("48 hours.", ["1998 2004"])  # sin evidencia de inglés
