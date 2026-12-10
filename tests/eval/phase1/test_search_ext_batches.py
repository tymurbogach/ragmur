"""Lotes de subida a Qdrant acotados por número y por tamaño (R04b).

Cada documento largo (MLDR-es) produce muchos fragmentos; un solo documento
gigante tumbaba la ingesta con `JSON payload ... larger than allowed` (tope
de Qdrant: 32 MiB por petición). Aquí se prueba con puntos inventados (sin
Qdrant ni modelos) que ningún lote supera el tope de puntos ni el de bytes
estimados, que todos los puntos viajan exactamente una vez y en orden
estable, y que un documento corto (un pasaje MIRACL-es: un punto) sigue
viajando en un único lote intacto, sin cambio de comportamiento.

R04c: cada fragmento se incrusta desde SU propio texto (como `Indexer.index`),
nunca el documento entero copiado a cada fragmento. Se prueba con troceador
y modelos falsos que cada vector corresponde a su fragmento, en documentos
de varios fragmentos y de uno solo.
"""

from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

from eval.phase1.search_ext_data import uuid_for_doc
from qdrant_client.http import models as qmodels

from eval.phase1 import search_ext_compute
from ragmur.retrieval.store import VectorPoint


class _FakeSparseVec:
    """Vector disperso falso derivado del texto (para pruebas sin modelos)."""

    def __init__(self, text: str) -> None:
        self.indices = [len(text)]
        self.values = [0.1]


class _FakeDense:
    """Incrustadora densa falsa que anota con qué textos la llamaron."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def embed(self, texts: list[str], batch_size: int) -> list[list[float]]:
        self.calls.append(list(texts))
        return [[float(len(text))] * 4 for text in texts]


class _FakeSparse:
    """Incrustadora dispersa falsa que anota con qué textos la llamaron."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def embed(self, texts: list[str], batch_size: int) -> list[_FakeSparseVec]:
        self.calls.append(list(texts))
        return [_FakeSparseVec(text) for text in texts]


def _fake_settings(index_batch_size: int = 64) -> SimpleNamespace:
    """Ajustes falsos con troceado 800/120 y lote de incrustación dado."""
    return SimpleNamespace(
        chunk_size=800,
        chunk_overlap=120,
        index_batch_size=index_batch_size,
        embedding_batch_size=16,
    )


def _pipe_splitter(
    extraction: Any,
    document_id: UUID,
    tenant: UUID,
    owner: str | None,
    size: int,
    overlap: int,
) -> SimpleNamespace:
    """Troceador falso: parte el texto por `|` (sin modelos ni servicio)."""
    text = extraction.fragments[0].text
    chunks = [
        SimpleNamespace(
            id=uuid4(),
            text=part,
            ordinal=n,
            start=0,
            end=len(part),
            locator={"type": "offset", "start": 0, "end": len(part)},
        )
        for n, part in enumerate(text.split("|"))
    ]
    return SimpleNamespace(chunks=chunks)


def _items(texts: list[str]) -> list[tuple[UUID, UUID, str | None, str, str]]:
    """Envuelve textos como lote de ingesta `(id, documento, dueño, texto, doc)`."""
    return [(uuid4(), uuid4(), "o1", text, f"d{n}") for n, text in enumerate(texts)]


async def test_cada_fragmento_se_incrusta_desde_su_propio_texto() -> None:
    """Varios fragmentos: cada vector corresponde a SU fragmento, no al todo."""
    models = SimpleNamespace(dense=_FakeDense(), sparse=_FakeSparse())
    embedded = await search_ext_compute.chunk_and_embed(
        _items(["aaa|bb|ccccc"]), uuid4(), _fake_settings(), models, _pipe_splitter
    )
    assert [chunk.text for _, _, _, chunk, _, _ in embedded] == ["aaa", "bb", "ccccc"]
    assert models.dense.calls == [["aaa", "bb", "ccccc"]]
    assert models.sparse.calls == [["aaa", "bb", "ccccc"]]
    for _, _, _, chunk, dense, _ in embedded:
        assert dense == [float(len(chunk.text))] * 4


async def test_documento_de_un_fragmento_mantiene_la_misma_llamada() -> None:
    """Un fragmento (MIRACL-es): la incrustadora recibe el mismo texto único."""
    models = SimpleNamespace(dense=_FakeDense(), sparse=_FakeSparse())
    embedded = await search_ext_compute.chunk_and_embed(
        _items(["hola mundo"]), uuid4(), _fake_settings(), models, _pipe_splitter
    )
    assert len(embedded) == 1
    assert embedded[0][3].text == "hola mundo"
    assert models.dense.calls == [["hola mundo"]]
    assert models.sparse.calls == [["hola mundo"]]


