"""Comprobador puro de coherencia entre PostgreSQL y Qdrant.

Coherencia significa que los dos almacenes cuentan la misma historia: cada
documento disponible tiene sus fragmentos y ningún fragmento apunta a un
documento que no existe, se está borrando o ya no está disponible. Un huérfano
(orphan) es justo eso: un documento sin fragmentos o un fragmento sin
documento válido. Un punto cruzado (cross-tenant) es un fragmento guardado en
el espacio de un tenant pero que pertenece a otro. Un duplicado es el mismo
identificador de punto dos veces.

El módulo es puro: no toca red ni disco. Recibe listas de filas (lo que dice
PostgreSQL) y de puntos (lo que dice Qdrant) y devuelve un informe. La etapa
`resilience` recoge esas listas con la API real y leyendo Qdrant solo a través
de `retrieval/store.py`, y exige 0 huérfanos, 0 cruzados y 0 duplicados.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class DocumentRow:
    """Una fila de documentos: lo que PostgreSQL dice que existe."""

    id: str
    tenant: str
    status: str


@dataclass(frozen=True, slots=True)
class ChunkPoint:
    """Un punto de Qdrant: a qué documento dice pertenecer y de qué tenant es."""

    id: str
    document_id: str
    tenant: str


# Estados que exponen documentos para búsqueda y verificación. Solo un
# documento `indexed` (o el alias histórico `ready`) puede tener fragmentos
# visibles; cualquier otro estado con fragmentos es un resto a medio indexar.
INDEXED_STATUSES = frozenset({"indexed", "ready"})


@dataclass(frozen=True, slots=True)
class CoherenceReport:
    """Resultado del chequeo, con listas de identificadores ordenadas."""

    orphan_documents: tuple[str, ...] = ()
    orphan_chunks: tuple[str, ...] = ()
    stray_chunks: tuple[str, ...] = ()
    cross_tenant_points: tuple[str, ...] = ()
    duplicate_chunks: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        """Verdadero cuando no hay nada que limpiar."""
        return not (
            self.orphan_documents
            or self.orphan_chunks
            or self.stray_chunks
            or self.cross_tenant_points
            or self.duplicate_chunks
        )

    def counts(self) -> dict[str, int]:
        """Número de casos por categoría."""
        return {
            "orphan_documents": len(self.orphan_documents),
            "orphan_chunks": len(self.orphan_chunks),
            "stray_chunks": len(self.stray_chunks),
            "cross_tenant_points": len(self.cross_tenant_points),
            "duplicate_chunks": len(self.duplicate_chunks),
        }


@dataclass
class _MutableReport:
    """Acumulador interno; `check_coherence` lo congela al final."""

    orphan_documents: list[str] = field(default_factory=list)
    orphan_chunks: list[str] = field(default_factory=list)
    stray_chunks: list[str] = field(default_factory=list)
    cross_tenant_points: list[str] = field(default_factory=list)
    duplicate_chunks: list[str] = field(default_factory=list)


def check_coherence(
    documents: list[DocumentRow] | tuple[DocumentRow, ...],
    chunks: list[ChunkPoint] | tuple[ChunkPoint, ...],
) -> CoherenceReport:
    """Cruza filas y puntos y clasifica cada incoherencia.

    Reglas (todas con entradas falsas en los tests):

    - Documento huérfano: estado `indexed`/`ready` sin ningún fragmento.
    - Fragmento huérfano: su documento no existe o está en `deleting`
      (borrado a medias; el borrado completo elimina la fila).
    - Resto (stray): fragmento cuyo documento existe pero no está
      `indexed`/`ready` (a medias, fallido o no admitido con restos).
    - Punto cruzado: el tenant del punto difiere del tenant del documento.
    - Duplicado: el mismo identificador de punto aparece dos veces o más.
    """
    report = _MutableReport()
    docs_by_id = {doc.id: doc for doc in documents}
    counts: Counter[str] = Counter(chunk.id for chunk in chunks)
    for point_id, times in counts.items():
        if times > 1:
            report.duplicate_chunks.append(point_id)
    chunks_per_doc: Counter[str] = Counter(chunk.document_id for chunk in chunks)
    for doc in documents:
        if doc.status in INDEXED_STATUSES and chunks_per_doc.get(doc.id, 0) == 0:
            report.orphan_documents.append(doc.id)
    for chunk in chunks:
        found = docs_by_id.get(chunk.document_id)
        if found is None or found.status == "deleting":
            report.orphan_chunks.append(chunk.id)
        elif found.status not in INDEXED_STATUSES:
            report.stray_chunks.append(chunk.id)
        elif chunk.tenant != found.tenant:
            report.cross_tenant_points.append(chunk.id)
    return CoherenceReport(
        orphan_documents=tuple(sorted(set(report.orphan_documents))),
        orphan_chunks=tuple(sorted(set(report.orphan_chunks))),
        stray_chunks=tuple(sorted(set(report.stray_chunks))),
        cross_tenant_points=tuple(sorted(set(report.cross_tenant_points))),
        duplicate_chunks=tuple(sorted(set(report.duplicate_chunks))),
    )


__all__ = [
    "INDEXED_STATUSES",
    "ChunkPoint",
    "CoherenceReport",
    "DocumentRow",
    "check_coherence",
]
