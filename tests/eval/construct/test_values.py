"""Lectura de valores (Q01) con frases inventadas."""

from __future__ import annotations

from fractions import Fraction

import pytest
from eval.construct.values import (
    MARKERS,
    atoms,
    extract,
    is_absent,
    looks_like_year,
    needs_apocope,
    parse_words,
    to_words,
)
from hypothesis import given, settings
from hypothesis import strategies as st


def _one(text: str) -> tuple[str, str, Fraction, str | None]:
    slots = extract(text)
    assert len(slots) == 1, slots
    slot = slots[0]
    return slot.kind, slot.subtype, slot.value, slot.excluded


@given(st.integers(min_value=1, max_value=999_999), st.booleans())
@settings(max_examples=1000, derandomize=True)
def test_words_round_trip(number: int, feminine: bool) -> None:
    assert parse_words(to_words(number, feminine=feminine)) == number


@pytest.mark.parametrize(
    ("number", "words"),
    [
        (16, "dieciséis"),
        (21, "veintiuno"),
        (100, "cien"),
        (101, "ciento uno"),
        (1500, "mil quinientos"),
        (21_000, "veintiuno mil"),
        (100_000, "cien mil"),
        (999_999, "novecientos noventa y nueve mil novecientos noventa y nueve"),
    ],
)
def test_to_words_known_values(number: int, words: str) -> None:
    assert to_words(number) == words


def test_feminine_hundreds_and_apocope_flag() -> None:
    assert to_words(200, feminine=True) == "doscientas"
    assert needs_apocope(21) and needs_apocope(31_000) and needs_apocope(101)
    assert not needs_apocope(11) and not needs_apocope(1000) and not needs_apocope(1500)


def test_parse_words_rejects_lists() -> None:
    assert parse_words("dos y tres") is None
    assert parse_words("mil y una") is None
    assert parse_words("cien dos") is None


@pytest.mark.parametrize(
    "text",
    [
        "La villa tenía 1500 vecinos.",  # año dudoso sin pista
        "La villa tenía 1.500 vecinos.",
        "La villa tenía mil quinientos vecinos.",
        "La villa tenía 1\u00a0500 vecinos.",
    ],
)
def test_same_value_in_different_forms(text: str) -> None:
    slot = extract(text)[0]
    assert slot.value == 1500
    if "1500" in text:
        assert slot.excluded == "year_like"
    else:
        assert slot.kind == "quantity" and slot.excluded is None


def test_decimal_multiplier_and_percent() -> None:
    assert _one("Llegaron 3,5 millones de turistas.") == (
        "quantity",
        "decimal",
        Fraction(3_500_000),
        None,
    )
    slot = extract("Votó el 30 % del censo.")[0]
    assert slot.percent and slot.value == 30


def test_years_need_a_cue() -> None:
    assert _one("Se fundó en 1990 la villa.")[:2] == ("date", "year")
    assert _one("Un ejército de 1500 soldados.")[3] == "year_like"
    assert _one("Se fundó (1990) la villa.")[:2] == ("date", "year")


def test_day_month_forms() -> None:
    long_slot = extract("Nació el 3 de mayo de 1950 en la villa.")[0]
    assert (long_slot.subtype, long_slot.day, long_slot.month, long_slot.year) == (
        "daymonth",
        3,
        5,
        1950,
    )
    words_slot = extract("Nació el tres de mayo en la villa.")[0]
    assert (words_slot.day, words_slot.month, words_slot.year) == (3, 5, None)
    slash = extract("Nació el 3/5/1950 en la villa.")[0]
    assert slash.key == long_slot.key
    assert extract("Fue el 31 de febrero.")[0].excluded == "invalid_date"


# Lista de marcadores del plan (TASKS.md, Q01), copiada a mano: el test no
# depende de la lista del código.
PLAN_MARKERS = [
    "más de",
    "más del",
    "menos de",
    "menos del",
    "al menos",
    "como mínimo",
    "como máximo",
    "hasta",
    "unos",
    "cerca de",
    "alrededor de",
    "en torno a",
    "por encima de",
    "por debajo de",
    "superior a",
    "inferior a",
    "casi",
    "aproximadamente",
    "hacia",
    "antes de",
    "después de",
    "desde",
    "a partir de",
    "a finales de",
    "a principios de",
    "a mediados de",
    "década",
    "siglo",
]


@pytest.mark.parametrize("marker", PLAN_MARKERS)
def test_every_plan_marker_excludes_the_value(marker: str) -> None:
    text = f"La villa tuvo {marker} 300 vecinos en total."
    reasons = {slot.excluded for slot in extract(text) if slot.text == "300"}
    assert reasons and all(reason is not None for reason in reasons), (marker, reasons)


