"""Muestra fija de PDF de UniDoc-Bench: determinista, segura y con páginas 1-based.

Todo con datos inventados (sin datos reales en Git): la semilla fija da
siempre la misma lista, el relleno completa hasta 200 y la extracción solo
acepta PDF reales con nombre validado.
"""

import tarfile
from pathlib import Path

import pytest
from eval.external.loaders import PdfCase
from eval.external.unidoc_sample import (
    SMOKE_DOMAIN,
    SMOKE_PDFS,
    UNIDOC_SEED,
    doc_of_image,
    extract_sample,
    is_real_pdf_member,
    locator_page,
    page_hit,
    page_id,
    page_number_from_image,
    pdfs_for_case,
    required_pdfs,
    sample_all_domains,
    sample_domain_pdfs,
    tar_name_for_domain,
    validate_member_name,
)

from eval.external import unidoc_sample


def _case(domain: str, doc: str, pages: tuple[int, ...]) -> PdfCase:
    gt = frozenset(page_id(f"{domain}/{doc}", page) for page in pages)
    return PdfCase(
        case_id=f"unidoc-bench:{domain}:{doc}",
        domain=domain,
        question=f"pregunta {doc}",
        answer="respuesta",
        gt_pages=gt,
        doc_id=f"{domain}/{doc}",
        question_type="comparison",
        half="selection",
        official_test=True,
        language="en",
    )


def test_semilla_fija_da_siempre_la_misma_lista() -> None:
    """La misma semilla y los mismos PDF dan la misma muestra."""
    requeridos = [f"finance/{i:07d}.pdf" for i in range(5)]
    disponibles = [f"finance/{i:07d}.pdf" for i in range(300)]
    primera = sample_domain_pdfs(requeridos, disponibles)
    segunda = sample_domain_pdfs(requeridos, disponibles)
    assert primera == segunda
    assert len(primera) == 200 and set(requeridos) <= set(primera)


def test_relleno_sale_del_mismo_dominio_y_sin_requeridos() -> None:
    """El relleno completa con PDF del tar que ninguna pregunta pide."""
    requeridos = ["finance/0000001.pdf", "finance/0000002.pdf"]
    disponibles = [f"finance/{i:07d}.pdf" for i in range(1, 251)]
    muestra = sample_domain_pdfs(requeridos, disponibles, n=10, seed=7)
    assert len(muestra) == 10
    assert muestra[:2] == sorted(requeridos)
    assert all(pdf.startswith("finance/") for pdf in muestra)
    assert len(set(muestra)) == 10


def test_con_menos_pdf_que_el_tope_se_toman_todos() -> None:
    """Si el tar trae menos de `n`, la muestra es todo lo disponible."""
    disponibles = [f"legal/{i:07d}.pdf" for i in range(1, 50)]
    assert sample_domain_pdfs(disponibles[:3], disponibles, n=200) == sorted(disponibles)


def test_requerido_fuera_del_tar_falla_cerrado() -> None:
    """Un PDF pedido que no está en el tar es fallo, no una lista corta."""
    with pytest.raises(ValueError, match="fuera del tar"):
        sample_domain_pdfs(["finance/9999999.pdf"], ["finance/0000001.pdf"], n=10)


def test_humo_un_dominio_con_20_pdf() -> None:
    """La opción de humo: 1 dominio (`finance`) con 20 PDF."""
    assert SMOKE_DOMAIN == "finance" and SMOKE_PDFS == 20
    disponibles = [f"finance/{i:07d}.pdf" for i in range(1, 101)]
    muestra = sample_domain_pdfs(disponibles[:3], disponibles, n=SMOKE_PDFS, seed=UNIDOC_SEED)
    assert len(muestra) == SMOKE_PDFS


def test_muestra_por_dominio_solo_toca_los_pedidos() -> None:
    """Los dominios no pedidos no salen en la muestra."""
    disponibles = {
        "finance": [f"finance/{i:07d}.pdf" for i in range(1, 250)],
        "legal": [f"legal/{i:07d}.pdf" for i in range(1, 250)],
    }
    requeridos = {"finance": disponibles["finance"][:3]}
    muestra = sample_all_domains(requeridos, {"finance": disponibles["finance"]}, n=20)
    assert set(muestra) == {"finance"} and len(muestra["finance"]) == 20


def test_gemelos_de_macos_no_son_pdf_reales() -> None:
    """Los `._*.pdf` (metadatos de macOS) se excluyen del sorteo."""
    assert is_real_pdf_member("finance/5323651.pdf")
    assert not is_real_pdf_member("finance/._5323651.pdf")
    assert not is_real_pdf_member("._finance/5323651.pdf")
    assert not is_real_pdf_member("/absoluto/finance/5323651.pdf")
    assert not is_real_pdf_member("finance/../otro/5323651.pdf")
    assert not is_real_pdf_member("finance/5323651.txt")


