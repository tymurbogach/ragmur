"""Muestra S02: coincidencia de pasajes con páginas y PDF generados."""

from pathlib import Path

from eval.external import es_pdf_sample as sample


def test_normalize_words_drops_accents_and_punctuation() -> None:
    assert sample.normalize_words("¿Qué DICE el Artículo 3?") == [
        "que",
        "dice",
        "el",
        "articulo",
        "3",
    ]


def test_evidence_pages_finds_the_page_with_the_passage() -> None:
    pages = [
        "Introducción general sin relación alguna con el asunto tratado en este texto.",
        "El plazo para reclamar el retraso de un vuelo en la Unión Europea es de cinco años.",
    ]
    passage = "plazo para reclamar el retraso de un vuelo en la Unión Europea"
    assert sample.evidence_pages(pages, passage) == [2]
    assert (
        sample.evidence_pages(pages, "texto completamente distinto sobre otro tema muy lejano")
        == []
    )


def test_locate_cases_drops_cases_without_evidence() -> None:
    pages = {"docA": ["La tasa de aeropuerto se paga en el momento de la reserva del billete."]}
    keep = sample.EsCase("c1", "ragquas", "¿Cuándo se paga la tasa?", "x")
    keep.docs.append(
        sample.GoldDoc("docA", ("tasa de aeropuerto se paga en el momento de la reserva",))
    )
    lose = sample.EsCase("c2", "ragquas", "¿Otra cosa?", "y")
    lose.docs.append(
        sample.GoldDoc("docA", ("nada que ver con el contenido del documento anterior aquí",))
    )
    rows, stats = sample.locate_cases([keep, lose], pages, "ragquas")
    assert [row["id"] for row in rows] == ["c1"]
    assert rows[0]["gt_pages"] == ["ragquas/docA/docA_page_0001"]
    assert stats["cases_dropped"] == 1


def test_render_pdf_then_extract_roundtrip(tmp_path: Path) -> None:
    target = tmp_path / "doc.pdf"
    sample.render_pdf(
        "Título", "Primer párrafo con acentos: ñandú, camión.\n\nSegundo párrafo.", target
    )
    text = " ".join(sample.pdf_page_texts(target))
    assert "ñandú" in text and "Segundo" in text