async def test_lote_pequeno_incrusta_todos_los_fragmentos_en_orden() -> None:
    """Varios documentos: todos los fragmentos viajan en orden estable."""
    models = SimpleNamespace(dense=_FakeDense(), sparse=_FakeSparse())
    embedded = await search_ext_compute.chunk_and_embed(
        _items(["a|b", "c"]),
        uuid4(),
        _fake_settings(index_batch_size=64),
        models,
        _pipe_splitter,
    )
    assert [chunk.text for _, _, _, chunk, _, _ in embedded] == ["a", "b", "c"]
    assert models.dense.calls == [["a", "b", "c"]]


async def test_incrustacion_respeta_el_lote_del_indexador() -> None:
    """Con lote 2, tres fragmentos se incrustan en dos llamadas (2 + 1)."""
    models = SimpleNamespace(dense=_FakeDense(), sparse=_FakeSparse())
    embedded = await search_ext_compute.chunk_and_embed(
        _items(["a|b|c"]), uuid4(), _fake_settings(index_batch_size=2), models, _pipe_splitter
    )
    assert models.dense.calls == [["a", "b"], ["c"]]
    assert [chunk.text for _, _, _, chunk, _, _ in embedded] == ["a", "b", "c"]


async def test_lote_vacio_no_llama_a_los_modelos() -> None:
    """Sin documentos no hay troceado ni llamadas a los modelos."""
    models = SimpleNamespace(dense=_FakeDense(), sparse=_FakeSparse())
    assert (
        await search_ext_compute.chunk_and_embed(
            [], uuid4(), _fake_settings(), models, _pipe_splitter
        )
        == []
    )
    assert models.dense.calls == [] and models.sparse.calls == []


def test_vector_distinto_si_el_texto_cambia() -> None:
    """La falsa densa distingue textos: el test cazaría el vector copiado."""
    fake = _FakeDense()
    assert fake.embed(["aaa", "bb"], 16) != [fake.embed(["aaa|bb"], 16)[0]] * 2


def _fake_point(
    doc: str,
    ordinal: int,
    *,
    nd: int = 1024,
    ns: int = 50,
    text: str = "hola",
) -> VectorPoint:
    """Un punto inventado con el tamaño pedido (denso, disperso, texto)."""
    size = len(text)
    return VectorPoint(
        id=uuid4(),
        document_id=uuid_for_doc(doc),
        owner_id="o1",
        filename="miracl.txt",
        text=text,
        ordinal=ordinal,
        start=0,
        end=size,
        locator={"type": "offset", "start": 0, "end": size},
        dense=[0.01] * nd,
        sparse_indices=list(range(ns)),
        sparse_values=[0.1] * ns,
    )


def _point_json_size(point: VectorPoint) -> int:
    """El JSON real del punto, con la misma forma que envía `store`."""
    record = qmodels.PointStruct(
        id=point.id,
        vector={
            "dense": point.dense,
            "sparse": qmodels.SparseVector(
                indices=point.sparse_indices, values=point.sparse_values
            ),
        },
        payload={
            "tenant_id": str(uuid4()),
            "document_id": str(point.document_id),
            "owner_id": point.owner_id,
            "filename": point.filename,
            "text": point.text,
            "ordinal": point.ordinal,
            "start": point.start,
            "end": point.end,
            "locator": point.locator,
        },
    )
    return len(record.model_dump_json().encode("utf-8"))


def test_un_punto_viaja_en_un_lote_intacto() -> None:
    """Un pasaje corto (MIRACL-es: un punto) viaja en un único lote igual."""
    points = [_fake_point("d1", 0)]
    batches = search_ext_compute.split_points_for_upsert(points)
    assert batches == [points]


def test_vacio_no_viaja() -> None:
    """Sin puntos no hay ningún lote."""
    assert search_ext_compute.split_points_for_upsert([]) == []


def test_lotes_respetan_topes_sin_perder_ni_repetir() -> None:
    """30 puntos grandes: ningún lote pasa los topes, orden estable."""
    points = [_fake_point("d1", n, ns=20000, text="áéíñ " * 200) for n in range(30)]
    batches = search_ext_compute.split_points_for_upsert(points)
    assert len(batches) > 1
    for batch in batches:
        assert len(batch) <= search_ext_compute.UPSERT_MAX_POINTS
        total = search_ext_compute._REQUEST_OVERHEAD_BYTES + sum(
            search_ext_compute.estimate_point_bytes(point) for point in batch
        )
        assert total <= search_ext_compute.UPSERT_MAX_BYTES
    flat = [point for batch in batches for point in batch]
    assert [point.id for point in flat] == [point.id for point in points]
    assert len({point.id for point in flat}) == len(points)


