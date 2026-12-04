"""Etapa resilience R09a: puntuación y piezas puras con dobles, sin red ni Skynet.

El run real contra la API desechable lo hace la etapa `resilience` del runner
sobre Skynet. Aquí se prueba lo mismo en pequeño: el PDF en blanco es un PDF
válido sin texto (el extractor lo declara no admitido, nunca 500), la tabla de
veredictos puntúa 500, huérfanos y fugas como duro, y el informe versionable
se escribe con una fila por escenario.
"""

from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from eval.phase1.runner import STAGE_TIMEOUTS, STAGES

from eval.phase1 import coherence as coherence_mod
from eval.phase1 import resilience, stages


def _row(name: str, verdict: str) -> dict[str, Any]:
    """Una fila mínima de escenario con su veredicto."""
    return {
        "name": name,
        "expected": "algo documentado",
        "observed": "lo que se vio",
        "verdict": verdict,
    }


def test_registro_en_runner() -> None:
    """La etapa existe con su plazo de 5.400 s."""
    assert "resilience" in STAGES
    assert STAGE_TIMEOUTS["resilience"] == 5400.0
    assert stages.RESILIENCE_TIMEOUT_FALLBACK == 5400.0


def test_pdf_en_blanco_es_pdf_valido_sin_texto(tmp_path: Path) -> None:
    """El PDF en blanco abre como PDF y no trae ninguna letra legible."""
    data = resilience.build_blank_pdf()
    assert data.startswith(b"%PDF-")
    target = tmp_path / "blanco.pdf"
    target.write_bytes(data)
    import pypdfium2 as pdfium  # type: ignore[import-untyped]

    document = pdfium.PdfDocument(target)
    try:
        assert len(document) == 1
        page = document[0]
        try:
            text = page.get_textpage().get_text_range()
        finally:
            page.close()
    finally:
        document.close()
    assert text.strip() == ""


def test_pdf_en_blanco_es_unsupported_con_motivo(tmp_path: Path) -> None:
    """El extractor declara el blanco como no admitido, sin excepción bruta."""
    from ragmur.ingestion.extractors.core import UnsupportedDocumentError, extract_pdf

    target = tmp_path / "blanco.pdf"
    target.write_bytes(resilience.build_blank_pdf())
    with pytest.raises(UnsupportedDocumentError):
        extract_pdf(target, max_chars=1_000_000, max_pages=500, min_chars=10)


def test_txt_marcado_no_esta_vacio() -> None:
    """El TXT de prueba trae su marcador para aislar por contenido."""
    filename, data, mime = resilience.build_txt("marcador-r09a")
    assert filename.endswith(".txt") and mime == "text/plain"
    assert "marcador-r09a" in data.decode("utf-8")


def test_resumen_en_verde_sin_fallas() -> None:
    """Todos los escenarios en pass y sin fugas dan passed."""
    state, _, summary = resilience.summarize([_row("a", "pass"), _row("b", "pass")], [], True, 1.0)
    assert state == "passed"
    assert summary["n_pass"] == 2 and summary["n_fail"] == 0


def test_fallo_de_escenario_es_duro() -> None:
    """Un escenario en fail tumba la etapa aunque el resto pase."""
    state, reason, summary = resilience.summarize(
        [_row("a", "pass"), _row("b", "fail")], [], True, 1.0
    )
    assert state == "hard_failed" and summary["n_fail"] == 1
    assert "b" in reason


def test_fuga_de_aislamiento_es_dura() -> None:
    """Una fuga entre tenants es fallo duro aunque todo lo demás pase."""
    state, _, _ = resilience.summarize([_row("a", "pass")], ["doc-ajeno"], True, 1.0)
    assert state == "hard_failed"


def test_despliegue_tocado_es_duro() -> None:
    """Tocar `ragmur_deploy*` durante la etapa es fallo duro."""
    state, _, _ = resilience.summarize([_row("a", "pass")], [], False, 1.0)
    assert state == "hard_failed"


def test_sin_escenarios_es_infra() -> None:
    """Un resumen vacío no puede dar verde."""
    assert resilience.summarize([], [], True, 1.0)[0] == "infra_error"


