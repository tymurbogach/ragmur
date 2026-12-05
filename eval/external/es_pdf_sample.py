"""Muestra S02: PDF en español con preguntas escritas por personas.

Dos fuentes, siempre aparte en el informe:

- `ragquas`: 201 preguntas humanas de RAGQuAS (CC BY-NC-SA 4.0, solo evaluación).
  Cada página web que cita se convierte en un PDF con `reportlab`. Son PDF
  generados desde texto, no PDF de la vida real: miden ingesta y búsqueda en
  español con preguntas humanas, no la extracción de maquetas difíciles.
- `boe`: las 20 preguntas de oro (hechas a mano) del conjunto BOE RAG, sobre los
  PDF reales de boe.es. La parte `generated` la hizo un LLM y queda fuera.

La respuesta correcta sale del conjunto de datos: el pasaje (`context_i` o el
texto del trozo BOE) se busca en las páginas del PDF por coincidencia de
secuencias de palabras. Ningún LLM crea ni juzga nada.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
import urllib.request
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from eval.phase1 import nli_data

SHINGLE = 6
PAGE_MIN_OVERLAP = 0.30
FONT_CANDIDATES: tuple[str, ...] = (
    "/usr/share/fonts/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/noto/NotoSans-Regular.ttf",
)
BOLD_CANDIDATES: tuple[str, ...] = (
    "/usr/share/fonts/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/noto/NotoSans-Bold.ttf",
)
USER_AGENT = "ragmur-eval/1.0 (+evaluacion-local)"


@dataclass(frozen=True, slots=True)
class GoldDoc:
    """Un documento de evidencia de una pregunta y sus pasajes."""

    name: str
    passages: tuple[str, ...]


@dataclass(slots=True)
class EsCase:
    """Una pregunta con sus documentos de evidencia (aún sin páginas)."""

    case_id: str
    domain: str
    question: str
    answer: str
    docs: list[GoldDoc] = field(default_factory=list)

    @property
    def half(self) -> str:
        """Mitad estable de selección o confirmación, por hash del id."""
        return nli_data.half_of(self.case_id)


def normalize_words(text: str) -> list[str]:
    """Palabras en minúscula sin acentos ni puntuación, para comparar texto."""
    folded = unicodedata.normalize("NFKD", text.lower())
    folded = "".join(char for char in folded if not unicodedata.combining(char))
    return re.findall(r"[a-z0-9ñ]+", folded)


def shingles(words: list[str], size: int = SHINGLE) -> set[tuple[str, ...]]:
    """Secuencias de `size` palabras seguidas (o la única secuencia si es corto)."""
    if len(words) <= size:
        return {tuple(words)} if words else set()
    return {tuple(words[i : i + size]) for i in range(len(words) - size + 1)}


def evidence_pages(page_texts: list[str], passage: str) -> list[int]:
    """Páginas (1-based) donde aparece una parte suficiente del pasaje."""
    target = shingles(normalize_words(passage))
    if not target:
        return []
    pages: list[int] = []
    for number, text in enumerate(page_texts, start=1):
        found = shingles(normalize_words(text))
        if len(target & found) / len(target) >= PAGE_MIN_OVERLAP:
            pages.append(number)
    return pages


def doc_name_for(url: str) -> str:
    """Nombre estable de un documento a partir de su enlace."""
    return "r" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]


def ragquas_cases(root: Path) -> tuple[list[EsCase], dict[str, tuple[str, str]]]:
    """Casos de RAGQuAS y, por documento, (enlace, texto completo más largo)."""
    import pyarrow.parquet as pq  # type: ignore[import-untyped]

    table = pq.read_table(root / "ragquas" / "data" / "test-00000-of-00001.parquet").to_pylist()
    texts: dict[str, tuple[str, str]] = {}
    cases: list[EsCase] = []
    for index, row in enumerate(table):
        case = EsCase(
            case_id=f"ragquas:{index:04d}",
            domain="ragquas",
            question=str(row["question"]).strip(),
            answer=str(row["answer"]),
        )
        for number in range(1, 6):
            link = row.get(f"link_{number}")
            text = row.get(f"text_{number}")
            context = row.get(f"context_{number}")
            if not link or not text or not context:
                continue
            name = doc_name_for(str(link))
            known = texts.get(name)
            if known is None or len(str(text)) > len(known[1]):
                texts[name] = (str(link), str(text))
            case.docs.append(GoldDoc(name=name, passages=(str(context),)))
        if case.docs:
            cases.append(case)
    return cases, texts


def _register_fonts() -> tuple[str, str]:
    """Registra una fuente Unicode si existe; si no, usa Helvetica."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    regular = next((path for path in FONT_CANDIDATES if Path(path).is_file()), None)
    bold = next((path for path in BOLD_CANDIDATES if Path(path).is_file()), None)
    if regular is None:
        return "Helvetica", "Helvetica-Bold"
    pdfmetrics.registerFont(TTFont("EsRegular", regular))
    pdfmetrics.registerFont(TTFont("EsBold", bold or regular))
    return "EsRegular", "EsBold"


