"""Redacta la respuesta con el LLM y extrae las citas."""

from __future__ import annotations

import re
from dataclasses import dataclass

from ragmur_answer.client.core import Chunk
from ragmur_answer.core.config import LLMSettings
from ragmur_answer.generation.prompt import NO_INFO, build_messages, fit_chunks
from ragmur_answer.llm.provider import Completion, complete

_CITATION = re.compile(r"\[(\d{1,3})\]")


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


async def generate(
    question: str,
    chunks: list[Chunk],
    *,
    settings: LLMSettings,
    max_context_chars: int,
) -> Generated:
    """Pide la respuesta al LLM y devuelve texto, abstención y citas."""
    used = fit_chunks(chunks, max_context_chars)
    completion = await complete(build_messages(question, used), settings=settings, temperature=0.0)
    text = completion.text.strip()
    if not text or NO_INFO in text:
        return Generated(None, True, used, [], completion)
    cited = [used[number - 1] for number in cited_numbers(text, len(used))]
    return Generated(text, False, used, cited, completion)
