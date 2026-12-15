"""Quita de la respuesta las frases que no pasan la verificación.

`core` corta en frases el texto sin citas y con los espacios normalizados. Aquí se
localiza cada frase en la respuesta original, para quitarla con sus marcadores `[n]`
y dejar el resto como el modelo lo escribió.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from ragmur_answer.generation.generator import MARKER

_EMPTY_LINE = re.compile(r"[ \t]*(?:[-*•]|\d+[.)])?[ \t]*")


def _normalize(text: str) -> tuple[str, list[int]]:
    """El texto como lo ve `core` y la posición original de cada carácter."""
    skipped = {i for match in MARKER.finditer(text) for i in range(*match.span())}
    chars: list[str] = []
    positions: list[int] = []
    for index, char in enumerate(text):
        if index in skipped:
            continue
        if char.isspace():
            if not chars or chars[-1] == " ":
                continue
            char = " "
        chars.append(char)
        positions.append(index)
    return "".join(chars), positions


def remove_sentences(text: str, sentences: Sequence[str], bad: set[int]) -> str:
    """Devuelve `text` sin las frases de los índices `bad`.

    `sentences` son las frases de `core`, en orden. Si una no aparece en `text`, no se
    puede saber qué borrar y se devuelve `""`: ante la duda no sale nada.
    """
    plain, positions = _normalize(text)
    spans: list[tuple[int, int]] = []
    cursor = 0
    for index, sentence in enumerate(sentences):
        start = plain.find(sentence, cursor)
        if start < 0:
            return ""
        cursor = start + len(sentence)
        if index not in bad:
            continue
        first, end = positions[start], positions[cursor - 1] + 1
        while marker := MARKER.match(text, end):
            end = marker.end()
        spans.append((first, end))

    kept = list(text)
    for first, end in spans:
        kept[first:end] = [""] * (end - first)
    lines = []
    for before, after in zip(text.split("\n"), _split_like(text, kept), strict=True):
        if before != after and _EMPTY_LINE.fullmatch(after):
            continue
        lines.append(after.strip() if before != after else after)
    return "\n".join(lines).strip()


def _split_like(text: str, kept: list[str]) -> list[str]:
    """Parte `kept` por los saltos de línea de `text`, aunque se hayan borrado."""
    lines: list[str] = [""]
    for original, current in zip(text, kept, strict=True):
        if original == "\n":
            lines.append("")
        else:
            lines[-1] += current
    return lines
