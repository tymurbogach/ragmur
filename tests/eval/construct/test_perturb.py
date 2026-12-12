"""Cambios de un valor (Q01): propiedades por clase con frases inventadas."""

from __future__ import annotations

from fractions import Fraction

import pytest
from eval.construct.perturb import Change
from eval.construct.values import Slot, atoms, extract, is_absent

from eval.construct import perturb

# Cada valor de SENTENCES tiene en el párrafo otro valor con la misma unidad
# (y, en las fechas de día y mes, el mismo año) para el intercambio.
PARAGRAPH = (
    "La villa inventada de Ribanova se fundó en 1712 junto al río. "
    "En 1750 tenía 1.500 vecinos y 12 molinos de agua en la orilla. "
    "Hacia 1790 tenía 2.400 vecinos y 18 molinos. "
    "El 3 de mayo de 1801 un incendio destruyó 40 casas del barrio viejo. "
    "El 9 de junio de 1801 se levantaron 25 casas. "
    "El 20 de agosto de 1802 llegaron 300 colonos y tres familias nobles. "
    "El 14 de marzo de 1802 se fueron 120 colonos y cinco familias."
)
SENTENCES = [
    "En 1750 tenía 1.500 vecinos y 12 molinos de agua en la orilla.",
    "El 3 de mayo de 1801 un incendio destruyó 40 casas del barrio viejo.",
    "El 20 de agosto de 1802 llegaron 300 colonos y tres familias nobles.",
]
CASES = [(sentence, index) for sentence in SENTENCES for index in range(len(extract(sentence)))]


def _differences(change: Change, sentence: str) -> list[int]:
    before, after = extract(sentence), extract(change.sentence)
    assert len(before) == len(after)
    return [n for n, (a, b) in enumerate(zip(before, after, strict=True)) if a.text != b.text]


def _relative(old: Slot, new: Slot) -> Fraction:
    return abs(new.value - old.value) / old.value


@pytest.mark.parametrize(("sentence", "index"), CASES)
def test_absent_changes_one_value_by_the_minimum_and_is_absent(sentence: str, index: int) -> None:
    present = atoms(PARAGRAPH)
    change = perturb.absent(sentence, index, present, seed=f"t{index}")
    assert change is not None
    assert _differences(change, sentence) == [index]
    old, new = change.old, change.new
    assert old.key != new.key and new.eligible and new.subtype == old.subtype
    assert is_absent(new, present)
    if old.subtype == "integer":
        assert _relative(old, new) >= Fraction(1, 5)
    elif old.subtype == "year":
        assert abs(int(new.value) - int(old.value)) >= 2 and 1000 <= int(new.value) <= 2100
    else:
        assert new.month != old.month or abs(new.day - old.day) >= 3


def test_absent_avoids_values_in_every_fragment() -> None:
    sentence = SENTENCES[0]
    index = [slot.text for slot in extract(sentence)].index("12")
    first = perturb.absent(sentence, index, atoms(PARAGRAPH), seed="s")
    assert first is not None
    blocked = atoms(PARAGRAPH, f"Un relleno con {first.new.text} barcas.")
    second = perturb.absent(sentence, index, blocked, seed="s")
    assert second is not None and second.new.value != first.new.value
    assert is_absent(second.new, blocked)


@pytest.mark.parametrize(("sentence", "index"), CASES)
def test_swapped_takes_another_value_from_the_paragraph(sentence: str, index: int) -> None:
    change = perturb.swapped(sentence, index, PARAGRAPH, seed=f"t{index}")
    assert change is not None, (sentence, index)
    assert _differences(change, sentence) == [index]
    assert change.new.key != change.old.key
    assert not is_absent(change.new, atoms(PARAGRAPH))
    new_text = change.sentence[change.new.start : change.new.end]
    assert new_text in PARAGRAPH
    if change.old.kind == "quantity":
        assert perturb.unit_after(change.sentence, change.new) == perturb.unit_after(
            sentence, change.old
        )


def test_swapped_needs_the_same_unit() -> None:
    sentence = "Llegaron 300 colonos a la villa."
    other_unit = "Llegaron 300 colonos a la villa. El abad vivió 205 años en paz."
    assert all(perturb.swapped(sentence, 0, other_unit, seed) is None for seed in "abcdef")
    same_unit = f"{other_unit} Luego se fueron 120 colonos."
    change = perturb.swapped(sentence, 0, same_unit, "a")
    assert change is not None and change.new.value == 120


def test_swapped_percent_needs_a_percent() -> None:
    sentence = "Votó el 30 % del censo de la villa."
    paragraph = f"{sentence} Llegaron 120 colonos. Votó luego el 45 % de los vecinos."
    change = perturb.swapped(sentence, 0, paragraph, "a")
    assert change is not None and change.new.value == 45 and change.new.percent


