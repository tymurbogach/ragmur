"""Coordinación de extracción y recuperación tras un reinicio."""

import asyncio
import logging
import time
from pathlib import Path
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ragmur.core.config import Settings
from ragmur.core.logging import error_chain
from ragmur.db.models import Document
from ragmur.ingestion.extractors.core import ExtractionResult, Fragment
from ragmur.ingestion.extractors.runner import extract_in_process
from ragmur.ingestion.indexer import IncompleteCleanupError, Indexer
from ragmur.ingestion.storage import resolve_document_path

logger = logging.getLogger(__name__)


class IngestionCoordinator:
    """Limita trabajos aceptados y activos en una instancia."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        settings: Settings,
        indexer: Indexer | None = None,
    ) -> None:
        self.sessions = sessions
        self.settings = settings
        self.indexer = indexer
        self.accepted: set[UUID] = set()
        self.semaphore = asyncio.Semaphore(settings.ingestion_max_active)
        self.sleep = asyncio.sleep

    def reserve(self, document_id: UUID) -> bool:
        """Reserva capacidad antes de aceptar una subida."""
        if document_id in self.accepted:
            return False
        if len(self.accepted) >= self.settings.ingestion_max_jobs:
            return False
        self.accepted.add(document_id)
        return True

    def release(self, document_id: UUID) -> None:
        """Libera una reserva tras finalizar o fallar."""
        self.accepted.discard(document_id)

    async def index_with_retry(
        self,
        tenant_id: UUID,
        document_id: UUID,
        owner_id: str | None,
        filename: str,
        extraction: ExtractionResult,
    ) -> int:
        """Indexa y repite el intento si falla por un corte pasajero de Qdrant.

        Cada intento limpia los puntos parciales antes de escribir, así que repetir
        es seguro. Un documento sin texto indexable (`ValueError`) no se repite.
        """
        assert self.indexer is not None
        retries = self.settings.ingestion_index_retries
        for attempt in range(retries + 1):
            try:
                return await self.indexer.index(
                    tenant_id, document_id, owner_id, filename, extraction
                )
            except ValueError:
                raise
            except Exception as exc:
                if attempt >= retries:
                    raise
                delay = self.settings.ingestion_retry_backoff_seconds * 2**attempt
                logger.warning(
                    "indexado fallido, se repite",
                    extra={
                        "document_id": str(document_id),
                        "attempt": attempt + 1,
                        "delay": delay,
                        "error": error_chain(exc),
                    },
                )
                await self.sleep(delay)
        raise AssertionError("unreachable")

    async def run(self, tenant_id: UUID, document_id: UUID) -> None:
        """Extrae un documento con una sesión propia."""
        try:
            async with self.semaphore, self.sessions() as session:
                doc = await session.scalar(
                    select(Document).where(
                        Document.id == document_id, Document.tenant_id == tenant_id
                    )
                )
                if doc is None or doc.status != "pending":
                    return
                doc.status = "processing"
                await session.commit()
                try:
                    result = await extract_in_process(
                        resolve_document_path(
                            self.settings.storage_dir, document_id, doc.storage_path
                        ),
                        doc.mime_type,
                        max_chars=self.settings.max_extracted_chars,
                        max_pages=self.settings.max_pdf_pages,
                        min_chars=self.settings.pdf_min_chars_per_page,
                        max_expanded_bytes=self.settings.max_docx_expanded_bytes,
                        deadline_seconds=self.settings.extraction_timeout_seconds,
                    )
                    if result.get("status") == "ok":
                        extracted = result["result"]
                        doc.page_count = extracted["page_count"]
                        doc.diagnostic = "; ".join(extracted["warnings"]) or None
                        doc.error = None
                        if self.indexer is None:
                            doc.status = "extracted"
                        else:
                            extraction = ExtractionResult(
                                fragments=[
                                    Fragment(text=part["text"], locator=part["locator"])
                                    for part in extracted["fragments"]
                                ],
                                page_count=extracted["page_count"],
                                warnings=extracted["warnings"],
                            )
                            doc.chunk_count = await self.index_with_retry(
                                tenant_id, document_id, doc.owner_id, doc.filename, extraction
                            )
                            doc.status = "indexed"
                    elif result.get("status") == "unsupported":
                        doc.status = "unsupported"
                        doc.error = result.get("error", "Contenido no admitido")
                    else:
                        doc.status = "failed"
                        doc.error = result.get("error", "Error de extracción")
                except IncompleteCleanupError as exc:
                    logger.warning(
                        "limpieza de puntos pendiente",
                        extra={"document_id": str(document_id), "error": error_chain(exc)},
                    )
                    doc.status = "failed"
                    doc.error = "No se pudo completar la limpieza del índice"
                except asyncio.CancelledError:
                    raise
                except KeyboardInterrupt:
                    raise
                except Exception as exc:
                    logger.warning(
                        "fallo de extracción",
                        extra={"document_id": str(document_id), "error": error_chain(exc)},
                    )
                    doc.status = "failed"
                    doc.error = "No se pudo completar la extracción"
                await session.commit()
        except Exception as exc:
            logger.warning(
                "trabajo de ingesta interrumpido",
                extra={"document_id": str(document_id), "error": error_chain(exc)},
            )
            if self.indexer is not None:
                try:
                    await self.indexer.cleanup(tenant_id, document_id)
                except Exception:
                    logger.warning("limpieza de puntos pendiente")
                    return
            try:
                async with self.sessions() as session:
                    await session.execute(
                        update(Document)
                        .where(
                            Document.id == document_id,
                            Document.tenant_id == tenant_id,
                            Document.status.in_(("pending", "processing")),
                        )
                        .values(status="failed", error="No se pudo completar la extracción")
                    )
                    await session.commit()
            except Exception:
                logger.warning("no se pudo registrar el fallo de ingesta")
        finally:
            self.release(document_id)

    async def reconcile(self) -> None:
        """Marca trabajos interrumpidos y termina borrados antes de servir tráfico.

        Cada documento va en su propia sesión: una fila corrupta o un fallo transitorio
        no impide reconciliar el resto ni bloquea el arranque.
        """
        root = self.settings.storage_dir.resolve()
        await asyncio.to_thread(root.mkdir, parents=True, exist_ok=True)
        # Columnas sueltas y no objetos: un `rollback()` caduca los objetos de la sesión,
        # y leerlos después exige una consulta que aquí no se puede hacer.
        columns = select(Document.id, Document.tenant_id, Document.storage_path)
        async with self.sessions() as session:
            interrupted = (
                await session.execute(columns.where(Document.status.in_(("pending", "processing"))))
            ).all()
            deleting = (await session.execute(columns.where(Document.status == "deleting"))).all()
        for document_id, tenant_id, _ in interrupted:
            try:
                await self._fail_interrupted(tenant_id, document_id)
            except Exception as exc:
                logger.warning(
                    "no se pudo limpiar un trabajo interrumpido",
                    extra={"document_id": str(document_id), "error": error_chain(exc)},
                )
        for document_id, tenant_id, storage_path in deleting:
            try:
                await self._finish_deletion(root, tenant_id, document_id, storage_path)
            except Exception as exc:
                logger.warning(
                    "no se pudo completar un borrado pendiente",
                    extra={"document_id": str(document_id), "error": error_chain(exc)},
                )
        await self._remove_orphans(root)

    async def _fail_interrupted(self, tenant_id: UUID, document_id: UUID) -> None:
        """Limpia los puntos de un trabajo a medias y lo deja como fallido."""
        if self.indexer is not None:
            await self.indexer.cleanup(tenant_id, document_id)
        async with self.sessions() as session:
            await session.execute(
                update(Document)
                .where(Document.id == document_id, Document.tenant_id == tenant_id)
                .values(status="failed", error="La ingesta se interrumpió durante el reinicio")
            )
            await session.commit()

    async def _finish_deletion(
        self, root: Path, tenant_id: UUID, document_id: UUID, storage_path: str
    ) -> None:
        """Termina un borrado: primero los puntos, luego el original y al final la fila."""
        path = resolve_document_path(root, document_id, storage_path)
        if self.indexer is not None:
            await self.indexer.cleanup(tenant_id, document_id)
        await asyncio.to_thread(path.unlink, missing_ok=True)
        async with self.sessions() as session:
            await session.execute(
                delete(Document).where(Document.id == document_id, Document.tenant_id == tenant_id)
            )
            await session.commit()

    async def _remove_orphans(self, root: Path) -> None:
        """Borra temporales viejos y originales viejos cuyo documento ya no existe.

        El original se reconoce por su nombre, que es el identificador del documento, y no
        por su ruta: si la carpeta cambia de sitio, sus ficheros siguen teniendo dueño.
        Con la base de datos vacía no se borra ningún original: es más probable una
        restauración a medias que una carpeta llena de basura.
        """
        async with self.sessions() as session:
            known = {str(item) for item in (await session.scalars(select(Document.id))).all()}
        now = time.time()
        kept = 0
        for entry in await asyncio.to_thread(lambda: list(root.iterdir())):
            temporary = entry.name.startswith(".upload-")
            if not temporary and (not _is_document_name(entry.name) or entry.name in known):
                continue
            if (
                entry.is_symlink()
                or not entry.is_file()
                or now - entry.stat().st_mtime < self.settings.orphan_min_age_seconds
            ):
                continue
            if not temporary and not known:
                kept += 1
                continue
            await asyncio.to_thread(entry.unlink, missing_ok=True)
        if kept:
            logger.warning(
                "hay originales y la base de datos está vacía: no se borra ninguno",
                extra={"files": kept},
            )


def _is_document_name(name: str) -> bool:
    """Dice si el nombre de fichero es un identificador de documento."""
    try:
        return str(UUID(name)) == name
    except ValueError:
        return False
