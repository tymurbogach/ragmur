"""Propiedades del troceado y los localizadores (Hypothesis, R01).

Hypothesis (biblioteca de pruebas de propiedades) genera cientos de entradas
automáticas a partir de una "estrategia" y, si alguna rompe una propiedad, la
reduce al ejemplo mínimo. Cada propiedad usa 1000 ejemplos con semilla fija
(`derandomize=True`): el resultado es reproducible.

Contrato que se comprueba (ver `chunker.py` y `ARCHITECTURE.md`):
- El tamaño (`size`) cuenta caracteres Unicode del texto normalizado.
- `chunk.text` es exactamente `text[start:end]`; los solapes se eliminan con
  los spans, no concatenando directamente.
- Los localizadores `page`/`section`/`offset` los decide el extractor; el
  troceador nunca mezcla secciones y conserva el rango de páginas.
"""

from typing import Any
from uuid import UUID

from hypothesis import example, given, settings
from hypothesis import strategies as st

from ragmur.ingestion.chunker import (
    ChunkedDocument,
    Locator,
    normalize_extraction,
    split_document,
)
from ragmur.ingestion.extractors.core import ExtractionResult, Fragment

DOC_ID = UUID(int=1)
TEN_ID = UUID(int=2)
OWNER = "owner"

CASES = settings(max_examples=1000, derandomize=True, deadline=None)

TOKENS = st.sampled_from(
    [
        "contrato",
        "plazo",
        "entrega",
        "adiós",
        "niño",
        "año",
        "pingüino",
        "Zürich",
        "naïve",
        "中文字符",
        "日本語",
        "😀",
        "📄",
        "é",  # e + U+0301 (combining acute), no precompuesta
        "x" * 300,
        "```",
        "##",
        "-",
        "*",
        "1.",
        "2)",
        "[1]",
        "Dr.",
        "Sra.",
    ]
)
SEPARATORS = st.sampled_from(
    [" ", "\n", "\n\n", "\r\n", "\r", "\t", "   ", " \n ", "\u00a0", ".\n", "! ", "? ", "  \t  "]
)
SECTION_TITLES = st.sampled_from(["Título", "Intro", "Notas", "上限"])

SIZES = st.integers(1, 120).flatmap(lambda size: st.tuples(st.just(size), st.integers(0, size - 1)))


@st.composite
def raw_texts(draw: Any) -> str:
    """Texto con acentos, ñ, CJK, emoji, CRLF, tabuladores y palabras largas."""
    count: int = draw(st.integers(0, 25))
    if count == 0:
        blank: str = draw(st.sampled_from(["", " ", "\n", "  \n  ", "\t", "\r\n"]))
        return blank
    words: list[str] = draw(st.lists(TOKENS, min_size=count, max_size=count))
    seps: list[str] = draw(st.lists(SEPARATORS, min_size=count - 1, max_size=count - 1))
    return "".join(word + sep for word, sep in zip(words, seps, strict=False)) + words[-1]


@st.composite
def page_inputs(draw: Any) -> tuple[ExtractionResult, list[int]]:
    count: int = draw(st.integers(1, 4))
    texts: list[str] = draw(st.lists(raw_texts(), min_size=count, max_size=count))
    pages: list[int] = draw(
        st.lists(st.integers(1, 20), min_size=count, max_size=count, unique=True).map(sorted)
    )
    fragments = [
        Fragment(text, {"type": "page", "start": page, "end": page})
        for text, page in zip(texts, pages, strict=True)
    ]
    return ExtractionResult(fragments), pages


@st.composite
def section_inputs(draw: Any) -> tuple[ExtractionResult, list[str]]:
    count: int = draw(st.integers(1, 4))
    texts: list[str] = draw(st.lists(raw_texts(), min_size=count, max_size=count))
    titles: list[str] = draw(st.lists(SECTION_TITLES, min_size=count, max_size=count))
    fragments = [
        Fragment(
            text,
            {"type": "section", "value": title, "path": [title], "ordinal": index + 1},
        )
        for index, (text, title) in enumerate(zip(texts, titles, strict=True))
    ]
    return ExtractionResult(fragments), titles


@st.composite
def offset_inputs(draw: Any) -> ExtractionResult:
    count: int = draw(st.integers(0, 3))
    texts: list[str] = draw(st.lists(raw_texts(), min_size=count, max_size=count))
    return ExtractionResult(
        [Fragment(text, {"type": "offset", "start": 0, "end": len(text)}) for text in texts]
    )