def test_punto_gigante_viaja_solo() -> None:
    """Un punto solo mayor que el tope viaja solo (no se puede partir)."""
    points = [_fake_point("d1", 0, ns=400000, text="x")]
    assert search_ext_compute.estimate_point_bytes(points[0]) > search_ext_compute.UPSERT_MAX_BYTES
    assert search_ext_compute.split_points_for_upsert(points) == [points]


def test_documento_tipico_mldr_en_un_lote() -> None:
    """25 fragmentos normales siguen viajando en una sola petición."""
    points = [_fake_point("d1", n, ns=1500, text="palabra " * 160) for n in range(25)]
    assert search_ext_compute.split_points_for_upsert(points) == [points]


def test_estimacion_cubre_el_json_real() -> None:
    """La estimación siempre queda por encima del JSON que Qdrant recibe."""
    shapes = [
        (1024, 0, ""),
        (1024, 50, "hola"),
        (1024, 2000, "áéíñ " * 200),
        (1024, 8000, "áéíñ " * 200),
        (1024, 15000, "x" * 5000),
    ]
    for nd, ns, text in shapes:
        point = _fake_point("d1", 0, nd=nd, ns=ns, text=text)
        assert search_ext_compute.estimate_point_bytes(point) >= _point_json_size(point)


# M04 (Open RAGBench): con finales de sección, el documento entra por partes
# con localizador de sección y el troceador real no cruza secciones. Sin
# ellos, MIRACL-es y MLDR-es siguen con un solo texto de desplazamiento.


def _real_splitter() -> Any:
    """El troceador real del servicio (sin modelos ni Qdrant)."""
    from ragmur.ingestion.chunker import split_document

    return split_document


async def test_sin_secciones_un_solo_fragmento_de_desplazamiento() -> None:
    """Sin `sections_by_doc` el documento entra como antes: un texto, offset."""
    models = SimpleNamespace(dense=_FakeDense(), sparse=_FakeSparse())
    embedded = await search_ext_compute.chunk_and_embed(
        _items(["hola mundo"]), uuid4(), _fake_settings(), models, _real_splitter()
    )
    assert len(embedded) == 1
    chunk = embedded[0][3]
    assert chunk.text == "hola mundo"
    assert chunk.locator == {"type": "offset", "start": 0, "end": len("hola mundo")}


async def test_con_secciones_cada_fragmento_lleva_su_seccion() -> None:
    """Con finales de sección, ningún fragmento cruza secciones."""
    first = "# Uno\n" + "alfa " * 300 + "\n\n"
    second = "# Dos\n" + "beta " * 20
    text = first + second
    models = SimpleNamespace(dense=_FakeDense(), sparse=_FakeSparse())
    embedded = await search_ext_compute.chunk_and_embed(
        _items([text]),
        uuid4(),
        _fake_settings(),
        models,
        _real_splitter(),
        {"d0": [len(first), len(text)]},
    )
    ordinals = [chunk.locator["ordinal"] for _, _, _, chunk, _, _ in embedded]
    assert ordinals == sorted(ordinals) and set(ordinals) == {0, 1}
    for _, _, _, chunk, _, _ in embedded:
        assert chunk.locator["type"] == "section"
        if chunk.locator["ordinal"] == 0:
            assert "beta" not in chunk.text
        else:
            assert "alfa" not in chunk.text


async def test_secciones_de_otro_documento_no_cambian_este() -> None:
    """Un documento sin entrada en `sections_by_doc` sigue con offset."""
    models = SimpleNamespace(dense=_FakeDense(), sparse=_FakeSparse())
    embedded = await search_ext_compute.chunk_and_embed(
        _items(["texto corto"]), uuid4(), _fake_settings(), models, _real_splitter(), {"otro": [3]}
    )
    assert embedded[0][3].locator["type"] == "offset"


def test_ids_de_seccion_desde_el_localizador() -> None:
    """Los puntos se traducen a `<doc>#<n>` en orden y sin duplicados."""
    doc_uuid = str(uuid_for_doc("2401.0001v1"))
    mapping = {doc_uuid: "2401.0001v1"}

    def point(locator: Any) -> SimpleNamespace:
        return SimpleNamespace(payload={"document_id": doc_uuid, "locator": locator})

    points = [
        point(search_ext_compute.section_locator(3)),
        point(search_ext_compute.section_locator(1)),
        point(search_ext_compute.section_locator(3)),
        point({"type": "offset", "start": 0, "end": 5}),
    ]
    assert search_ext_compute._section_ids(points, mapping) == ["2401.0001v1#3", "2401.0001v1#1"]
