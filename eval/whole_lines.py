"""Brazo `whole_lines` (I12): las continuaciones empiezan en un inicio de línea del solape.

Producción (§3.37) adelanta el inicio de cada continuación hasta una frontera de palabra.
En una lista con filas largas, ese inicio cae a mitad de fila: el fragmento abre con la
cola de la fila anterior sin su nombre. Este brazo solo existe en `eval/`: cambia el
troceador de `core` dentro de un bloque `with` y no toca nada fuera.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Final
from unittest import mock

from ragmur.ingestion import chunker
from ragmur.ingestion.extractors.core import extract_text

# Producción: `CHUNK_SIZE` 800 y `CHUNK_OVERLAP` 120.
CHUNK_SIZE: Final[int] = 800
CHUNK_OVERLAP: Final[int] = 120
# La frontera de palabra de producción, guardada antes de que el brazo la cambie.
WORD_START: Final[Callable[[str, int, int], int]] = chunker._snap_to_word_start


def whole_line_start(text: str, start: int, limit: int) -> int:
    """Inicio de la continuación; `limit` es el final del fragmento anterior.

    Si el fragmento anterior acaba en salto de línea, la continuación empieza en la
    primera línea que arranca dentro del solape, sin líneas vacías delante. Si no hay
    ninguna, empieza en `limit`. Si acaba a mitad de línea, manda §3.37.
    """
    if limit == 0 or text[limit - 1] != "\n":
        return WORD_START(text, start, limit)
    position = text.find("\n", max(start - 1, 0), limit) + 1
    while position < limit and text[position] == "\n":
        position += 1
    return position


@contextmanager
def applied(enabled: bool) -> Iterator[None]:
    """Cambia el inicio de las continuaciones solo dentro del bloque."""
    if not enabled:
        yield
        return
    with mock.patch.object(chunker, "_snap_to_word_start", whole_line_start):
        yield


def split_markdown(path: Path, *, whole_lines: bool) -> list[chunker.Chunk]:
    """Troceado real de un Markdown: el extractor y `split_document` de producción."""
    text = path.read_text(encoding="utf-8")
    extraction = extract_text(path, "text/markdown", len(text) + 1)
    with applied(whole_lines):
        document = chunker.split_document(
            extraction, uuid.uuid4(), uuid.uuid4(), None, size=CHUNK_SIZE, overlap=CHUNK_OVERLAP
        )
    return document.chunks
