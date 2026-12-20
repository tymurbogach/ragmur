"""Redacta la respuesta con el LLM y la lee sin suponer qué modelo la escribió.

La lectura no depende del modelo (DECISIONS §3.88): acepta citas agrupadas, variantes
de `NO_INFO` y bloques de razonamiento que algunos modelos dejan en el texto.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from typing import Final, Literal

from ragmur_answer.client.core import Chunk
from ragmur_answer.core.config import LLMSettings
from ragmur_answer.generation.prompt import build_messages, fit_chunks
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

# Una sola gramática de cita: `[1]`, `[1, 2]`, `[3-4]`, `[1][2]`.
_GROUP: Final = r"\[(\d{1,3}(?:\s*[,\u2013-]\s*\d{1,3})*)\]"
_CITATION: Final = re.compile(_GROUP)
# Marcador de cita con su espacio previo, para quitarlo del texto.
MARKER: Final = re.compile(r"\s*" + _GROUP)
_RANGE: Final = re.compile(r"\s*[\u2013-]\s*")
# `NO_INFO` con las variantes que escriben otros modelos: `NO INFO`, `NO-INFO`, `**NO_INFO**`.
_NO_INFO: Final = re.compile(r"\bNO[ _-]?INFO\b")
# Razonamiento que algunos modelos dejan en el texto en vez de en su campo propio.
_REASONING: Final = re.compile(r"<(think|thinking|reasoning)>.*?</\1>", re.S | re.I)
_REASONING_TAG: Final = re.compile(r"</?(?:think|thinking|reasoning)>", re.I)
# Negativa dicha con palabras. Solo cuenta si la respuesta entera no cita nada.
_REFUSAL: Final = re.compile(
    r"\bno (?:se )?(?:especifica|menciona|indica|incluye|proporciona|detalla|dice|encuentra"
    r"|aparece|consta|contiene|contienen|mencionan|especifican|indican)\b"
    r"|\bno hay (?:información|datos|ninguna información)"
    r"|\bno (?:es posible|se puede) (?:determinar|responder|saber)"
    r"|\b(?:does not|doesn't|do not|don't) (?:mention|specify|contain|provide|say|include"
    r"|state|indicate)\b"
    r"|\bno information\b|\bnot (?:mentioned|specified|provided|stated|found)\b"
    r"|\b(?:cannot|can't|can not) be (?:determined|answered)\b|\bunable to (?:determine|answer)",
    re.I,
)

Reason = Literal["answer", "empty", "no_info", "refusal"]


@dataclass(frozen=True)
class Generated:
    """Respuesta redactada con los fragmentos usados y los citados."""

    text: str | None
    abstained: bool
    used: list[Chunk]
    cited: list[Chunk]
    completion: Completion
    reason: Reason = "answer"


def cited_numbers(text: str, limit: int) -> list[int]:
    """Números citados válidos (1..limit) en orden de aparición, sin repetir.

    Lee `[2]`, `[1, 3]` y rangos como `[2-4]`. Un rango al revés o fuera de 1..limit
    solo aporta sus extremos válidos.
    """
    seen: list[int] = []
    for match in _CITATION.finditer(text):
        for part in match.group(1).split(","):
            ends = [int(value) for value in _RANGE.split(part.strip())]
            low, high = ends[0], ends[-1]
            numbers = range(low, high + 1) if low <= high <= limit else ends
            for number in numbers:
                if 1 <= number <= limit and number not in seen:
                    seen.append(number)
    return seen


def strip_reasoning(text: str) -> str:
    """Quita los bloques de razonamiento que el modelo dejó en el texto.

    Con un bloque sin cerrar no se sabe dónde acaba el razonamiento: no queda nada.
    Con solo la etiqueta de cierre, vale lo que va detrás.
    """
    text = _REASONING.sub("", text)
    lowered = text.lower()
    for closing in ("</think>", "</thinking>", "</reasoning>"):
        if closing in lowered:
            text = text[lowered.rindex(closing) + len(closing) :]
            lowered = text.lower()
    if _REASONING_TAG.search(text):
        return ""
    return text.strip()


def read_answer(raw: str, limit: int, *, detect_refusals: bool) -> tuple[str | None, Reason]:
    """Lee la salida cruda del modelo: el texto que se entrega o `None` si se abstiene.

    `limit` es el número de fragmentos que vio el modelo. Una negativa con palabras solo
    cuenta como abstención con `detect_refusals` y si la respuesta no cita ninguno.
    """
    text = strip_reasoning(raw)
    if not text:
        return None, "empty"
    if _NO_INFO.search(text):
        return None, "no_info"
    if detect_refusals and not cited_numbers(text, limit) and _REFUSAL.search(text):
        return None, "refusal"
    return text, "answer"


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
    detect_refusals: bool = False,
) -> Generated:
    """Pide la respuesta al LLM y devuelve texto, abstención y citas."""
    used = fit_chunks(chunks, max_context_chars)
    completion = await complete(
        build_messages(question, used), settings=settings, temperature=0.0, think=settings.llm_think
    )
    text, reason = read_answer(completion.text, len(used), detect_refusals=detect_refusals)
    if text is None:
        return Generated(None, True, used, [], completion, reason)
    cited = [used[number - 1] for number in cited_numbers(text, len(used))]
    return Generated(text, False, used, cited, completion, reason)


async def generate_within(
    question: str,
    chunks: list[Chunk],
    *,
    settings: LLMSettings,
    fallback: LLMSettings | None,
    max_context_chars: int,
    total_seconds: float,
    fallback_seconds: float,
    detect_refusals: bool = False,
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
                    question,
                    chunks,
                    settings=settings,
                    max_context_chars=max_context_chars,
                    detect_refusals=detect_refusals,
                )
            try:
                async with asyncio.timeout(total_seconds - fallback_seconds):
                    return await generate(
                        question,
                        chunks,
                        settings=settings,
                        max_context_chars=max_context_chars,
                        detect_refusals=detect_refusals,
                    )
            except (LLMAuthError, LLMQuotaExceeded, LLMConfigError):
                raise
            except (TimeoutError, LLMError) as exc:
                logger.warning(
                    "llm fallback",
                    extra={"model": fallback.llm_model, "error": type(exc).__name__},
                )
            return await generate(
                question,
                chunks,
                settings=fallback,
                max_context_chars=max_context_chars,
                detect_refusals=detect_refusals,
            )
    except TimeoutError as exc:
        raise LLMTimeout("LLM generation exceeded its total deadline") from exc
