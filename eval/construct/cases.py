"""Elección del caso construido de un artículo o de una respuesta (Q01). Puro: sin E/S.

Un **caso construido** es una frase de un texto real con, como mucho, un valor
cambiado a propósito, junto con el texto de donde sale (el fragmento). La
etiqueta no la pone nadie a mano: sale de la construcción. Si la frase es la
original o el mismo valor escrito de otra forma, está apoyada; si el valor
cambió, no lo está.

Cada artículo de Wikipedia da como mucho un caso. Qué tipo (cantidad o fecha) y
qué clase toca lo decide la cuota que más falta por llenar, y el hueco concreto
un orden fijo por hash: dos ejecuciones dan los mismos casos.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from eval.construct.perturb import (
    NEGATIVE_CLASSES,
    Change,
    Klass,
    absent,
    by_digest,
    digest,
    hard,
    positive,
    swapped,
)
from eval.construct.values import Kind, atoms, extract, is_absent
from ragmur.verification.splitter import _split_sentences

MIN_PARAGRAPH_WORDS: Final[int] = 30
MAX_PARAGRAPH_WORDS: Final[int] = 300
MAX_PARAGRAPHS: Final[int] = 40
MIN_SENTENCE_WORDS: Final[int] = 8
MAX_SENTENCE_WORDS: Final[int] = 60
MAX_TRIES: Final[int] = 40
_BAD_CHARS: Final[re.Pattern[str]] = re.compile(r"[|{}=<>\[\]]|https?:|www\.")
_ABBREVIATION_END: Final[re.Pattern[str]] = re.compile(r"(?:^|[\s(])\w{1,3}\.$")

Need = tuple[Kind, Klass]
KINDS: Final[tuple[Kind, ...]] = ("quantity", "date")
RAGQUAS_CLASSES: Final[tuple[Klass, ...]] = ("absent", "swapped")


@dataclass(frozen=True, slots=True)
class Selected:
    """El caso elegido para un artículo (o una unidad de RAGQuAS)."""

    unit_id: str
    kind: Kind
    klass: Klass
    paragraph_index: int
    paragraph: str
    sentence: str
    change: Change
    seed: str

    @property
    def label(self) -> str:
        """`unsupported` en negativos, `supported` en positivos."""
        return "unsupported" if self.klass in NEGATIVE_CLASSES else "supported"


def strip_invisible(text: str) -> str:
    """Quita caracteres invisibles (categoría Unicode `Cf`: anchura cero, BOM, marcas)."""
    return "".join(ch for ch in text if unicodedata.category(ch) != "Cf")


def paragraph_ok(paragraph: str) -> bool:
    """Un párrafo de tamaño razonable para ser fragmento."""
    words = len(paragraph.split())
    return MIN_PARAGRAPH_WORDS <= words <= MAX_PARAGRAPH_WORDS


def sentence_ok(sentence: str, *, min_words: int = MIN_SENTENCE_WORDS) -> bool:
    """Una frase completa, sin restos de marcado, de longitud razonable."""
    words = len(sentence.split())
    if not min_words <= words <= MAX_SENTENCE_WORDS:
        return False
    if not sentence.endswith(".") or _BAD_CHARS.search(sentence):
        return False
    if _ABBREVIATION_END.search(sentence):
        return False  # El divisor cortó en una abreviatura («a. C.», «pl.»).
    return sentence[0].isupper() or sentence[0] in '«"“¿¡('


def sentences(paragraph: str, *, min_words: int = MIN_SENTENCE_WORDS) -> list[tuple[int, str]]:
    """(posición, frase) de las frases válidas, que están tal cual en el párrafo."""
    found: list[tuple[int, str]] = []
    for number, raw in enumerate(_split_sentences(paragraph)):
        sentence = raw.strip()
        if sentence and sentence_ok(sentence, min_words=min_words) and sentence in paragraph:
            found.append((number, sentence))
    return found


@dataclass(frozen=True, slots=True)
class Slot3:
    """Un hueco elegible: párrafo, frase y posición del valor en la frase."""

    paragraph_index: int
    sentence_index: int
    slot_index: int
    kind: Kind


_ERA_SENTENCE: Final[re.Pattern[str]] = re.compile(
    r"urbe\s+condita|anno\s+domini|\ba\.\s?C\.|\bd\.\s?C\.|\bdenominación\b", re.IGNORECASE
)
"""Una frase que habla de eras o de la «denominación» de un año no da cantidades: sus
números suelen ser años (plantillas de años romanos)."""


def eligible_slots(
    paragraphs: Sequence[str], kinds: Iterable[Kind], exclusions: Counter[str]
) -> list[tuple[Slot3, str]]:
    """Huecos que se pueden cambiar, con su frase; cuenta los motivos de exclusión."""
    wanted = set(kinds)
    found: list[tuple[Slot3, str]] = []
    for p_index, paragraph in enumerate(paragraphs[:MAX_PARAGRAPHS]):
        if not paragraph_ok(paragraph):
            continue
        for s_index, sentence in sentences(paragraph):
            for i, slot in enumerate(extract(sentence)):
                if slot.excluded is not None:
                    exclusions[slot.excluded] += 1
                    continue
                if slot.kind == "quantity" and _ERA_SENTENCE.search(sentence):
                    exclusions["era_sentence"] += 1
                    continue
                exclusions["eligible"] += 1
                if slot.kind in wanted:
                    found.append((Slot3(p_index, s_index, i, slot.kind), sentence))
    return found


def try_class(klass: Klass, sentence: str, index: int, paragraph: str, seed: str) -> Change | None:
    """El cambio de esa clase para ese hueco, o `None` si no se puede."""
    if klass == "positive":
        return positive(sentence, index)
    if klass == "hard":
        return hard(sentence, index, seed)
    if klass == "absent":
        return absent(sentence, index, atoms(paragraph), seed)
    return swapped(sentence, index, paragraph, seed)


def preference(
    unit_id: str, remaining: Mapping[Need, int], totals: Mapping[Need, int]
) -> list[Need]:
    """Necesidades abiertas, de la que más falta (en proporción) a la que menos."""
    open_needs = [need for need, left in remaining.items() if left > 0]
    return sorted(
        open_needs,
        key=lambda need: (
            -remaining[need] / totals[need],
            digest(f"{unit_id}|{need[0]}|{need[1]}"),
        ),
    )


def choose(
    unit_id: str,
    paragraphs: Sequence[str],
    remaining: Mapping[Need, int],
    totals: Mapping[Need, int],
    exclusions: Counter[str],
) -> Selected | None:
    """Un caso para el artículo según las cuotas abiertas, o `None`."""
    needs = preference(unit_id, remaining, totals)
    if not needs:
        return None
    slots = eligible_slots(paragraphs, {kind for kind, _ in needs}, exclusions)
    for kind, klass in needs:
        options = [(slot, sentence) for slot, sentence in slots if slot.kind == kind]
        ordered = by_digest(options, unit_id, klass)[:MAX_TRIES]
        for slot, sentence in ordered:
            paragraph = paragraphs[slot.paragraph_index]
            seed = f"{unit_id}|{slot.paragraph_index}|{slot.sentence_index}|{slot.slot_index}"
            change = try_class(klass, sentence, slot.slot_index, paragraph, seed)
            if change is not None:
                return Selected(
                    unit_id=unit_id,
                    kind=kind,
                    klass=klass,
                    paragraph_index=slot.paragraph_index,
                    paragraph=paragraph,
                    sentence=sentence,
                    change=change,
                    seed=seed,
                )
    return None


def recheck_absent(selected: Selected, fragments: Sequence[str]) -> Change | None:
    """Repite el negativo ausente contra todos los fragmentos del caso (con rellenos)."""
    present = atoms(*fragments)
    if is_absent(selected.change.new, present):
        return selected.change
    return absent(selected.sentence, selected.change.index, present, selected.seed)


def ragquas_cases(
    unit_id: str, answer: str, contexts: Sequence[str], exclusions: Counter[str]
) -> list[Selected]:
    """Negativos de una respuesta de RAGQuAS: uno por tipo y clase, si se puede.

    Solo se cambian valores de la respuesta que también están en sus contextos.
    El valor ausente no está en ningún contexto; el intercambiado sale del mismo
    contexto que contiene el valor original.
    """
    present = atoms(*contexts)
    options: list[tuple[Slot3, str]] = []
    for s_index, sentence in sentences(answer, min_words=5):
        for i, slot in enumerate(extract(sentence)):
            if slot.excluded is not None:
                exclusions[slot.excluded] += 1
                continue
            if is_absent(slot, present):
                exclusions["not_in_contexts"] += 1
                continue
            exclusions["eligible"] += 1
            options.append((Slot3(0, s_index, i, slot.kind), sentence))
    found: list[Selected] = []
    for kind in KINDS:
        for klass in RAGQUAS_CLASSES:
            ordered = by_digest([o for o in options if o[0].kind == kind], unit_id, klass)
            for place, sentence in ordered:
                seed = f"{unit_id}|{place.sentence_index}|{place.slot_index}"
                change = _ragquas_change(klass, sentence, place.slot_index, contexts, seed)
                if change is not None:
                    found.append(Selected(unit_id, kind, klass, 0, "", sentence, change, seed))
                    break
    return found


def _ragquas_change(
    klass: Klass, sentence: str, index: int, contexts: Sequence[str], seed: str
) -> Change | None:
    if klass == "absent":
        return absent(sentence, index, atoms(*contexts), seed)
    slot = extract(sentence)[index]
    for number, context in enumerate(contexts):
        if not is_absent(slot, atoms(context)):
            change = swapped(sentence, index, context, f"{seed}|{number}")
            if change is not None:
                return change
    return None


@dataclass(frozen=True, slots=True)
class RagquasUnit:
    """Una respuesta única de RAGQuAS con sus contextos (los fragmentos del caso)."""

    unit_id: str
    answer: str
    contexts: tuple[str, ...]
    rows: int


CONTEXT_COLUMNS: Final[tuple[str, ...]] = tuple(f"context_{n}" for n in range(1, 6))


def ragquas_units(rows: Sequence[Mapping[str, object]]) -> tuple[list[RagquasUnit], dict[str, int]]:
    """Respuestas únicas (sin invisibles, espacios colapsados), en orden del fichero.

    Varias filas comparten respuesta (variantes de la pregunta). Regla: la unidad
    toma los contextos de su primera fila; se cuenta cuántas respuestas tienen
    filas con contextos distintos.
    """
    units: dict[str, list[tuple[str, tuple[str, ...]]]] = {}
    for row in rows:
        answer = " ".join(strip_invisible(str(row.get("answer") or "")).split())
        if not answer:
            continue
        contexts = tuple(
            text
            for text in (
                strip_invisible(str(row.get(column) or "")).strip() for column in CONTEXT_COLUMNS
            )
            if text
        )
        units.setdefault(answer, []).append((answer, contexts))
    result = [
        RagquasUnit(
            unit_id=f"ragquas-{digest(answer):016x}",
            answer=answer,
            contexts=members[0][1],
            rows=len(members),
        )
        for answer, members in units.items()
    ]
    counts = {
        "rows": len(rows),
        "unique_answers": len(result),
        "answers_with_differing_contexts": sum(
            1 for members in units.values() if len({contexts for _, contexts in members}) > 1
        ),
    }
    return result, counts
