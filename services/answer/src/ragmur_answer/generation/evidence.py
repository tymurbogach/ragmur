"""Decide si la búsqueda encontró algo lo bastante parecido a la pregunta."""

from __future__ import annotations

from collections.abc import Sequence

from ragmur_answer.client.core import Chunk
from ragmur_answer.core.config import Settings
from ragmur_answer.generation.language import detect_language


def is_weak(chunks: Sequence[Chunk], threshold: float | None) -> bool | None:
    """`True` si ni el mejor fragmento llega a `threshold`; `None` si no se puede saber.

    Solo compara notas del reordenador: las de fusión (`rrf`) van en otra escala.
    """
    if threshold is None or not chunks or any(c.score_type != "reranker" for c in chunks):
        return None
    return max(chunk.score for chunk in chunks) < threshold


def cut_for(settings: Settings, question: str, chunks: Sequence[Chunk]) -> float | None:
    """Corte del aviso según el idioma. Sin corte general, el aviso está apagado."""
    cut = settings.answer_weak_evidence_score
    english = settings.answer_weak_evidence_score_en
    if cut is None or english is None:
        return cut
    text = " ".join([question, *(chunk.text for chunk in chunks)])
    return english if detect_language(text) == "en" else cut
