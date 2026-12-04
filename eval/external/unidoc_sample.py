"""Muestra fija de PDF de UniDoc-Bench por dominio (R05b/R06).

Una muestra fija es la misma lista de PDF en cada ejecución: con la semilla
fija ``20261204`` sale siempre igual. Por dominio se toman los PDF que piden
sus 200 preguntas más PDF de relleno (distractores: PDF que ninguna pregunta
pide, para que el examen busque entre muchos) del mismo tar hasta 200 PDF por
dominio (si hay menos, se toman todos).

Las preguntas traen evidencia de un solo documento (el cargador lo exige):
``gt_image_paths`` y ``longdoc_image_paths`` apuntan al mismo documento, así
que los PDF requeridos son los documentos de los casos.

Todo lo que decide la lista es puro (sin disco): entra por argumentos y sale
determinista. Solo ``extract_sample`` toca el disco, con extracción segura
(los tar.gz son datos no confiables: solo ficheros regulares ``.pdf`` con
nombre validado, nunca enlaces ni rutas con ``..``).
"""

from __future__ import annotations

import tarfile
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Final

from eval.external.subsets import sample_distractors

if TYPE_CHECKING:
    # Solo para anotaciones: el cálculo de Skynet corre en la imagen del
    # servicio, anterior a `pyarrow`, y no puede importar `loaders` en
    # ejecución (R06b: el humo moría al importar sin dejar rastro).
    from eval.external.loaders import PdfCase

# Semilla fija del ciclo (la misma que la de los distractores de R03/R04).
UNIDOC_SEED: Final[int] = 20261204
# PDF por dominio en el examen completo (TASKS.md §2).
PDFS_PER_DOMAIN: Final[int] = 200
# Humo (smoke): un dominio con 20 PDF y sus preguntas (menos de 15 min).
SMOKE_DOMAIN: Final[str] = "finance"
SMOKE_PDFS: Final[int] = 20
# Dominios de UniDoc-Bench (uno por tar y por parquet).
UNIDOC_DOMAINS: Final[tuple[str, ...]] = (
    "commerce_manufacturing",
    "construction",
    "crm",
    "education",
    "energy",
    "finance",
    "healthcare",
    "legal",
)


def tar_name_for_domain(domain: str) -> str:
    """Nombre del tar con los PDF de un dominio (`<dominio>_pdfs.tar.gz`)."""
    if domain not in UNIDOC_DOMAINS:
        raise ValueError(f"dominio UniDoc inválido: {domain!r}")
    return f"{domain}_pdfs.tar.gz"


def is_real_pdf_member(name: str) -> bool:
    """Dice si un miembro del tar es un PDF real (no un auxiliar de macOS).

    Los tar traen por cada PDF un gemelo ``._*.pdf`` (metadatos de macOS) que
    no es un documento: se excluye. También se rechazan rutas absolutas, con
    ``..`` o sin sufijo ``.pdf``.
    """
    if not name.endswith(".pdf"):
        return False
    parts = Path(name).parts
    if name.startswith("/") or ".." in parts:
        return False
    return not any(part.startswith("._") for part in parts)


def validate_member_name(name: str) -> None:
    """Rechaza nombres peligrosos antes de extraer (recorrido o absoluto)."""
    if not name or name.startswith("/") or ".." in Path(name).parts:
        raise ValueError(f"nombre de miembro inseguro: {name!r}")


def doc_of_image(image_path: str) -> str:
    """Documento (`dominio/doc`) de una ruta de evidencia (`..._page_NNNN.png`)."""
    parts = image_path.split("/")
    if len(parts) != 4 or parts[0] != "images" or not parts[3].endswith(".png"):
        raise ValueError(f"ruta de evidencia inesperada: {image_path!r}")
    return f"{parts[1]}/{parts[2]}"


def pdfs_for_case(case: PdfCase) -> tuple[str, ...]:
    """PDF que necesita un caso: `<dominio>/<doc>.pdf` (uno por caso)."""
    return (f"{case.doc_id}.pdf",)


def required_pdfs(cases: Iterable[PdfCase]) -> list[str]:
    """PDF requeridos por unas preguntas, ordenados y sin repetir.

    La evidencia (`gt_image_paths`) y el documento largo (`longdoc_image_paths`)
    pertenecen al mismo documento de cada pregunta, así que el conjunto es el
    de los documentos de los casos.
    """
    return sorted({pdf for case in cases for pdf in pdfs_for_case(case)})


def sample_domain_pdfs(
    required: Iterable[str],
    available: Iterable[str],
    n: int = PDFS_PER_DOMAIN,
    seed: int = UNIDOC_SEED,
) -> list[str]:
    """Muestra de un dominio: requeridos más relleno hasta `n` PDF.

    Determinista para la misma semilla: los requeridos van primero (ordenados)
    y el relleno se muestrea de los disponibles no requeridos. Si hay menos de
    `n` disponibles, se toman todos (nunca falla en silencio con una lista
    corta que parezca completa: el llamador publica el tamaño real).
    """
    if n <= 0:
        raise ValueError(f"n debe ser positivo: {n}")
    wanted = sorted(set(required))
    pool = sorted(set(available))
    missing = [pdf for pdf in wanted if pdf not in pool]
    if missing:
        raise ValueError(f"{len(missing)} PDF requeridos fuera del tar: {missing[:3]}")
    if len(pool) <= n:
        return pool
    extra = sample_distractors(pool, wanted, n - len(wanted), seed)
    return [*wanted, *extra]


