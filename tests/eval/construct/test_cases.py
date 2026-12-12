"""Elección de casos (Q01) con artículos y respuestas inventadas."""

from __future__ import annotations

from collections import Counter

from eval.construct.cases import Need
from eval.construct.perturb import CLASSES
from eval.construct.values import atoms, extract, is_absent
from tests.eval.construct.fixtures import paragraph

from eval.construct import cases, perturb

NEEDS: dict[Need, int] = {(kind, klass): 5 for kind in ("quantity", "date") for klass in CLASSES}


def test_strip_invisible_removes_zero_width_characters() -> None:
    assert cases.strip_invisible("a\u200bb\u200cc\u200dd\ufeffe\u2060f\u00ad") == "abcdef"


def test_sentence_filter() -> None:
    assert cases.sentence_ok("La villa se fundó en 1712 junto al río Claro.")
    assert not cases.sentence_ok("La villa se fundó en 1712.")  # muy corta
    assert not cases.sentence_ok("Fue fundada en la villa hacia el año 500 a.")  # abreviatura
    assert not cases.sentence_ok("La villa | tabla se fundó en 1712 junto al río.")


def test_choose_is_deterministic_and_follows_open_needs() -> None:
    paragraphs = [paragraph(3)]
    first = cases.choose("g1", paragraphs, NEEDS, NEEDS, Counter())
    second = cases.choose("g1", paragraphs, NEEDS, NEEDS, Counter())
    assert first is not None and first == second
    only = {need: (5 if need == ("date", "swapped") else 0) for need in NEEDS}
    chosen = cases.choose("g1", paragraphs, only, NEEDS, Counter())
    assert chosen is not None and (chosen.kind, chosen.klass) == ("date", "swapped")
    assert chosen.label == "unsupported"
    nothing = dict.fromkeys(NEEDS, 0)
    assert cases.choose("g1", paragraphs, nothing, NEEDS, Counter()) is None


def test_choose_prefers_the_need_with_most_left() -> None:
    remaining = dict.fromkeys(NEEDS, 1)
    remaining[("quantity", "hard")] = 5
    chosen = cases.choose("g2", [paragraph(4)], remaining, NEEDS, Counter())
    assert chosen is not None and (chosen.kind, chosen.klass) == ("quantity", "hard")
    assert chosen.label == "supported"


def test_exclusions_are_counted() -> None:
    exclusions: Counter[str] = Counter()
    text = "Hacia 1990 la villa tenía más de 300 vecinos y unos 20 molinos de agua."
    cases.eligible_slots([" ".join([text] * 4)], {"quantity", "date"}, exclusions)
    assert exclusions["marker:hacia"] and exclusions["marker:más de"] and exclusions["marker:unos"]


def test_ragquas_units_deduplicate_and_strip() -> None:
    rows: list[dict[str, object]] = [
        {
            "answer": "La villa\u200b tiene 300 vecinos.",
            "context_1": "Ctx\u200b uno",
            "context_2": "",
        },
        {"answer": "La villa tiene  300 vecinos.", "context_1": "Ctx uno", "context_2": None},
        {"answer": "Otra respuesta.", "context_1": "A", "context_2": "B"},
    ]
    units, counts = cases.ragquas_units(rows)
    assert counts == {"rows": 3, "unique_answers": 2, "answers_with_differing_contexts": 0}
    assert units[0].answer == "La villa tiene 300 vecinos." and units[0].rows == 2
    assert units[0].contexts == ("Ctx uno",)


def test_ragquas_cases_only_change_values_seen_in_contexts() -> None:
    contexts = (
        "En 1801 la villa tenía 300 vecinos y 12 molinos de agua según el censo municipal.",
        "Un texto de relleno sobre otra villa con 45 barcas en su puerto pesquero.",
    )
    answer = (
        "Según el censo, la villa tenía 300 vecinos en total. "
        "La villa tenía también 77 caballos en sus establos."
    )
    found = cases.ragquas_cases("u1", answer, contexts, Counter())
    assert found and {selected.klass for selected in found} <= {"absent", "swapped"}
    present = atoms(*contexts)
    for selected in found:
        assert selected.label == "unsupported"
        assert not is_absent(selected.change.old, present)  # el original está en los contextos
        if selected.klass == "absent":
            assert is_absent(selected.change.new, present)
        else:
            assert not is_absent(selected.change.new, atoms(contexts[0]))
        assert "77" not in {slot.text for slot in extract(selected.change.sentence)}


def test_no_case_when_every_value_is_excluded() -> None:
    text = (
        "Hacia 1990 la villa inventada tenía más de 300 vecinos y unos 20 molinos de agua. "
        "Entre 1801 y 1805 llegaron por lo menos 40 colonos a la villa inventada. "
        "Un ejército de 1500 soldados acampó junto al río de la villa inventada."
    )
    assert cases.eligible_slots([text], {"quantity", "date"}, Counter()) == []
    assert cases.choose("g3", [text], NEEDS, NEEDS, Counter()) is None


def test_perturbations_refuse_excluded_slots() -> None:
    sentence = "Un ejército de 1500 soldados acampó junto al río."
    assert extract(sentence)[0].excluded == "year_like"
    assert perturb.absent(sentence, 0, atoms(sentence), "s") is None
    assert perturb.swapped(sentence, 0, f"{sentence} Llegaron 300 soldados.", "s") is None
    assert perturb.hard(sentence, 0, "s") is None