@st.composite
def mixed_inputs(draw: Any) -> tuple[ExtractionResult, list[int]]:
    """Mezcla de tipos; las páginas siempre crecen (contrato de los extractores)."""
    count: int = draw(st.integers(1, 4))
    texts: list[str] = draw(st.lists(raw_texts(), min_size=count, max_size=count))
    drawn_pages: list[int] = draw(
        st.lists(st.integers(1, 20), min_size=count, max_size=count, unique=True)
    )
    pages = sorted(drawn_pages)
    fragments: list[Fragment] = []
    known_pages: list[int] = []
    section_number = 0
    for index, text in enumerate(texts):
        kind: str = draw(st.sampled_from(["page", "section", "offset"]))
        locator: Locator
        if kind == "page":
            locator = {"type": "page", "start": pages[index], "end": pages[index]}
            known_pages.append(pages[index])
        elif kind == "section":
            section_number += 1
            title: str = draw(SECTION_TITLES)
            locator = {
                "type": "section",
                "value": title,
                "path": [title],
                "ordinal": section_number,
            }
        else:
            locator = {"type": "offset", "start": 0, "end": len(text)}
        fragments.append(Fragment(text, locator))
    return ExtractionResult(fragments), known_pages


ANY_INPUT = st.one_of(
    page_inputs().map(lambda pair: pair[0]),
    section_inputs().map(lambda pair: pair[0]),
    offset_inputs(),
    mixed_inputs().map(lambda pair: pair[0]),
)


def check_reconstruction(doc: ChunkedDocument) -> None:
    """Los chunks, sin el solape, reconstruyen el texto y lo cubren entero."""
    position = 0
    output = ""
    for chunk in doc.chunks:
        assert chunk.start <= position, f"hueco antes del chunk {chunk.ordinal}"
        assert position < chunk.end, f"chunk {chunk.ordinal} vacío en la reconstrucción"
        output += chunk.text[position - chunk.start :]
        position = chunk.end
    assert output == doc.text
    covered = [False] * len(doc.text)
    for chunk in doc.chunks:
        for index in range(chunk.start, chunk.end):
            covered[index] = True
    assert all(covered), "hay caracteres fuera de todo chunk"


@CASES
@given(inputs=page_inputs(), params=SIZES)
def test_page_chunks_cover_text(
    inputs: tuple[ExtractionResult, list[int]], params: tuple[int, int]
) -> None:
    result, _ = inputs
    size, overlap = params
    check_reconstruction(split_document(result, DOC_ID, TEN_ID, OWNER, size=size, overlap=overlap))


@CASES
@given(inputs=section_inputs(), params=SIZES)
def test_section_chunks_cover_text(
    inputs: tuple[ExtractionResult, list[str]], params: tuple[int, int]
) -> None:
    result, _ = inputs
    size, overlap = params
    check_reconstruction(split_document(result, DOC_ID, TEN_ID, OWNER, size=size, overlap=overlap))


@CASES
@given(result=offset_inputs(), params=SIZES)
def test_offset_chunks_cover_text(result: ExtractionResult, params: tuple[int, int]) -> None:
    size, overlap = params
    check_reconstruction(split_document(result, DOC_ID, TEN_ID, OWNER, size=size, overlap=overlap))


@CASES
@given(inputs=mixed_inputs(), params=SIZES)
def test_mixed_chunks_cover_text(
    inputs: tuple[ExtractionResult, list[int]], params: tuple[int, int]
) -> None:
    result, _ = inputs
    size, overlap = params
    check_reconstruction(split_document(result, DOC_ID, TEN_ID, OWNER, size=size, overlap=overlap))


@CASES
@given(result=ANY_INPUT, params=SIZES)
def test_offsets_shape_and_size(result: ExtractionResult, params: tuple[int, int]) -> None:
    """Spans válidos, texto exacto, sin vacíos y sin pasar el tamaño (en caracteres)."""
    size, overlap = params
    doc = split_document(result, DOC_ID, TEN_ID, OWNER, size=size, overlap=overlap)
    assert [chunk.ordinal for chunk in doc.chunks] == list(range(len(doc.chunks)))
    assert len({chunk.id for chunk in doc.chunks}) == len(doc.chunks)
    for chunk in doc.chunks:
        assert 0 <= chunk.start < chunk.end <= len(doc.text)
        assert chunk.text == doc.text[chunk.start : chunk.end]
        assert chunk.text, "chunk vacío"
        assert len(chunk.text) <= size, f"chunk de {len(chunk.text)} > size {size}"
        assert chunk.document_id == DOC_ID
        assert chunk.tenant_id == TEN_ID
        assert chunk.owner_id == OWNER


