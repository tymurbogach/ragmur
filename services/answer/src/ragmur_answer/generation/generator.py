"""Redacta la respuesta con el LLM y extrae las citas."""

from __future__ import annotations

import re
from dataclasses import dataclass

from ragmur_answer.client.core import Chunk
from ragmur_answer.core.config import LLMSettings
from ragmur_answer.generation.prompt import NO_INFO, build_messages, fit_chunks
from ragmur_answer.llm.provider import Completion, complete

_CITATION = re.compile(r"\[(\d{1,3})\]")
# Marcador de cita con su espacio previo: `[1]`, `[1, 2]`, `[3-4]`, `[1][2]`.
_MARKER = re.compile(r"\s*\[\d{1,3}(?:\s*[,\u2013-]\s*\d{1,3})*\]")


@dataclass(frozen=True)
class Generated:
    """Respuesta redactada con los fragmentos usados y los citados."""

    text: str | None
    abstained: bool
    used: list[Chunk]
    cited: list[Chunk]
    completion: Completion


def cited_numbers(text: str, limit: int) -> list[int]:
    """Números `[n]` válidos (1..limit) en orden de aparición, sin repetir."""
    seen: list[int] = []
    for match in _CITATION.finditer(text):
        number = int(match.group(1))
        if 1 <= number <= limit and number not in seen:
            seen.append(number)
    return seen


def strip_citations(text: str) -> str:
    """Quita los marcadores `[n]` del texto que se manda a verificar.

    Con el marcador pegado, el verificador puntúa peor una frase idéntica a la del
    documento (en una prueba, apoyo 0,997 sin marcador y 0,826 con él). El usuario
    sigue recibiendo la respuesta con sus citas.
    """
    return _MARKER.sub("", text).strip()


async def generate(
    question: str,
    chunks: list[Chunk],
    *,
    settings: LLMSettings,
    max_context_chars: int,
) -> Generated:
    """Pide la respuesta al LLM y devuelve texto, abstención y citas."""
    used = fit_chunks(chunks, max_context_chars)
    completion = await complete(
        build_messages(question, used), settings=settings, temperature=0.0, think=settings.llm_think
    )
    text = completion.text.strip()
    if not text or NO_INFO in text:
        return Generated(None, True, used, [], completion)
    cited = [used[number - 1] for number in cited_numbers(text, len(used))]
    return Generated(text, False, used, cited, completion)
