"""Decide si la búsqueda encontró algo lo bastante parecido a la pregunta."""

from __future__ import annotations

from collections.abc import Sequence

from ragmur_answer.client.core import Chunk


def is_weak(chunks: Sequence[Chunk], threshold: float | None) -> bool | None:
    """`True` si ni el mejor fragmento llega a `threshold`; `None` si no se puede saber.

    Solo compara notas del reordenador: las de fusión (`rrf`) van en otra escala.
    """
    if threshold is None or not chunks or any(c.score_type != "reranker" for c in chunks):
        return None
    return max(chunk.score for chunk in chunks) < threshold
