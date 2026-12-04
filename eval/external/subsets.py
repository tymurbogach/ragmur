"""Subconjuntos fijos para los exámenes largos del ciclo R.

Un subconjunto fijo es una lista cerrada de documentos o preguntas que se
mide siempre igual: con la misma semilla (un número que fija el azar) sale
siempre la misma lista, así que dos ejecuciones miden lo mismo.

La única función, `sample_distractors`, elige documentos de relleno
(distractores: documentos que no responden a la pregunta, para que el
examen tenga que buscar entre muchos). Ordena los ids antes de muestrear
para que el resultado no dependa del orden en que lleguen.
"""

from __future__ import annotations

import random
from collections.abc import Iterable


def sample_distractors(
    all_ids: Iterable[str], exclude: Iterable[str], n: int, seed: int
) -> list[str]:
    """Elige `n` distractores de `all_ids` sin tocar los de `exclude`.

    Determinista (siempre igual) para la misma semilla: los candidatos se
    ordenan antes de muestrear, así que el orden de entrada no importa.
    Falla con `ValueError` si `n` es negativo o si no hay candidatos
    bastantes, en lugar de devolver una lista corta en silencio.
    """
    if n < 0:
        raise ValueError(f"n negativo: {n}")
    pool = sorted(set(all_ids) - set(exclude))
    if n > len(pool):
        raise ValueError(f"piden {n} distractores y solo hay {len(pool)} candidatos")
    return random.Random(seed).sample(pool, n)


__all__ = ["sample_distractors"]
