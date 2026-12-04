"""Comprobador de coherencia R09a: casos con entradas falsas, sin red ni Skynet.

El chequeo real contra la API desechable lo hace la etapa `resilience`. Aquí
se prueba lo mismo en pequeño: cada regla con listas inventadas (huérfanos en
ambos sentidos, borrado a medias, puntos cruzados entre tenants y duplicados).
"""

from eval.phase1.coherence import ChunkPoint, DocumentRow, check_coherence


def _doc(doc_id: str, tenant: str = "tenant-a", status: str = "indexed") -> DocumentRow:
    """Una fila de mentira con tenant y estado a elegir."""
    return DocumentRow(id=doc_id, tenant=tenant, status=status)


def _chunk(point_id: str, doc_id: str, tenant: str = "tenant-a") -> ChunkPoint:
    """Un punto de mentira con su documento y su tenant."""
    return ChunkPoint(id=point_id, document_id=doc_id, tenant=tenant)


def test_todo_sano_da_ok() -> None:
    """Documentos indexados con fragmentos y sin cruces: informe vacío."""
    docs = [_doc("doc-1"), _doc("doc-2")]
    chunks = [_chunk("p-1", "doc-1"), _chunk("p-2", "doc-1"), _chunk("p-3", "doc-2")]
    report = check_coherence(docs, chunks)
    assert report.ok is True
    assert report.counts() == {
        "orphan_documents": 0,
        "orphan_chunks": 0,
        "stray_chunks": 0,
        "cross_tenant_points": 0,
        "duplicate_chunks": 0,
    }


def test_documento_indexado_sin_fragmentos_es_huerfano() -> None:
    """Un `indexed` sin puntos es un documento huérfano."""
    docs = [_doc("doc-1"), _doc("doc-vacio")]
    chunks = [_chunk("p-1", "doc-1")]
    report = check_coherence(docs, chunks)
    assert report.ok is False
    assert report.orphan_documents == ("doc-vacio",)
    assert report.orphan_chunks == ()


def test_documento_ready_tambien_cuenta_como_expuesto() -> None:
    """El alias `ready` expone igual que `indexed`: sin puntos es huérfano."""
    report = check_coherence([_doc("doc-1", status="ready")], [])
    assert report.orphan_documents == ("doc-1",)


def test_estados_no_expuestos_sin_fragmentos_no_son_huerfanos() -> None:
    """Un `failed` o `unsupported` sin puntos no debe nada: no es huérfano."""
    docs = [_doc("doc-1", status="failed"), _doc("doc-2", status="unsupported")]
    report = check_coherence(docs, [])
    assert report.orphan_documents == ()
    assert report.ok is True


def test_fragmento_sin_documento_es_huerfano() -> None:
    """Un punto cuyo documento no existe es un fragmento huérfano."""
    docs = [_doc("doc-1")]
    chunks = [_chunk("p-1", "doc-1"), _chunk("p-suelta", "doc-fantasma")]
    report = check_coherence(docs, chunks)
    assert report.orphan_chunks == ("p-suelta",)


def test_fragmento_de_borrado_a_medias_es_huerfano() -> None:
    """Un punto de un documento en `deleting` es un resto del borrado."""
    docs = [_doc("doc-1"), _doc("doc-borrando", status="deleting")]
    chunks = [_chunk("p-1", "doc-1"), _chunk("p-2", "doc-borrando")]
    report = check_coherence(docs, chunks)
    assert report.orphan_chunks == ("p-2",)
    assert report.orphan_documents == ()


def test_fragmento_de_fallido_es_resto() -> None:
    """Un punto de un `failed` es un resto a medio indexar, no un huérfano."""
    docs = [_doc("doc-1"), _doc("doc-roto", status="failed")]
    chunks = [_chunk("p-1", "doc-1"), _chunk("p-2", "doc-roto")]
    report = check_coherence(docs, chunks)
    assert report.stray_chunks == ("p-2",)
    assert report.orphan_chunks == ()


def test_fragmento_en_curso_es_resto() -> None:
    """Un punto de un `processing` aún no es visible: cuenta como resto."""
    docs = [_doc("doc-1", status="processing")]
    report = check_coherence(docs, [_chunk("p-1", "doc-1")])
    assert report.stray_chunks == ("p-1",)


def test_punto_cruzado_entre_tenants() -> None:
    """Un punto con tenant distinto al de su documento es una fuga."""
    docs = [_doc("doc-1", tenant="tenant-a")]
    chunks = [_chunk("p-1", "doc-1", tenant="tenant-b")]
    report = check_coherence(docs, chunks)
    assert report.cross_tenant_points == ("p-1",)


def test_punto_sin_documento_no_cuenta_como_cruzado() -> None:
    """Sin documento no hay con qué comparar: es huérfano, no cruzado."""
    report = check_coherence([], [_chunk("p-1", "doc-fantasma", tenant="tenant-b")])
    assert report.orphan_chunks == ("p-1",)
    assert report.cross_tenant_points == ()


def test_punto_duplicado() -> None:
    """El mismo identificador dos veces es un duplicado."""
    docs = [_doc("doc-1")]
    chunks = [_chunk("p-1", "doc-1"), _chunk("p-1", "doc-1"), _chunk("p-2", "doc-1")]
    report = check_coherence(docs, chunks)
    assert report.duplicate_chunks == ("p-1",)


def test_vacio_da_ok() -> None:
    """Sin documentos ni puntos no hay nada que reprochar."""
    assert check_coherence([], []).ok is True