def test_swapped_day_month_needs_the_full_date_in_the_paragraph() -> None:
    sentence = "El 3 de mayo de 1801 un incendio destruyó la villa."
    other_year = f"{sentence} El 9 de junio de 1850 se levantó la villa."
    assert all(perturb.swapped(sentence, 0, other_year, seed) is None for seed in "abcdef")
    no_year = f"{sentence} El 9 de junio se levantó la villa."
    assert all(perturb.swapped(sentence, 0, no_year, seed) is None for seed in "abcdef")
    same_year = f"{sentence} El 9 de junio de 1801 se levantó la villa."
    change = perturb.swapped(sentence, 0, same_year, "a")
    assert change is not None and "9 de junio de 1801" in change.sentence


def test_swapped_day_month_without_year_takes_any_day_month() -> None:
    sentence = "El 3 de mayo un incendio destruyó la villa."
    paragraph = f"{sentence} El 9 de junio de 1850 se levantó la villa."
    change = perturb.swapped(sentence, 0, paragraph, "a")
    assert change is not None and "9 de junio" in change.sentence


@pytest.mark.parametrize(
    ("sentence", "past"),
    [
        ("La villa abrió su museo en 2020 junto al río.", True),
        ("La villa abrió su museo en 2016 junto al río.", True),
        ("La villa abrirá su museo en 2030 junto al río.", False),
    ],
)
def test_absent_years_do_not_cross_the_present(sentence: str, past: bool) -> None:
    for seed in "abcdefghijklmnop":
        change = perturb.absent(sentence, 0, atoms(sentence), seed)
        assert change is not None
        year = int(change.new.value)
        assert (year <= perturb.PRESENT_YEAR) == past, (seed, year)
        assert year <= 2100


def test_swapped_exists_for_each_subtype() -> None:
    found = set()
    for sentence, index in CASES:
        change = perturb.swapped(sentence, index, PARAGRAPH, seed="x")
        if change is not None:
            found.add(change.old.subtype)
    assert found == {"year", "integer", "daymonth"}


@pytest.mark.parametrize(
    ("sentence", "surface"),
    [
        ("La villa tenía 1.500 vecinos en total.", "mil quinientos"),
        ("La villa tenía mil quinientos vecinos en total.", "1.500"),
        ("La villa tenía 15000 vecinos en total.", "15.000"),
        ("El incendio duró 40 días en la villa.", "cuarenta"),
        ("Llegaron 200 personas a la villa.", "doscientas"),
        ("Nació el 3 de mayo en la villa.", "tres de mayo"),
    ],
)
def test_hard_keeps_the_value_in_another_form(sentence: str, surface: str) -> None:
    options = {
        change.sentence
        for seed in "abcdefgh"
        if (change := perturb.hard(sentence, 0, seed)) is not None
    }
    assert any(surface in option for option in options), options
    for option in options:
        before, after = extract(sentence)[0], extract(option)[0]
        assert before.key == after.key and before.text != after.text


def test_hard_skips_unsafe_forms() -> None:
    # 21 cambia ante sustantivo («veintiún»); 1.500 → 1500 parecería un año.
    for seed in "abcdef":
        assert perturb.hard("Llegaron 21 barcos a la villa.", 0, seed) is None
        change = perturb.hard("La villa tenía 1.500 vecinos en total.", 0, seed)
        assert change is None or "1500" not in change.sentence


def test_years_have_no_hard_positive() -> None:
    assert perturb.hard("La villa se fundó en 1712 junto al río.", 0, "a") is None


def test_day_month_hard_to_slash_keeps_the_date() -> None:
    sentence = "El 3 de mayo de 1801 un incendio destruyó la villa."
    changes = [perturb.hard(sentence, 0, seed) for seed in "abcdefgh"]
    forms = {change.detail for change in changes if change is not None}
    assert forms and forms <= {"day>words", "long>slash"}


def test_positive_is_verbatim() -> None:
    change = perturb.positive(SENTENCES[0], 0)
    assert change.sentence == SENTENCES[0] and change.sentence in PARAGRAPH


def test_check_change_rejects_two_changes() -> None:
    sentence = "En 1750 tenía 1.500 vecinos."
    two = "En 1760 tenía 2.500 vecinos."
    assert perturb.check_change(sentence, two, 0, same_value=False) is None
    assert perturb.check_change(sentence, "En 1760 tenía 1.500 vecinos.", 0, same_value=False)


def test_gender_heuristic() -> None:
    assert perturb.gender("personas") == "f"
    assert perturb.gender("canciones") == "f"
    assert perturb.gender("barcos") == "m"
    assert perturb.gender("días") == "m"
    assert perturb.gender("habitantes") == "?"
