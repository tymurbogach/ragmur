"""Cambios de un solo valor en una frase (Q01). Puro: sin E/S.

Cuatro clases de caso construido:

- **positivo** (`positive`): la frase original, que está tal cual en el fragmento.
- **positivo difícil** (`hard`): el mismo valor escrito de otra forma («1.500» →
  «mil quinientos», «3 de mayo de 1990» → «3/5/1990»). La etiqueta sigue siendo
  «apoyada», pero la frase ya no es una copia literal del fragmento.
- **negativo con valor ausente** (`absent`): un valor cambiado por otro del mismo
  tipo que no aparece en ningún fragmento del caso. Cantidades: cambio de al menos
  un 20 %. Años: 2 años o más, dentro de 1000-2100, sin cruzar 2023 (el último
  año completo del volcado). Día y mes: otro mes o el día movido 3 o más,
  siempre una fecha válida.
- **negativo con valor intercambiado** (`swapped`): el valor nuevo sale de otro
  sitio del mismo párrafo (mismo subtipo, valor interpretado distinto). En
  cantidades, con la misma unidad detrás («vecinos», «km», «%»); en día y mes,
  la fecha completa resultante (con el año de la frase) está en el párrafo.

Toda frase nueva se vuelve a leer con `values.extract`: debe tener los mismos
valores en el mismo orden y solo uno distinto (o igual en valor y distinto en
forma, en los positivos difíciles). Si no, el candidato se descarta.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Final, Literal

from eval.construct.values import (
    DAYMONTH_RE,
    MONTHS,
    WORDS_LIMIT,
    YEAR_MAX,
    YEAR_MIN,
    Atoms,
    Slot,
    days_ok,
    extract,
    is_absent,
    needs_apocope,
    to_words,
)

Klass = Literal["positive", "hard", "absent", "swapped"]
CLASSES: Final[tuple[Klass, ...]] = ("positive", "hard", "absent", "swapped")
NEGATIVE_CLASSES: Final[frozenset[str]] = frozenset({"absent", "swapped"})

MIN_RELATIVE_CHANGE: Final[Fraction] = Fraction(1, 5)
MIN_YEAR_CHANGE: Final[int] = 2
MAX_YEAR_CHANGE: Final[int] = 15
MIN_DAY_CHANGE: Final[int] = 3
# Último año completo del volcado de Wikipedia (2024-04-01). Un año cambiado no
# cruza el presente: un hecho pasado no pasa al futuro ni al revés.
PRESENT_YEAR: Final[int] = 2023
FACTORS: Final[tuple[Fraction, ...]] = (
    Fraction(3, 2),
    Fraction(2),
    Fraction(1, 2),
    Fraction(13, 10),
    Fraction(7, 10),
    Fraction(3),
    Fraction(1, 3),
    Fraction(5, 4),
    Fraction(3, 4),
    Fraction(8, 5),
    Fraction(3, 5),
    Fraction(5, 2),
    Fraction(2, 5),
    Fraction(4),
)
# Motivos de exclusión que no ponen en duda el valor leído: un valor así puede
# ser la fuente de un intercambio (no se cambia, solo se copia).
RELIABLE_REASONS: Final[tuple[str, ...]] = ("marker:", "trailing:", "entre", "range", "alternative")
_MASCULINE_A: Final[frozenset[str]] = frozenset(
    {
        "día",
        "mapa",
        "problema",
        "idioma",
        "planeta",
        "sistema",
        "tema",
        "programa",
        "poema",
        "clima",
        "drama",
        "esquema",
        "cometa",
        "diploma",
        "telegrama",
        "fantasma",
        "dilema",
        "pijama",
        "teorema",
        "lema",
        "síntoma",
        "aroma",
        "dogma",
        "enigma",
        "panorama",
        "prisma",
        "radiograma",
        "atleta",
        "artista",
        "dentista",
        "guía",
        "policía",
        "papa",
    }
)
_FEMININE_ENDINGS: Final[tuple[str, ...]] = (
    "ción",
    "ciones",
    "sión",
    "siones",
    "dad",
    "dades",
    "tad",
    "tades",
    "tud",
    "tudes",
    "umbre",
    "umbres",
)
_FEMININE_WORDS: Final[frozenset[str]] = frozenset(
    {"vez", "veces", "mujer", "mujeres", "imagen", "imágenes", "flor", "flores", "ley", "leyes"}
)


def digest(text: str) -> int:
    """Número estable de un texto, para ordenar sin azar."""
    return int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:8], "big")


def by_digest[T](items: Sequence[T], seed: str, label: str = "") -> list[T]:
    """Los elementos en un orden fijo que depende de la semilla."""
    return [
        item
        for _, item in sorted(
            enumerate(items), key=lambda pair: (digest(f"{seed}|{label}|{pair[0]}"), pair[0])
        )
    ]


@dataclass(frozen=True, slots=True)
class Change:
    """Una frase construida: la frase nueva, el hueco cambiado y su valor nuevo."""

    klass: Klass
    sentence: str
    index: int
    old: Slot
    new: Slot
    detail: str


def replace_span(sentence: str, slot: Slot, surface: str) -> str:
    """La frase con la parte reescribible del hueco sustituida."""
    return sentence[: slot.start] + surface + sentence[slot.end :]


def _next_word(sentence: str, slot: Slot) -> str:
    match = re.match(r"\s+(?:de\s+)?([a-záéíóúñü]+)", sentence[slot.tail or slot.end :])
    return match.group(1) if match else ""


def gender(word: str) -> Literal["m", "f", "?"]:
    """Género probable de un sustantivo español por su terminación (heurística)."""
    if not word:
        return "?"
    singular = word[:-1] if word.endswith("s") else word
    if word in _MASCULINE_A or singular in _MASCULINE_A:
        return "m"
    if word in _FEMININE_WORDS or word.endswith(_FEMININE_ENDINGS):
        return "f"
    if word.endswith(("a", "as")):
        return "f"
    if word.endswith(("o", "os")):
        return "m"
    return "?"


def _group(n: int, sep: str) -> str:
    return f"{n:,}".replace(",", sep) if n >= 1000 else str(n)


def render_number(number: Fraction, slot: Slot, form: str, sentence: str) -> str | None:
    """El número en la forma pedida, o `None` si esa forma no vale para él."""
    if form == "decimal_comma":
        scale = 10**slot.decimals
        scaled = number * scale
        if scaled.denominator != 1 or slot.decimals == 0:
            return None
        whole, frac = divmod(int(scaled), scale)
        return (
            f"{_group(whole, slot.group_sep) if slot.group_sep else whole},{frac:0{slot.decimals}d}"
        )
    if number.denominator != 1 or number <= 0:
        return None
    n = int(number)
    if form == "digits":
        return str(n)
    if form == "grouped_dot":
        return _group(n, ".")
    if form == "grouped_space":
        return _group(n, slot.group_sep or "\u00a0")
    if form == "words":
        if n == 1 or n >= WORDS_LIMIT or needs_apocope(n):
            return None
        words = to_words(n)
        if "ientos" not in words:
            return words
        if slot.multiplier != 1:
            return words  # «doscientos millones»: «millones» es masculino.
        noun_gender = gender(_next_word(sentence, slot))
        if noun_gender == "?":
            return None
        return to_words(n, feminine=noun_gender == "f")
    return None


def render_daymonth(slot: Slot, day: int, month: int, form: str) -> str | None:
    """Día y mes nuevos con el año del hueco, en la forma pedida."""
    if not days_ok(day, month, slot.year):
        return None
    month_word = MONTHS[month - 1]
    if form == "slash":
        if slot.year is None:
            return None
        if slot.form == "slash":
            day_text, month_text, _ = slot.text.split("/")
            day_s = f"{day:0{len(day_text)}d}"
            month_s = f"{month:0{len(month_text)}d}"
        else:
            day_s, month_s = str(day), str(month)
        return f"{day_s}/{month_s}/{slot.year}"
    if form not in ("long_digits", "long_words"):
        return None
    day_s = str(day) if form == "long_digits" else ("primero" if day == 1 else to_words(day))
    if slot.form == "slash":
        return f"{day_s} de {month_word} de {slot.year}"
    match = DAYMONTH_RE.fullmatch(slot.text)
    if match is None:
        return None
    if month == slot.month:
        month_word = match.group("month")
    return f"{day_s} de {month_word}{slot.text[match.end('month') :]}"


def check_change(sentence: str, new_sentence: str, index: int, *, same_value: bool) -> Slot | None:
    """El hueco nuevo si la frase nueva cambia exactamente ese valor, o `None`.

    Con `same_value`, el valor interpretado debe ser igual y la forma distinta
    (positivo difícil); si no, el valor debe ser distinto (negativo). Los demás
    valores deben quedar iguales en forma, valor y motivo de exclusión.
    """
    before = extract(sentence)
    after = extract(new_sentence)
    if len(before) != len(after) or not 0 <= index < len(before):
        return None
    for position, (old, new) in enumerate(zip(before, after, strict=True)):
        if position != index:
            if (old.key, old.text, old.excluded) != (new.key, new.text, new.excluded):
                return None
            continue
        if new.shape != old.shape or not new.eligible:
            return None
        if same_value and (new.key != old.key or new.text == old.text):
            return None
        if not same_value and new.key == old.key:
            return None
    return after[index]


def _relative_change_ok(old: Fraction, new: Fraction) -> bool:
    return old != 0 and abs(new - old) / abs(old) >= MIN_RELATIVE_CHANGE


def _round_like(value: Fraction, slot: Slot) -> Fraction | None:
    """Redondea como el original: mismos decimales o mismos ceros finales."""
    if slot.decimals:
        scale = 10**slot.decimals
        rounded = Fraction(round(value * scale), scale)
    else:
        original = int(slot.number)
        zeros = len(str(original)) - len(str(original).rstrip("0"))
        step = 10 ** min(zeros, max(0, len(str(original)) - 1))
        rounded = Fraction(round(value / step) * step)
    return rounded if rounded > 0 else None


def _quantity_forms(slot: Slot, number: Fraction) -> list[str]:
    """Formas para escribir un número nuevo: la del original y, si no cabe, otra."""
    if slot.form == "decimal_comma":
        return ["decimal_comma"]
    if slot.form == "words":
        return ["words"]
    forms = [slot.form]
    if number.denominator == 1 and number >= 1000 and slot.form == "digits":
        forms.append("grouped_dot")
    return forms


def _try(sentence: str, slot: Slot, index: int, surface: str, *, same_value: bool) -> Slot | None:
    new_sentence = replace_span(sentence, slot, surface)
    return check_change(sentence, new_sentence, index, same_value=same_value)


def absent_candidates(sentence: str, index: int, seed: str) -> Iterator[tuple[str, Slot, str]]:
    """(frase nueva, hueco nuevo, detalle) con valores que cumplen el cambio mínimo.

    No mira la ausencia: la decide `absent` con los fragmentos del caso.
    """
    slot = extract(sentence)[index]
    if not slot.eligible:
        return
    if slot.subtype in ("integer", "decimal"):
        for factor in by_digest(FACTORS, seed, "factor"):
            number = _round_like(slot.number * factor, slot)
            if number is None or number == slot.number:
                continue
            if not _relative_change_ok(slot.number, number):
                continue
            for form in _quantity_forms(slot, number):
                surface = render_number(number, slot, form, sentence)
                if surface is None:
                    continue
                new = _try(sentence, slot, index, surface, same_value=False)
                if new is not None:
                    yield replace_span(sentence, slot, surface), new, f"factor:{factor}"
                    break
    elif slot.subtype == "year":
        year = int(slot.number)
        deltas = [
            sign * step for step in range(MIN_YEAR_CHANGE, MAX_YEAR_CHANGE + 1) for sign in (1, -1)
        ]
        for delta in by_digest(deltas, seed, "year"):
            if not YEAR_MIN <= year + delta <= YEAR_MAX:
                continue
            if (year <= PRESENT_YEAR) != (year + delta <= PRESENT_YEAR):
                continue
            surface = str(year + delta)
            new = _try(sentence, slot, index, surface, same_value=False)
            if new is not None:
                yield replace_span(sentence, slot, surface), new, f"delta:{delta}"
    else:
        options = [(slot.day, month) for month in range(1, 13) if month != slot.month]
        options += [
            (day, slot.month) for day in range(1, 32) if abs(day - slot.day) >= MIN_DAY_CHANGE
        ]
        for day, month in by_digest(options, seed, "daymonth"):
            surface = render_daymonth(slot, day, month, slot.form)
            if surface is None:
                continue
            new = _try(sentence, slot, index, surface, same_value=False)
            if new is not None:
                kind = "month" if month != slot.month else "day"
                yield replace_span(sentence, slot, surface), new, f"daymonth:{kind}"


def absent(sentence: str, index: int, present: Atoms, seed: str) -> Change | None:
    """Negativo con un valor que no está en ningún fragmento (`present`)."""
    old = extract(sentence)[index]
    if not old.eligible:
        return None
    for new_sentence, new, detail in absent_candidates(sentence, index, seed):
        if is_absent(new, present):
            return Change("absent", new_sentence, index, old, new, detail)
    return None


def _reliable_source(slot: Slot) -> bool:
    return slot.excluded is None or slot.excluded.startswith(RELIABLE_REASONS)


_NEXT_WORD: Final[re.Pattern[str]] = re.compile(r"\s*(?:(?:de|del)\s+)?([^\W\d_]+)")


def unit_after(text: str, slot: Slot) -> str:
    """La unidad o el sustantivo que sigue a una cantidad («años», «km», «%»).

    Salta un «de» o «del» («3 millones de habitantes»). Devuelve `""` si detrás
    no hay una palabra (signo de puntuación o final del texto).
    """
    if slot.percent:
        return "%"
    match = _NEXT_WORD.match(text, slot.tail or slot.end)
    return match.group(1).lower() if match else ""


def swapped(sentence: str, index: int, paragraph: str, seed: str) -> Change | None:
    """Negativo con el valor de otro hueco del mismo subtipo del párrafo."""
    old = extract(sentence)[index]
    if not old.eligible:
        return None
    sources = [
        slot
        for slot in extract(paragraph)
        if slot.shape == old.shape
        and _reliable_source(slot)
        and (
            (slot.day, slot.month) != (old.day, old.month)
            if old.subtype == "daymonth"
            else slot.value != old.value
        )
    ]
    unit = unit_after(sentence, old) if old.kind == "quantity" else ""
    for source in by_digest(sources, seed, "swap"):
        if old.kind == "quantity" and unit_after(paragraph, source) != unit:
            continue
        if old.subtype == "daymonth" and old.year is not None and source.year != old.year:
            # La fecha completa de la frase nueva (día, mes y año) debe estar
            # escrita en el párrafo; si no, el intercambio da una pista falsa.
            continue
        if old.subtype == "daymonth":
            surface = render_daymonth(old, source.day, source.month, old.form)
        else:
            surface = source.text
        if surface is None:
            continue
        new = _try(sentence, old, index, surface, same_value=False)
        if new is None:
            continue
        same = (
            (new.day, new.month) == (source.day, source.month)
            if old.subtype == "daymonth"
            else new.value == source.value
        )
        if same:
            return Change(
                "swapped", replace_span(sentence, old, surface), index, old, new, "paragraph"
            )
    return None


def hard(sentence: str, index: int, seed: str) -> Change | None:
    """Positivo difícil: el mismo valor escrito de otra forma."""
    old = extract(sentence)[index]
    if not old.eligible:
        return None
    options: list[tuple[str, str]] = []
    if old.subtype == "integer" and old.number.denominator == 1:
        if old.form == "words":
            if old.number >= 1000:
                options.append(("grouped_dot", "words>grouped"))
            else:
                options.append(("digits", "words>digits"))
        else:
            options.append(("words", "digits>words"))
            if old.form == "digits":
                options.append(("grouped_dot", "digits>grouped"))
            else:
                options.append(("digits", "grouped>digits"))
        for form, detail in by_digest(options, seed, "hard"):
            surface = render_number(old.number, old, form, sentence)
            if surface is None:
                continue
            new = _try(sentence, old, index, surface, same_value=True)
            if new is not None:
                return Change("hard", replace_span(sentence, old, surface), index, old, new, detail)
    elif old.subtype == "daymonth":
        if old.form == "long_digits":
            options = [("long_words", "day>words"), ("slash", "long>slash")]
        elif old.form == "long_words":
            options = [("long_digits", "day>digits"), ("slash", "long>slash")]
        else:
            options = [("long_digits", "slash>long")]
        for form, detail in by_digest(options, seed, "hard"):
            surface = render_daymonth(old, old.day, old.month, form)
            if surface is None:
                continue
            new = _try(sentence, old, index, surface, same_value=True)
            if new is not None:
                return Change("hard", replace_span(sentence, old, surface), index, old, new, detail)
    return None


def positive(sentence: str, index: int) -> Change:
    """Positivo: la frase original, sin cambios."""
    slot = extract(sentence)[index]
    return Change("positive", sentence, index, slot, slot, "verbatim")
