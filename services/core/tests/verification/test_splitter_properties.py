"""Propiedades del divisor de frases (Hypothesis, R01).

Mismo método que `test_chunker_properties.py`: 1000 ejemplos por propiedad con
semilla fija. Contrato que se comprueba (ver `splitter.py`):
- `split_claims` devuelve frases no vacías, sin espacios de más.
- Unir las frases con un espacio reproduce el texto de entrada normalizado
  (todo hueco entre frases es espacio en blanco).
- Las frases salen en orden, sin solaparse, y entre frase y frase solo hay
  huecos en blanco: con esos huecos se reconstruye el texto exacto.
"""

import re
from itertools import pairwise
from typing import Any

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from ragmur.verification.splitter import _split_sentences, split_claims

CASES = settings(max_examples=1000, derandomize=True, deadline=None)

WORDS = st.sampled_from(
    [
        "El",
        "plazo",
        "es",
        "de",
        "48",
        "horas",
        "Transporte",
        "incluido",
        "niño",
        "adiós",
        "pingüino",
        "Zürich",
        "naïve",
        "中文",
        "😀",
        "é",
        "Dr.",
        "Sra.",
        "Prof.",
        "López",
        "art.",
        "núm.",
        "tel.",
        "etc.",
        "Sr.",
        "1)",
        "2.",
        "[1]",
        "[2, 3]",
        "llegó",
        "y",
        "más",
        "texto",
    ]
)
ENDS = st.sampled_from([".", "!", "?", "..."])
JOINS = st.sampled_from([" ", "  ", "\n", "\n\n", "\t", " \n ", "\r\n", "   "])


@st.composite
def answer_texts(draw: Any) -> str:
    """Respuestas inventadas con abreviaturas, citas, listas y saltos variados."""
    count: int = draw(st.integers(1, 6))
    sentences: list[str] = []
    for _ in range(count):
        words: list[str] = draw(st.lists(WORDS, min_size=1, max_size=8))
        end: str = draw(ENDS)
        sentences.append(" ".join(words) + end)
    text: str = sentences[0]
    for sentence in sentences[1:]:
        joiner: str = draw(JOINS)
        text += joiner + sentence
    if draw(st.booleans()):
        tail: str = draw(st.sampled_from([" [3]", " [1][2]", "."]))
        text += tail
    return text


def split_unlimited(text: str) -> list[str]:
    """Parte sin que los límites de la API estorben: caben todas las frases."""
    assume(text.strip())
    return split_claims(text, max_claims=len(text) + 2, max_chars=len(text))


@CASES
@given(text=answer_texts())
def test_claims_are_clean_single_spaced(text: str) -> None:
    for claim in split_unlimited(text):
        assert claim, "frase vacía"
        assert claim == claim.strip()
        assert "  " not in claim
        assert re.search(r"[^\S ]", claim) is None, f"blanco raro en {claim!r}"


@CASES
@given(text=answer_texts())
def test_joining_claims_reproduces_normalized_text(text: str) -> None:
    claims = split_unlimited(text)
    assert " ".join(claims) == re.sub(r"\s+", " ", text.strip())


@CASES
@given(text=answer_texts())
def test_raw_sentence_offsets_tile_text(text: str) -> None:
    """Desplazamientos válidos, en orden, sin solape; con los huecos sale el texto."""
    stripped = text.strip()
    assume(stripped)
    raws = _split_sentences(stripped)
    assert raws, "siempre hay al menos una frase"
    spans: list[tuple[int, int]] = []
    position = 0
    for raw in raws:
        assert raw, "frase cruda vacía"
        index = stripped.find(raw, position)
        assert index >= position, f"{raw!r} no aparece tras {position}"
        spans.append((index, index + len(raw)))
        position = index + len(raw)
    assert spans[0][0] == 0, "la primera frase empieza en 0"
    assert spans[-1][1] == len(stripped), "la última frase llega al final"
    for (start, end), (next_start, _) in pairwise(spans):
        assert 0 <= start < end <= len(stripped)
        assert end <= next_start, "las frases no se solapan"
        assert not stripped[end:next_start].strip(), "el hueco es solo blanco"
    assert 0 <= spans[-1][0] < spans[-1][1] <= len(stripped)
    assert (
        "".join(
            raw if i == 0 else stripped[spans[i - 1][1] : spans[i][0]] + raw
            for i, raw in enumerate(raws)
        )
        == stripped
    )


@CASES
@given(text=answer_texts())
def test_claims_match_raw_sentences(text: str) -> None:
    claims = split_unlimited(text)
    raws = _split_sentences(text.strip())
    assert len(claims) == len(raws), "ninguna frase se pierde al normalizar blancos"
    for claim, raw in zip(claims, raws, strict=True):
        assert claim == re.sub(r"\s+", " ", raw).strip()


@CASES
@given(text=answer_texts())
def test_split_is_deterministic(text: str) -> None:
    assert split_unlimited(text) == split_unlimited(text)


def test_blank_and_whitespace_only_raise() -> None:
    for blank in ["", "   ", "\n\t ", " \r\n "]:
        with pytest.raises(ValueError):
            split_claims(blank, 10, 1000)


@CASES
@given(text=answer_texts())
def test_limits_raise(text: str) -> None:
    assume(text.strip())
    with pytest.raises(ValueError):
        split_claims(text, 10, len(text) - 1)
    with pytest.raises(ValueError):
        split_claims(text, 0, len(text))