@CASES
@given(result=ANY_INPUT, params=SIZES)
def test_split_is_deterministic(result: ExtractionResult, params: tuple[int, int]) -> None:
    """Dos llamadas con la misma entrada devuelven lo mismo (salvo el id aleatorio)."""
    size, overlap = params
    first = split_document(result, DOC_ID, TEN_ID, OWNER, size=size, overlap=overlap)
    second = split_document(result, DOC_ID, TEN_ID, OWNER, size=size, overlap=overlap)
    assert first.text == second.text
    assert len(first.chunks) == len(second.chunks)
    for left, right in zip(first.chunks, second.chunks, strict=True):
        assert left.text == right.text
        assert (left.start, left.end) == (right.start, right.end)
        assert left.locator == right.locator
        assert (left.ordinal, left.document_id, left.tenant_id, left.owner_id) == (
            right.ordinal,
            right.document_id,
            right.tenant_id,
            right.owner_id,
        )


@CASES
@example(
    inputs=(
        ExtractionResult([Fragment("", {"type": "page", "start": 1, "end": 1})]),
        [1],
    ),
    params=(1, 0),
)
@given(inputs=page_inputs(), params=SIZES)
def test_page_locator_ranges(
    inputs: tuple[ExtractionResult, list[int]], params: tuple[int, int]
) -> None:
    """El rango de páginas es el de los segmentos que el chunk pisa, en orden."""
    result, pages = inputs
    size, overlap = params
    doc = split_document(result, DOC_ID, TEN_ID, OWNER, size=size, overlap=overlap)
    _, segments = normalize_extraction(result)
    if not segments:
        # Todos los fragmentos estaban vacíos: no hay texto ni chunks que localizar.
        assert doc.text == ""
        assert doc.chunks == []
        return
    for chunk in doc.chunks:
        overlapped = [
            segment
            for segment in segments
            if segment.start < chunk.end and chunk.start < segment.end
        ]
        assert overlapped, "todo chunk pisa al menos un segmento"
        assert chunk.locator["type"] == "page"
        assert chunk.locator["start"] == overlapped[0].locator["start"]
        assert chunk.locator["end"] == overlapped[-1].locator["end"]
        assert chunk.locator["start"] in pages
        assert chunk.locator["end"] in pages
        assert chunk.locator["start"] <= chunk.locator["end"]


@CASES
@given(inputs=section_inputs(), params=SIZES)
def test_section_locators_stay_inside_section(
    inputs: tuple[ExtractionResult, list[str]], params: tuple[int, int]
) -> None:
    """Ningún chunk cruza una frontera de sección y conserva su localizador."""
    result, _ = inputs
    size, overlap = params
    doc = split_document(result, DOC_ID, TEN_ID, OWNER, size=size, overlap=overlap)
    _, segments = normalize_extraction(result)
    for chunk in doc.chunks:
        assert chunk.locator.get("type") == "section"
        hosts = [
            segment
            for segment in segments
            if segment.start <= chunk.start and chunk.end <= segment.end
        ]
        assert len(hosts) == 1, "el chunk vive dentro de una sola sección"
        assert chunk.locator == hosts[0].locator


@CASES
@given(result=offset_inputs(), params=SIZES)
def test_offset_locators_match_spans(result: ExtractionResult, params: tuple[int, int]) -> None:
    size, overlap = params
    doc = split_document(result, DOC_ID, TEN_ID, OWNER, size=size, overlap=overlap)
    for chunk in doc.chunks:
        assert chunk.locator == {"type": "offset", "start": chunk.start, "end": chunk.end}


@CASES
@given(inputs=mixed_inputs(), params=SIZES)
def test_mixed_locator_types_follow_origin(
    inputs: tuple[ExtractionResult, list[int]], params: tuple[int, int]
) -> None:
    """Con tipos mezclados, el localizador lo manda el primer segmento pisado."""
    result, pages = inputs
    size, overlap = params
    doc = split_document(result, DOC_ID, TEN_ID, OWNER, size=size, overlap=overlap)
    _, segments = normalize_extraction(result)
    for chunk in doc.chunks:
        overlapped = [
            segment
            for segment in segments
            if segment.start < chunk.end and chunk.start < segment.end
        ]
        assert overlapped
        origin = overlapped[0].locator
        assert chunk.locator["type"] == origin["type"]
        if origin.get("type") == "page":
            assert chunk.locator["start"] == origin["start"]
            assert chunk.locator["end"] == overlapped[-1].locator["end"]
            assert chunk.locator["start"] in pages
            assert chunk.locator["end"] in pages
        elif origin.get("type") == "section":
            assert chunk.locator == origin
        else:
            assert chunk.locator == {
                "type": "offset",
                "start": chunk.start,
                "end": chunk.end,
            }


def test_empty_extraction_has_no_chunks() -> None:
    doc = split_document(ExtractionResult([]), DOC_ID, TEN_ID, OWNER, size=4, overlap=0)
    assert doc.text == ""
    assert doc.chunks == []