def test_plan_entre_excludes_both_endpoints_of_quantities() -> None:
    slots = extract("La villa tuvo entre 300 y 400 vecinos en total.")
    assert [slot.excluded for slot in slots] == ["entre", "entre"]


@pytest.mark.parametrize("marker", MARKERS)
def test_every_code_marker_excludes_the_value(marker: str) -> None:
    text = f"La villa tuvo {marker} 300 vecinos en total."
    reasons = {slot.excluded for slot in extract(text) if slot.text == "300"}
    assert reasons and all(reason is not None for reason in reasons), (marker, reasons)


@pytest.mark.parametrize(
    ("text", "number"),
    [
        ("En el año 70 se fundó la villa.", "70"),
        ("Tras el año 495 la villa creció.", "495"),
        ("Fueron los años 70 de la villa.", "70"),
        ("Recibió la denominación como 752 en el calendario.", "752"),
        ('Su denominación como "394" es moderna.', "394"),
        ('La denominación "76" se usó después.', "76"),
        ("Su denominación como «394» es moderna.", "394"),
        ("La villa cayó en 495 a. C. tras el asedio.", "495"),
        ("La villa cayó en 495 d. C. tras el asedio.", "495"),
        ("La villa cayó en 495 a.C. tras el asedio.", "495"),
        ("La villa cayó en 495 d.C. tras el asedio.", "495"),
        ("Se fundó el 752 Ab urbe condita junto al río.", "752"),
        ("Se fundó el 752 «Ab urbe condita» junto al río.", "752"),
    ],
)
def test_year_cues_make_short_numbers_years(text: str, number: str) -> None:
    slots = [slot for slot in extract(text) if slot.text == number]
    assert slots, text
    for slot in slots:
        assert slot.kind == "date" or slot.excluded is not None, (text, slot)
        assert looks_like_year(text, slot), text


def test_year_cue_turns_a_four_digit_number_into_a_year() -> None:
    assert _one("La villa cayó en 1200 a. C. tras el asedio.")[:2] == ("date", "year")


def test_short_numbers_without_a_year_cue_stay_quantities() -> None:
    assert _one("La villa resistió 70 días de asedio.")[3] is None
    assert not looks_like_year(
        "La villa resistió 70 días de asedio.", extract("La villa resistió 70 días de asedio.")[0]
    )


@pytest.mark.parametrize(
    "text",
    [
        "La villa tuvo (más de 300 vecinos) en total.",
        "¡Más de 300 vecinos llegaron a la villa!",
        "¿Más de 300 vecinos llegaron a la villa?",
    ],
)
def test_markers_after_brackets_and_opening_signs(text: str) -> None:
    assert [slot.excluded for slot in extract(text)] == ["marker:más de"]


@pytest.mark.parametrize(
    "text",
    [
        "La villa tuvo (entre 300 y 400 vecinos) en total.",
        "¿Entre 300 y 400 vecinos llegaron a la villa?",
        "¡Entre 300 y 400 vecinos llegaron a la villa!",
        "La villa tuvo entre 300 a 400 vecinos en total.",
        "Votó entre un 55% y un 78% del censo de la villa.",
    ],
)
def test_entre_ranges_in_every_written_form(text: str) -> None:
    excluded = [slot.excluded for slot in extract(text)]
    assert excluded == ["entre", "entre"], (text, excluded)


def test_alternatives_with_a_preposition() -> None:
    slots = extract("La villa se pintó en dos o en tres capas de cal.")
    assert [slot.excluded for slot in slots] == ["alternative", "alternative"]
    slots = extract("La villa compró dos o por lo menos tres barcas.")
    assert slots[0].excluded == "alternative"


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("Vivió allí entre 1990 y 1995 con su familia.", "entre"),
        ("Había de 200 a 300 personas en la plaza.", "range"),
        ("Fueron dos o tres veces a la plaza.", "alternative"),
        ("Tenía 300 o más vecinos en la villa.", "trailing:o más"),
        ("Llegaron ~300 vecinos a la plaza.", "approx_symbol"),
        ("El modelo A4 llegó tarde.", "attached"),
        ("Llegó el 1.º de mayo a la villa.", "ordinal"),
        ("Vino a las 10:30 a la villa.", "attached"),
        ("Hubo 1990-1995 sequías en la villa.", "attached"),
        ("Lo dice el Juzgado n.º 8 de la villa.", "identifier"),
        ("Lo instaló con Windows 7 en la villa.", "name_number"),
        ("Pesa 1,500 kilos la campana.", "ambiguous_comma"),
        ("Mide 3.5 metros la torre.", "decimal_point"),
        ("Hacia 1990 llegó a la villa.", "marker:hacia"),
        ("Llegó a finales de 1990 a la villa.", "marker:a finales de"),
        ("Llegó en la década de 1980 a la villa.", "marker:década"),
        ("Llegó desde el 3 de mayo a la villa.", "marker:desde"),
    ],
)
def test_exclusion_patterns(text: str, reason: str) -> None:
    excluded = [slot.excluded for slot in extract(text) if slot.excluded is not None]
    assert reason in excluded, (text, excluded)


