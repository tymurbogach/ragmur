"""Juzga las frases de una respuesta, con tope de frases y plazo total."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence

from ragmur_answer.core.config import LLMSettings
from ragmur_answer.llm.provider import LLMError
from ragmur_answer.verification.judge import Judgement, judge_sentence

logger = logging.getLogger(__name__)


async def judge_claims(
    sentences: Sequence[str],
    premises: Sequence[str],
    *,
    settings: LLMSettings,
    max_claims: int,
    timeout_seconds: float,
) -> list[Judgement | None]:
    """Un veredicto por frase y en el mismo orden; `None` si la frase quedó sin juzgar.

    Las frases se juzgan una a una. Al primer error del LLM o al agotar el plazo se
    deja de llamar: las siguientes fallarían igual y cada llamada cuesta cuota.
    """
    results: list[Judgement | None] = [None] * len(sentences)
    try:
        async with asyncio.timeout(timeout_seconds):
            for index, sentence in enumerate(sentences[:max_claims]):
                results[index] = await judge_sentence(sentence, premises, settings=settings)
    except TimeoutError:
        logger.warning("llm verifier deadline reached", extra={"claims": len(sentences)})
    except LLMError as exc:
        logger.warning("llm verifier call failed", extra={"error": type(exc).__name__})
    return results