def test_nombres_peligrosos_fallan_antes_de_extraer(tmp_path: Path) -> None:
    """Rutas absolutas o con `..` fallan cerradas sin tocar el disco."""
    for nombre in ("", "/absoluto.pdf", "../fuera.pdf", "a/../../b.pdf"):
        with pytest.raises(ValueError, match="inseguro"):
            validate_member_name(nombre)


def test_extraccion_segura_solo_pdf_pedidos(tmp_path: Path) -> None:
    """Solo salen los PDF regulares pedidos; el resto del tar no se toca."""
    tar = tmp_path / "dominio_pdfs.tar.gz"
    bueno = tmp_path / "bueno.pdf"
    bueno.write_bytes(b"%PDF-1.4 fake")
    with tarfile.open(tar, "w:gz") as archive:
        archive.add(bueno, arcname="dominio/0000001.pdf")
        archive.add(bueno, arcname="dominio/0000002.pdf")
    destino = tmp_path / "salida" / "dominio"
    rutas = extract_sample(tar, destino, ["dominio/0000001.pdf"])
    assert [ruta.name for ruta in rutas] == ["0000001.pdf"]
    assert (destino / "0000001.pdf").is_file()
    assert not (destino / "0000002.pdf").exists()


def test_extraccion_rechaza_destino_no_vacio_y_pedido_ausente(tmp_path: Path) -> None:
    """Destino usado o PDF ausente: fallo cerrado."""
    tar = tmp_path / "dominio_pdfs.tar.gz"
    with tarfile.open(tar, "w:gz"):
        pass
    ocupado = tmp_path / "ocupado"
    ocupado.mkdir()
    (ocupado / "algo.txt").write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="nuevo y vacío"):
        extract_sample(tar, ocupado, ["dominio/0000001.pdf"])
    with pytest.raises(ValueError, match="no trae el PDF"):
        extract_sample(tar, tmp_path / "vacio", ["dominio/0000001.pdf"])


def test_pagina_0001_es_la_primera_del_extractor() -> None:
    """`page_0001` es la página 1 del extractor (1-based, no 0-based)."""
    assert page_number_from_image("images/finance/3152577/3152577_page_0001.png") == 1
    assert page_number_from_image("images/finance/3152577/3152577_page_0014.png") == 14
    assert page_id("finance/3152577", 14) == "finance/3152577/3152577_page_0014"
    assert page_id("finance/3152577", 1).endswith("_page_0001")
    with pytest.raises(ValueError):
        page_number_from_image("images/finance/3152577/3152577.png")
    with pytest.raises(ValueError):
        page_id("finance/3152577", 0)


def test_localizador_del_extractor_da_pagina_1_based() -> None:
    """El localizador `{"type": "page", "start": n, "end": n}` es la página n."""
    assert locator_page({"type": "page", "start": 14, "end": 14}) == 14
    assert locator_page({"type": "offset", "start": 0, "end": 10}) is None
    assert locator_page({"type": "page", "start": 2, "end": 3}) is None
    assert locator_page({"type": "page", "start": 0, "end": 0}) is None
    assert locator_page("roto") is None


def test_acierto_de_pagina_pide_documento_y_pagina() -> None:
    """El acierto a nivel de página exige el documento y la página de evidencia."""
    caso = _case("finance", "3152577", (14,))
    assert page_hit("finance/3152577", 14, caso.gt_pages)
    assert not page_hit("finance/3152577", 15, caso.gt_pages)
    assert not page_hit("finance/6002966", 14, caso.gt_pages)
    assert not page_hit("finance/3152577", None, caso.gt_pages)


def test_pdf_por_caso_y_requeridos_sin_repetir() -> None:
    """Cada caso pide un PDF y los requeridos salen ordenados sin repetir."""
    casos = [_case("finance", "3152577", (14,)), _case("finance", "3152577", (15,))]
    assert pdfs_for_case(casos[0]) == ("finance/3152577.pdf",)
    assert required_pdfs(casos) == ["finance/3152577.pdf"]
    assert doc_of_image("images/finance/3152577/3152577_page_0014.png") == "finance/3152577"


def test_tar_por_dominio_con_nombre_cerrado() -> None:
    """Solo los 8 dominios tienen tar; otro nombre falla."""
    assert tar_name_for_domain("finance") == "finance_pdfs.tar.gz"
    for dominio in unidoc_sample.UNIDOC_DOMAINS:
        assert tar_name_for_domain(dominio).endswith("_pdfs.tar.gz")
    assert len(unidoc_sample.UNIDOC_DOMAINS) == 8
    with pytest.raises(ValueError, match="inválido"):
        tar_name_for_domain("deportes")