def test_entre_chains_over_another_marker() -> None:
    slots = extract("Había entre unos 300 y 500 vecinos en la villa.")
    assert [slot.excluded for slot in slots] == ["marker:unos", "entre"]


def test_entre_excludes_both_endpoints() -> None:
    slots = extract("Vivió allí entre 1990 y 1995 con su familia.")
    assert [slot.excluded for slot in slots] == ["entre", "entre"]


def test_articles_are_not_quantities() -> None:
    assert extract("Una villa con un río y una plaza.") == []


def test_atoms_include_every_reading() -> None:
    present = atoms("Pesa 1,500 kilos y nació el 3 de mayo de 1990 con dos hermanos.")
    for number in (Fraction(3, 2), Fraction(1500), Fraction(3), Fraction(1990), Fraction(2)):
        assert number in present.numbers
    assert (3, 5) in present.daymonths


def test_is_absent_compares_parsed_values() -> None:
    present = atoms("La villa tenía 1.500 vecinos.")
    words = extract("La villa tenía mil quinientos vecinos.")[0]
    assert not is_absent(words, present)
    other = extract("La villa tenía 2.250 vecinos.")[0]
    assert is_absent(other, present)


@pytest.mark.parametrize(
    "text",
    [
        "En el 751, su hijo heredó la villa.",
        "La villa cayó en el 774, tras una guerra.",
        "La villa surgió en el 484 mediante un pacto.",
    ],
)
def test_en_el_number_reads_as_a_year(text: str) -> None:
    slot = extract(text)[0]
    assert slot.excluded == "year_like_short"
    assert looks_like_year(text, slot)


@pytest.mark.parametrize("text", ["Es el 213.er día del año.", "Quedó el 35.° de la provincia."])
def test_ordinals_with_a_dot(text: str) -> None:
    assert [slot.excluded for slot in extract(text)] == ["ordinal"]


@pytest.mark.parametrize(
    "text",
    [
        "Tenía el 40 por ciento de las tierras.",
        "Suponen el diez por ciento del total.",
        "Tenía 3 mil vecinos en la villa.",
    ],
)
def test_percent_and_multiplier_words_are_not_another_number(text: str) -> None:
    assert len(extract(text)) == 1


def test_one_or_another_is_an_alternative() -> None:
    assert [slot.excluded for slot in extract("Se juega una o dos rondas.")] == ["alternative"]
    assert [slot.excluded for slot in extract("Tiene uno o 2 hijos.")] == ["alternative"]
    assert extract("Tiene una casa y dos hijos.")[0].excluded is None


@pytest.mark.parametrize(
    "text",
    [
        "Fue donada en el novecientos cuarenta y seis por el conde.",
        "Ocurrió en el setecientos once, según la crónica.",
        "Es una iglesia del mil doscientos.",
    ],
)
def test_years_in_words_after_en_el(text: str) -> None:
    slot = extract(text)[0]
    assert slot.excluded == "year_like_short"
    assert looks_like_year(text, slot)


def test_words_after_en_el_with_a_plural_stay_quantities() -> None:
    text = "Quedó en el tercer puesto con el doscientos treinta votos."
    assert extract(text)[0].excluded is None


@pytest.mark.parametrize(
    "text",
    [
        'Se lee dos mil siete "anno Domini" en la lápida.',
        "Firmado el seis de Noviembre de mil ochocientos diez en la villa.",
        "Firmado el seis de Noviembre de mil ochocientos diez años en la villa.",
        "Se fundó el año setenta junto al río.",
    ],
)
def test_more_years_in_words(text: str) -> None:
    words = [slot for slot in extract(text) if slot.form == "words"]
    assert words and all(slot.excluded in ("year_like_short", "date_like") for slot in words)
    assert all(looks_like_year(text, slot) for slot in words if slot.excluded != "date_like")


def test_day_before_a_capitalised_month_is_not_a_quantity() -> None:
    slots = extract("Firmado el 6 de Noviembre en la villa.")
    assert [slot.excluded for slot in slots] == ["date_like"]
