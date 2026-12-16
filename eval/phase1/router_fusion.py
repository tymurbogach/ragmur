"""Cuándo reescribir una búsqueda y cómo juntar sus resultados. Funciones puras."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Literal

Variant = Literal["v1", "v2", "v3"]

DEPTH = 10
RRF_K = 60
KEPT_FROM_ORIGINAL = 3


def should_trigger(top_score: float | None, score_type: str | None, threshold: float) -> bool:
    """Dice si la búsqueda original es lo bastante floja para reescribir.

    Sin resultados dispara siempre. Con resultados solo dispara si la puntuación es
    del reordenador: las de RRF no miden relevancia y no se comparan con `threshold`.
    """
    if top_score is None:
        return True
    return score_type == "reranker" and top_score < threshold


def _rrf[T](
    lists: Sequence[tuple[float, Sequence[T]]],
    original: Sequence[T],
    key: Callable[[T], str],
) -> list[T]:
    scores: dict[str, float] = {}
    items: dict[str, T] = {}
    for weight, ranked in lists:
        counted: set[str] = set()
        for rank, item in enumerate(ranked[:DEPTH], start=1):
            identity = key(item)
            if identity in counted:
                continue
            counted.add(identity)
            items.setdefault(identity, item)
            scores[identity] = scores.get(identity, 0.0) + weight / (RRF_K + rank)
    position = {key(item): rank for rank, item in reversed(list(enumerate(original[:DEPTH])))}
    order = sorted(
        items, key=lambda identity: (-scores[identity], position.get(identity, DEPTH), identity)
    )
    return [items[identity] for identity in order]


def fuse[T](
    original: Sequence[T],
    rewrites: Sequence[Sequence[T]],
    variant: Variant,
    *,
    key: Callable[[T], str],
) -> list[T]:
    """Junta la lista original con las de las reformulaciones.

    Todas las listas entran con profundidad `DEPTH` y se deduplica por `key`. Sin
    ninguna reformulación con resultados, devuelve la original tal cual.
    """
    found = [ranked for ranked in rewrites if ranked]
    if not found:
        return list(original[:DEPTH])
    if variant == "v3":
        head = list(original[:KEPT_FROM_ORIGINAL])
        taken = {key(item) for item in head}
        extra = _rrf([(1.0, ranked) for ranked in found], original, key)
        fresh = [item for item in extra if key(item) not in taken]
        result = head + fresh[:2]
        taken = {key(item) for item in result}
        for item in [*original[:DEPTH], *fresh[2:]]:
            if key(item) not in taken:
                taken.add(key(item))
                result.append(item)
        return result[:DEPTH]
    weight = 2.0 if variant == "v2" else 1.0
    lists = [(weight, original), *((1.0, ranked) for ranked in found)]
    return _rrf(lists, original, key)[:DEPTH]
