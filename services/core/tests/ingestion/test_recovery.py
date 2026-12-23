"""Recuperación de documentos tras una parada inesperada."""

import os
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock, Mock
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from ragmur.core.config import Settings, get_settings
from ragmur.db.models import Base, Document, Tenant
from ragmur.db.session import create_engine
from ragmur.ingestion.indexer import Indexer
from ragmur.ingestion.pipeline import IngestionCoordinator


async def test_recovery_marks_jobs_and_finishes_deletions(tmp_path: Path) -> None:
    settings = Settings(
        database_url=get_settings().database_url,
        api_key_hmac_secret="test-only",
        storage_dir=tmp_path,
        orphan_min_age_seconds=3600,
    )
    admin = create_engine(settings.database_url)
    schema = f"test_{uuid4().hex}"
    async with admin.begin() as connection:
        await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_async_engine(
        settings.database_url, connect_args={"server_settings": {"search_path": schema}}
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    tenant_id, pending_id, deleting_id = uuid4(), uuid4(), uuid4()
    pending_path, deleting_path = tmp_path / str(pending_id), tmp_path / str(deleting_id)
    pending_path.write_text("pending", encoding="utf-8")
    deleting_path.write_text("deleting", encoding="utf-8")
    orphan = tmp_path / str(uuid4())
    unrelated = tmp_path / "notes.txt"
    orphan.write_text("orphan", encoding="utf-8")
    unrelated.write_text("keep", encoding="utf-8")
    old = time.time() - 7200
    os.utime(orphan, (old, old))
    os.utime(unrelated, (old, old))
    try:
        async with factory() as session:
            session.add(Tenant(id=tenant_id, name="recovery-test"))
            await session.commit()
            for doc_id, path, status in (
                (pending_id, pending_path, "pending"),
                (deleting_id, deleting_path, "deleting"),
            ):
                session.add(
                    Document(
                        id=doc_id,
                        tenant_id=tenant_id,
                        filename="a.txt",
                        mime_type="text/plain",
                        content_sha256=str(doc_id),
                        storage_path=str(path),
                        status=status,
                    )
                )
            await session.commit()
        indexer = Mock(spec=Indexer)
        indexer.cleanup = AsyncMock(side_effect=RuntimeError("Qdrant unavailable"))
        coordinator = IngestionCoordinator(factory, settings, cast(Indexer, indexer))
        await coordinator.reconcile()
        async with factory() as session:
            pending = await session.get(Document, pending_id)
            deleting = await session.get(Document, deleting_id)
            assert pending is not None and pending.status == "pending"
            assert deleting is not None and deleting.status == "deleting"
        assert deleting_path.exists()
        indexer.cleanup.side_effect = None
        await coordinator.reconcile()
        async with factory() as session:
            pending = await session.get(Document, pending_id)
            assert pending is not None and pending.status == "failed"
            assert await session.get(Document, deleting_id) is None
        assert pending_path.exists() and not deleting_path.exists()
        assert not orphan.exists() and unrelated.exists()
    finally:
        await engine.dispose()
        async with admin.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await admin.dispose()


async def test_recovery_isolates_corrupt_rows(tmp_path: Path) -> None:
    """Una fila con ruta inválida no impide reconciliar el resto ni tumba el arranque."""
    settings = Settings(
        database_url=get_settings().database_url,
        api_key_hmac_secret="test-only",
        storage_dir=tmp_path,
        orphan_min_age_seconds=3600,
    )
    admin = create_engine(settings.database_url)
    schema = f"test_{uuid4().hex}"
    async with admin.begin() as connection:
        await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_async_engine(
        settings.database_url, connect_args={"server_settings": {"search_path": schema}}
    )
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        tenant_id, good_id, bad_id = uuid4(), uuid4(), uuid4()
        good_path = tmp_path / str(good_id)
        good_path.write_text("pending", encoding="utf-8")
        async with factory() as session:
            session.add(Tenant(id=tenant_id, name="recovery-isolation"))
            await session.commit()
            session.add(
                Document(
                    id=good_id,
                    tenant_id=tenant_id,
                    filename="a.txt",
                    mime_type="text/plain",
                    content_sha256=str(good_id),
                    storage_path=str(good_path),
                    status="pending",
                )
            )
            session.add(
                Document(
                    id=bad_id,
                    tenant_id=tenant_id,
                    filename="b.txt",
                    mime_type="text/plain",
                    content_sha256=str(bad_id),
                    storage_path="/etc/passwd",
                    status="deleting",
                )
            )
            await session.commit()
        await IngestionCoordinator(factory, settings).reconcile()
        async with factory() as session:
            good = await session.get(Document, good_id)
            assert good is not None and good.status == "failed"
            bad = await session.get(Document, bad_id)
            assert bad is not None and bad.status == "deleting"
    finally:
        await engine.dispose()
        async with admin.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await admin.dispose()


@pytest.fixture
async def sessions() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Sesiones sobre un esquema propio de PostgreSQL, que se borra al terminar."""
    url = get_settings().database_url
    admin = create_engine(url)
    schema = f"test_{uuid4().hex}"
    async with admin.begin() as connection:
        await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()
        async with admin.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await admin.dispose()


def recovery_settings(storage: Path) -> Settings:
    return Settings(
        database_url=get_settings().database_url,
        api_key_hmac_secret="test-only",
        storage_dir=storage,
        orphan_min_age_seconds=3600,
    )


async def add_documents(
    sessions: async_sessionmaker[AsyncSession], paths: dict[UUID, Path], status: str
) -> None:
    async with sessions() as session:
        tenant = Tenant(name="recovery")
        session.add(tenant)
        await session.commit()
        for document_id, path in paths.items():
            session.add(
                Document(
                    id=document_id,
                    tenant_id=tenant.id,
                    filename="a.txt",
                    mime_type="text/plain",
                    content_sha256=str(document_id),
                    storage_path=str(path),
                    status=status,
                )
            )
        await session.commit()


def old_file(path: Path) -> Path:
    """Fichero con más antigüedad que la mínima de un huérfano."""
    path.write_text("original", encoding="utf-8")
    old = time.time() - 7200
    os.utime(path, (old, old))
    return path


async def test_recovery_survives_several_failed_deletions(
    tmp_path: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    """Con varios borrados pendientes y Qdrant caído, el arranque sigue y no pierde ninguno."""
    ids = [uuid4() for _ in range(3)]
    await add_documents(sessions, {i: tmp_path / str(i) for i in ids}, "deleting")
    indexer = Mock(spec=Indexer)
    indexer.cleanup = AsyncMock(side_effect=RuntimeError("Qdrant unavailable"))

    await IngestionCoordinator(
        sessions, recovery_settings(tmp_path), cast(Indexer, indexer)
    ).reconcile()

    assert {call.args[1] for call in indexer.cleanup.await_args_list} == set(ids)
    async with sessions() as session:
        for document_id in ids:
            document = await session.get(Document, document_id)
            assert document is not None and document.status == "deleting"


async def test_recovery_finishes_the_deletions_after_a_failed_one(
    tmp_path: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    """Un borrado que falla no impide terminar los siguientes."""
    ids = [uuid4() for _ in range(3)]
    await add_documents(sessions, {i: old_file(tmp_path / str(i)) for i in ids}, "deleting")
    indexer = Mock(spec=Indexer)
    indexer.cleanup = AsyncMock(side_effect=[RuntimeError("Qdrant unavailable"), None, None])

    await IngestionCoordinator(
        sessions, recovery_settings(tmp_path), cast(Indexer, indexer)
    ).reconcile()

    failed = indexer.cleanup.await_args_list[0].args[1]
    async with sessions() as session:
        left = [i for i in ids if await session.get(Document, i) is not None]
    assert left == [failed]
    assert [i for i in ids if (tmp_path / str(i)).exists()] == [failed]


async def test_recovery_keeps_originals_when_the_storage_folder_moved(
    tmp_path: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    """Un original con fila en la base de datos no es un huérfano, aunque cambie la carpeta."""
    known, orphan = uuid4(), uuid4()
    await add_documents(sessions, {known: Path("/app/storage") / str(known)}, "indexed")
    original, leftover = old_file(tmp_path / str(known)), old_file(tmp_path / str(orphan))

    await IngestionCoordinator(sessions, recovery_settings(tmp_path)).reconcile()

    assert original.exists()
    assert not leftover.exists()


async def test_recovery_keeps_originals_when_the_database_is_empty(
    tmp_path: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    """Una base de datos vacía junto a originales es una restauración a medias, no basura."""
    original = old_file(tmp_path / str(uuid4()))
    unfinished_upload = old_file(tmp_path / ".upload-abc")

    await IngestionCoordinator(sessions, recovery_settings(tmp_path)).reconcile()

    assert original.exists()
    assert not unfinished_upload.exists()