def sample_all_domains(
    required_by_domain: Mapping[str, list[str]],
    available_by_domain: Mapping[str, list[str]],
    n: int = PDFS_PER_DOMAIN,
    seed: int = UNIDOC_SEED,
) -> dict[str, list[str]]:
    """Muestra de cada dominio pedido (los no pedidos no salen)."""
    return {
        domain: sample_domain_pdfs(required_by_domain.get(domain, []), available, n, seed + index)
        for index, (domain, available) in enumerate(available_by_domain.items())
    }


def page_number_from_image(image_path: str) -> int:
    """Número de página (1-based) de una ruta `..._page_NNNN.png`.

    UniDoc-Bench numera desde `page_0001` y la lista larga (`longdoc`) cubre
    `1..N` con N igual al número real de páginas del PDF (medido en 4 PDF de
    `finance` con la librería del proyecto, pypdfium2): coincide con el número
    de página del extractor (`start = índice + 1`). Ver `page_id`.
    """
    tail = image_path.split("/")[-1]
    if not tail.endswith(".png") or "_page_" not in tail:
        raise ValueError(f"ruta de evidencia inesperada: {image_path!r}")
    try:
        return int(tail.split("_page_")[-1].removesuffix(".png"))
    except ValueError as exc:
        raise ValueError(f"ruta de evidencia inesperada: {image_path!r}") from exc


def page_id(doc_id: str, page: int) -> str:
    """Id de página de evidencia (`dominio/doc/doc_page_NNNN`) de un localizador.

    El localizador del extractor es `{"type": "page", "start": n, "end": n}`
    con `n` 1-based: `page_id("finance/3152577", 14)` es la página de
    `3152577_page_0014.png`.
    """
    if page < 1:
        raise ValueError(f"página inválida: {page}")
    doc = doc_id.split("/")[-1]
    return f"{doc_id}/{doc}_page_{page:04d}"


def locator_page(locator: object) -> int | None:
    """Página 1-based de un localizador del extractor; None si no es de página."""
    if not isinstance(locator, dict):
        return None
    if locator.get("type") != "page":
        return None
    start = locator.get("start")
    end = locator.get("end")
    if not isinstance(start, int) or not isinstance(end, int) or start != end or start < 1:
        return None
    return start


def page_hit(doc_id: str, page: int | None, gt_pages: frozenset[str]) -> bool:
    """Dice si un fragmento (documento y página) es evidencia de la pregunta."""
    if page is None:
        return False
    return page_id(doc_id, page) in gt_pages


def extract_sample(tar_path: Path, dest_dir: Path, wanted: Iterable[str]) -> list[Path]:
    """Extrae los PDF pedidos al subdirectorio `dest_dir`, de forma segura.

    Solo salen miembros regulares que terminan en `.pdf` con nombre validado
    (sin rutas absolutas, sin `..`, sin enlaces): los tar.gz son datos no
    confiables y nada de dentro se ejecuta nunca. Cada miembro
    `<dominio>/<doc>.pdf` se guarda como `<doc>.pdf` dentro de `dest_dir` (el
    llamador crea un subdirectorio por dominio). `dest_dir` debe ser nuevo o
    estar vacío; si no, falla cerrado. Devuelve las rutas extraídas en orden.
    """
    names = sorted(set(wanted))
    for name in names:
        validate_member_name(name)
        if not name.endswith(".pdf"):
            raise ValueError(f"solo se extraen PDF: {name!r}")
    if dest_dir.exists():
        if not dest_dir.is_dir() or any(dest_dir.iterdir()):
            raise ValueError(f"el destino debe ser un directorio nuevo y vacío: {dest_dir}")
    else:
        dest_dir.mkdir(parents=True)
    out: list[Path] = []
    with tarfile.open(tar_path, "r:gz") as archive:
        members = {member.name: member for member in archive.getmembers()}
        for name in names:
            member = members.get(name)
            if member is None or not member.isfile():
                raise ValueError(f"el tar no trae el PDF pedido: {name!r}")
            target = dest_dir / Path(name).name
            if target.exists():
                raise ValueError(f"el destino ya trae {target.name}: {dest_dir}")
            member.name = str(target.relative_to(dest_dir))
            archive.extract(member, path=dest_dir, filter="data")
            out.append(target)
    return out


__all__ = [
    "PDFS_PER_DOMAIN",
    "SMOKE_DOMAIN",
    "SMOKE_PDFS",
    "UNIDOC_DOMAINS",
    "UNIDOC_SEED",
    "doc_of_image",
    "extract_sample",
    "is_real_pdf_member",
    "locator_page",
    "page_hit",
    "page_id",
    "page_number_from_image",
    "pdfs_for_case",
    "required_pdfs",
    "sample_all_domains",
    "sample_domain_pdfs",
    "tar_name_for_domain",
    "validate_member_name",
]