def test_coherence_counts_sano_da_ok() -> None:
    """Documentos indexados con sus puntos: 0 huérfanos y ok."""
    tenant = "11111111-1111-1111-1111-111111111111"
    doc1 = "22222222-2222-2222-2222-222222222222"
    doc2 = "33333333-3333-3333-3333-333333333333"
    docs = [
        resilience.DocSeed(key="k", label="d1", document_id=doc1, owner="o", status="indexed"),
        resilience.DocSeed(key="k", label="d2", document_id=doc2, owner="o", status="indexed"),
    ]
    fetched = {
        "d1": [{"id": "p-1", "tenant": tenant, "document_id": doc1}],
        "d2": [{"id": "p-2", "tenant": tenant, "document_id": doc2}],
    }
    from uuid import UUID

    assert resilience.coherence_counts(docs, UUID(tenant), fetched)["ok"] is True


def test_coherence_counts_detecta_huerfano() -> None:
    """Un indexed sin puntos se refleja en los conteos."""
    tenant = "11111111-1111-1111-1111-111111111111"
    doc1 = "22222222-2222-2222-2222-222222222222"
    docs = [
        resilience.DocSeed(key="k", label="d1", document_id=doc1, owner="o", status="indexed"),
    ]
    from uuid import UUID

    outcome = resilience.coherence_counts(docs, UUID(tenant), {"d1": []})
    assert outcome["ok"] is False
    assert outcome["counts"]["orphan_documents"] == 1


def test_transitorio_detecta_parpadeo_ssh() -> None:
    """El reintento solo cubre el enlace, no un error de Docker."""
    assert resilience._transient("Connection timed out during banner exchange") is True
    assert resilience._transient("orden remota fallida: no hay contenedor") is False


def test_observado_detecta_500_y_cuelgue() -> None:
    """Un 500 se marca y una excepción es un cuelgue, no un código."""

    class _Resp:
        status = 503

    call = resilience._timed_call(lambda: _Resp())
    assert call.status == 503 and call.saw_500 is False and call.hung is False

    def _falla() -> None:
        raise TimeoutError("plazo agotado")

    hung = resilience._timed_call(_falla)
    assert hung.hung is True and hung.status is None


def test_etapa_sin_skynet_es_infra(tmp_path: Path) -> None:
    """Sin host no hay servicio aislado: infra, sin red."""
    resultado = stages.run_resilience(tmp_path, None, timeout=10.0)
    assert resultado["state"] == "infra_error"
    assert (tmp_path / "resilience.json").is_file()


def test_run_escribe_resultados_con_dobles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Con dobles, el run escribe resilience.json y los resultados versionables."""
    summary: dict[str, Any] = {
        "scenarios": [_row("a", "pass")],
        "n_pass": 1,
        "n_fail": 0,
        "leaks": [],
        "deploy_equal": True,
        "elapsed_s": 1.0,
    }
    monkeypatch.setattr(
        resilience,
        "run_remote",
        Mock(return_value={"scenarios": [], "state": "passed", "reason": "ok", "summary": summary}),
    )
    monkeypatch.setattr(resilience, "REPO_ROOT", tmp_path)
    resultado = resilience.run(tmp_path, "skynet-ts", timeout=10.0)
    assert resultado["state"] == "passed"
    assert (tmp_path / "resilience.json").is_file()
    assert (tmp_path / "eval" / "results" / f"resilience-{resilience.RESILIENCE_DATE}.md").is_file()
    assert (
        tmp_path / "eval" / "results" / f"resilience-{resilience.RESILIENCE_DATE}.json"
    ).is_file()


def test_sin_imports_de_llm() -> None:
    """La etapa no importa LLM ni cargadores de conjuntos."""
    source = (Path(__file__).resolve().parents[3] / "eval" / "phase1" / "resilience.py").read_text(
        encoding="utf-8"
    )
    for marker in ("litellm", "openai", "load_dataset", "snapshot_download"):
        assert marker not in source, f"resilience.py menciona {marker}"


def test_sin_qdrant_client_fuera_de_store() -> None:
    """Todo acceso a Qdrant pasa por `retrieval/store.py`, también en la etapa."""
    source = (Path(__file__).resolve().parents[3] / "eval" / "phase1" / "resilience.py").read_text(
        encoding="utf-8"
    )
    assert "qdrant_client" not in source
    assert coherence_mod.__name__ == "eval.phase1.coherence"
