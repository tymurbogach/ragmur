"""Fragmentos de relleno del ciclo Y: textos de otro tema, elegidos por hash.

Un relleno simula el fragmento citado que no tiene que ver con la frase. Sirve para
entrenar («contra esto, la respuesta es neutral») y para que práctica y examen puntúen
con varios fragmentos, como `/verify`.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from typing import Any, Final

FILLER_WORDS: Final[int] = 200

Row = dict[str, Any]


def digest(text: str) -> int:
    """Número estable de un texto, para elegir sin azar."""
    return int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big")


def cut(text: str) -> str:
    """Las primeras palabras de un texto: el tamaño de un fragmento."""
    return " ".join(text.split()[:FILLER_WORDS])


class Pool:
    """Textos de un conjunto, en orden estable, de los que sacar relleno."""

    def __init__(self, rows: Sequence[Row]) -> None:
        self._rows = sorted(rows, key=lambda row: digest(str(row["id"])))

    def pick(self, row: Row, count: int) -> list[str]:
        """`count` fragmentos distintos de otros temas para una fila."""
        total = len(self._rows)
        start = digest(str(row["id"])) % total
        chosen: list[str] = []
        for step in range(total):
            other = self._rows[(start + step) % total]
            if other["topic"] == row["topic"]:
                continue
            text = cut(other["premises"][0])
            if text not in chosen:
                chosen.append(text)
            if len(chosen) == count:
                return chosen
        raise ValueError(f"no hay {count} fragmentos de otros temas para {row['id']!r}")
