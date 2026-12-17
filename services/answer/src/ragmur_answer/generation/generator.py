"""Redacta la respuesta con el LLM y extrae las citas."""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass

from ragmur_answer.client.core import Chunk
from ragmur_answer.core.config import LLMSettings
from ragmur_answer.generation.prompt import NO_INFO, build_messages, fit_chunks
from ragmur_answer.llm.provider import (
    Completion,
    LLMAuthError,
    LLMConfigError,
    LLMError,
    LLMQuotaExceeded,
    LLMTimeout,
    complete,
)

logger = logging.getLogger(__name__)

_CITATION = re.compile(r"\[(\d{1,3})\]")
# Marcador de cita con su espacio previo: `[1]`, `[1, 2]`, `[3-4]`, `[1][2]`.
MARKER = re.compile(r"\s*\[\d{1,3}(?:\s*[,\u2013-]\s*\d{1,3})*\]")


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
    return MARKER.sub("", text).strip()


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


async def generate_within(
    question: str,
    chunks: list[Chunk],
    *,
    settings: LLMSettings,
    fallback: LLMSettings | None,
    max_context_chars: int,
    total_seconds: float,
    fallback_seconds: float,
) -> Generated:
    """Redacta dentro de `total_seconds`, con un modelo de reserva si lo hay.

    Con reserva, el modelo principal dispone de `total_seconds - fallback_seconds`.
    Si falla o no llega, contesta el de reserva. Un error de credenciales, de crédito
    o de configuración no cambia de modelo: taparía un problema que hay que arreglar.
    """
    try:
        async with asyncio.timeout(total_seconds):
            if fallback is None:
                return await generate(
                    question, chunks, settings=settings, max_context_chars=max_context_chars
                )
            try:
                async with asyncio.timeout(total_seconds - fallback_seconds):
                    return await generate(
                        question, chunks, settings=settings, max_context_chars=max_context_chars
                    )
            except (LLMAuthError, LLMQuotaExceeded, LLMConfigError):
                raise
            except (TimeoutError, LLMError) as exc:
                logger.warning(
                    "llm fallback",
                    extra={"model": fallback.llm_model, "error": type(exc).__name__},
                )
            return await generate(
                question, chunks, settings=fallback, max_context_chars=max_context_chars
            )
    except TimeoutError as exc:
        raise LLMTimeout("LLM generation exceeded its total deadline") from exc