def render_pdf(title: str, text: str, path: Path) -> None:
    """Escribe un PDF A4 con título y párrafos (una línea en blanco separa párrafos)."""
    from xml.sax.saxutils import escape

    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    regular, bold = _register_fonts()
    head = ParagraphStyle("head", fontName=bold, fontSize=15, leading=19, spaceAfter=8)
    body = ParagraphStyle("body", fontName=regular, fontSize=10.5, leading=14, spaceAfter=6)
    story: list[Any] = [Paragraph(escape(title[:200]), head), Spacer(1, 4)]
    for block in re.split(r"\n+", text):
        block = block.strip()
        if block:
            story.append(Paragraph(escape(block), body))
    path.parent.mkdir(parents=True, exist_ok=True)
    SimpleDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
    ).build(story)


def pdf_page_texts(path: Path) -> list[str]:
    """Texto de cada página de un PDF, con el mismo extractor del servicio."""
    import pypdfium2 as pdfium  # type: ignore[import-untyped]

    document = pdfium.PdfDocument(str(path))
    try:
        return [page.get_textpage().get_text_range() for page in document]
    finally:
        document.close()


def page_id(domain: str, name: str, page: int) -> str:
    """Id de página con la misma forma que UniDoc: `dominio/doc/doc_page_NNNN`."""
    return f"{domain}/{name}/{name}_page_{page:04d}"


def locate_cases(
    cases: Iterable[EsCase], pages_by_doc: dict[str, list[str]], domain: str
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Convierte casos en filas del examen con sus páginas de evidencia.

    Un documento sin ninguna página que contenga su pasaje se descarta; una
    pregunta sin documentos con evidencia se descarta entera. Se cuentan ambos.
    """
    rows: list[dict[str, Any]] = []
    stats = {"cases_in": 0, "cases_kept": 0, "cases_dropped": 0, "docs_unmatched": 0}
    for case in cases:
        stats["cases_in"] += 1
        gt: set[str] = set()
        doc_ids: set[str] = set()
        for doc in case.docs:
            pages = pages_by_doc.get(doc.name)
            if not pages:
                stats["docs_unmatched"] += 1
                continue
            matched = {
                number for passage in doc.passages for number in evidence_pages(pages, passage)
            }
            if not matched:
                stats["docs_unmatched"] += 1
                continue
            doc_ids.add(f"{domain}/{doc.name}")
            gt.update(page_id(domain, doc.name, number) for number in matched)
        if not gt:
            stats["cases_dropped"] += 1
            continue
        stats["cases_kept"] += 1
        rows.append(
            {
                "id": case.case_id,
                "domain": domain,
                "question": case.question,
                "question_type": "human",
                "gt_pages": sorted(gt),
                "doc_id": sorted(doc_ids)[0],
                "half": case.half,
            }
        )
    return rows, stats


def fetch(url: str, dest: Path, pause: float = 1.0) -> bool:
    """Descarga un fichero con cortesía (cabecera propia y pausa); False si falla."""
    import time

    if dest.is_file() and dest.stat().st_size > 0:
        return True
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            data = response.read()
    except OSError:
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    time.sleep(pause)
    return True


def read_json(path: Path) -> Any:
    """Lee un JSON UTF-8."""
    return json.loads(path.read_text(encoding="utf-8"))


BOE_SEED = 20261205
BOE_DISTRACTORS = 81
_BOE_PDF_LINK = re.compile(r"boe/dias/\d{4}/\d{2}/\d{2}/pdfs/(BOE-[A-Z]-\d{4}-\d+)\.pdf")


def boe_cases(root: Path) -> tuple[list[EsCase], dict[str, str], list[str]]:
    """Las 20 preguntas de oro de BOE, el texto de cada trozo y todos los documentos.

    Devuelve (casos con un documento por trozo, texto por trozo, ids de documento
    del corpus). Los casos de oro son los `seed`, hechos a mano; `generated` no
    se lee nunca.
    """
    import pyarrow.parquet as pq

    corpus = pq.read_table(root / "boe_corpus" / "boe-2015-present.parquet").to_pylist()
    text_of = {str(row["chunk_id"]): str(row["text"]) for row in corpus}
    doc_ids = sorted({str(row["document_id"]) for row in corpus})
    cases: list[EsCase] = []
    seed = root / "boe_rag_evalset" / "seed_evalset.jsonl"
    for line in seed.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        case = EsCase(
            case_id=f"boe:{item['example_id']}",
            domain="boe",
            question=str(item["question"]).strip(),
            answer=str(item.get("answer", "")),
        )
        for chunk_id in item["relevant_chunk_ids"]:
            if chunk_id not in text_of:
                continue
            case.docs.append(
                GoldDoc(name=str(chunk_id).split("::")[0], passages=(text_of[chunk_id],))
            )
        if case.docs:
            cases.append(case)
    return cases, text_of, doc_ids


def boe_pdf(doc_id: str, cache: Path) -> Path | None:
    """Descarga el PDF oficial de una disposición del BOE (con caché); None si falla."""
    target = cache / f"{doc_id}.pdf"
    if target.is_file() and target.stat().st_size > 0:
        return target
    page = cache / f"{doc_id}.html"
    if not fetch(f"https://www.boe.es/diario_boe/txt.php?id={doc_id}", page):
        return None
    match = _BOE_PDF_LINK.search(page.read_text(encoding="utf-8", errors="replace"))
    if match is None or match.group(1) != doc_id:
        return None
    url = f"https://www.boe.es/{match.group(0)}"
    return target if fetch(url, target) else None
