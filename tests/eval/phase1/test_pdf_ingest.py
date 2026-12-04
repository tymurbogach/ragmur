"""Etapa pdf_ingest R05a: comprobacion pura con dobles, sin red ni Skynet.

El run real contra la API desechable lo hace la etapa `pdf_ingest` del
runner sobre Skynet. Aqui se prueba lo mismo en pequeno: la regla de fallo
sobre respuestas falsas (pasa, 500, localizador malo, duplicado, hash
distinto y motivo ausente).
"""

from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from eval.phase1.runner import STAGE_TIMEOUTS, STAGES

from eval.phase1 import pdf_ingest, stages


def _manifest() -> pdf_ingest.ManifestPdf:
    """Un PDF de mentira con 10 paginas y 8.000 caracteres de referencia."""
    return pdf_ingest.ManifestPdf(
        document_id="doc-1",
        title="Guia",
        pages=10,
        sha256="abc123",
        extracted_chars=8000,
    )


def _base_obs() -> pdf_ingest.PdfObservation:
    """Una observacion que pasa: indexada, con motivo y sin defectos."""
    manifest = _manifest()
    texts = ["La Union Europea publica guias claras. " * 20 for _ in range(5)]
    locators = [{"type": "page", "start": i + 1, "end": i + 1} for i in range(5)]
    return pdf_ingest.PdfObservation(
        manifest=manifest,
        upload_status=202,
        upload_document_id="server-1",
        upload_duplicate=False,
        detail_status="indexed",
        page_count=10,
        chunk_count=5,
        error=None,
        diagnostic="1 paginas contienen poco o ningun texto",
        locators=locators,
        texts=texts,
        seconds=1.2,
        local_sha_ok=True,
        reupload_status=200,
        reupload_document_id="server-1",
        reupload_duplicate=True,
        saw_500=False,
        stored_sha=None,
    )


def test_registro_en_runner() -> None:
    """La etapa existe con su plazo de 3.600 s."""
    assert "pdf_ingest" in STAGES
    assert STAGE_TIMEOUTS["pdf_ingest"] == 3600.0
    assert stages.PDF_INGEST_TIMEOUT_FALLBACK == 3600.0


def test_caso_que_pasa_da_ready() -> None:
    """La observacion sana termina lista."""
    verdict = pdf_ingest.check_pdf(_base_obs())
    assert verdict.verdict == "ready"
    assert verdict.reasons == []


def test_500_es_fallo() -> None:
    """Cualquier 500 marca el PDF como fallo."""
    obs = _base_obs()
    obs.saw_500 = True
    verdict = pdf_ingest.check_pdf(obs)
    assert verdict.verdict == "fail"
    assert any("500" in reason for reason in verdict.reasons)


def test_localizador_malo_es_fallo() -> None:
    """Una pagina fuera de 1..pages es fallo."""
    obs = _base_obs()
    obs.locators = [{"type": "page", "start": 11, "end": 11}]
    verdict = pdf_ingest.check_pdf(obs)
    assert verdict.verdict == "fail"
    assert any("pagina" in reason for reason in verdict.reasons)


def test_localizador_sin_tipo_es_fallo() -> None:
    """Un localizador que no es de pagina es fallo."""
    assert pdf_ingest.locator_error({"type": "offset", "start": 0, "end": 5}, 10) is not None
    assert pdf_ingest.locator_error({"type": "page", "start": 1, "end": 10}, 10) is None
    assert pdf_ingest.locator_error("page", 10) is not None


def test_duplicado_que_cambia_de_id_es_fallo() -> None:
    """Reingestar debe devolver el mismo id con duplicate true."""
    obs = _base_obs()
    obs.reupload_status = 202
    obs.reupload_document_id = "server-otro"
    obs.reupload_duplicate = False
    verdict = pdf_ingest.check_pdf(obs)
    assert verdict.verdict == "fail"
    assert any("reingesta" in reason for reason in verdict.reasons)


def test_hash_distinto_es_fallo() -> None:
    """El hash local distinto del manifiesto es fallo."""
    obs = _base_obs()
    obs.local_sha_ok = False
    verdict = pdf_ingest.check_pdf(obs)
    assert verdict.verdict == "fail"


def test_hash_guardado_distinto_es_fallo() -> None:
    """Si la API expusiera el hash y difiere, es fallo."""
    obs = _base_obs()
    obs.stored_sha = "otro-hash"
    verdict = pdf_ingest.check_pdf(obs)
    assert verdict.verdict == "fail"


def test_unsupported_sin_motivo_es_fallo() -> None:
    """Un unsupported sin error ni diagnostic es fallo."""
    obs = _base_obs()
    obs.detail_status = "unsupported"
    obs.error = None
    obs.diagnostic = None
    obs.texts = []
    obs.locators = []
    verdict = pdf_ingest.check_pdf(obs)
    assert verdict.verdict == "fail"


def test_unsupported_con_motivo_pasa() -> None:
    """Un unsupported con motivo estable es limite aceptado."""
    obs = _base_obs()
    obs.detail_status = "unsupported"
    obs.error = "El PDF no contiene suficiente texto extraible"
    obs.diagnostic = None
    obs.texts = []
    obs.locators = []
    obs.page_count = None
    obs.chunk_count = 0
    verdict = pdf_ingest.check_pdf(obs)
    assert verdict.verdict == "unsupported"


def test_mojibake_y_controles_son_fallo() -> None:
    """Texto roto o con controles excesivos es fallo."""
    assert pdf_ingest.has_mojibake("guÃ© rota") is True
    assert pdf_ingest.has_mojibake("guia limpia") is False
    assert pdf_ingest.control_ratio("hola") == 0.0
    assert pdf_ingest.control_ratio("a\x00\x01\x02") > pdf_ingest.CONTROL_RATIO_MAX
    obs = _base_obs()
    obs.texts = ["texto con � roto"]
    verdict = pdf_ingest.check_pdf(obs)
    assert verdict.verdict == "fail"


def test_adorno_con_pocos_reemplazos_pasa_7eee7159() -> None:
    """Regresion 7eee7159: «¡B����M!» aislado no es mojibake de verdad."""
    largo = "La Union Europea publica guias claras. " * 20
    assert largo.count("�") == 0
    adorno = largo + " ¡B����M!"
    assert adorno.count("�") == 4
    assert pdf_ingest.replacement_ratio(adorno) <= pdf_ingest.CONTROL_RATIO_MAX
    assert pdf_ingest.has_mojibake(adorno) is False
    obs = _base_obs()
    obs.texts = [adorno for _ in obs.texts]
    verdict = pdf_ingest.check_pdf(obs)
    assert verdict.verdict == "ready"
    muchos = "�" * 20 + "x" * 100
    assert pdf_ingest.has_mojibake(muchos) is True
    obs.texts = [muchos for _ in obs.texts]
    assert pdf_ingest.check_pdf(obs).verdict == "fail"


def _chunk_con(base: str, extra: str, veces: int) -> str:
    """Un chunk largo (~800) con `veces` copias de `extra` al final."""
    return base + extra * veces


def test_formato_legitimo_no_cuenta_como_control() -> None:
    """Salto de pagina, vinetas privadas e invisibles no son controles."""
    base = "El informe anual trae cifras claras. " * 20
    assert len(base) > 700
    legit = ["\x0c", "\u00ad", "\u200b", "\u200c", "\u200d", "\ufeff"]
    for extra in legit:
        assert pdf_ingest.counts_as_control(extra) is False
    assert pdf_ingest.counts_as_control("\uf0b7") is False
    assert pdf_ingest.counts_as_control("\ue09e") is False
    for extra in ["\x0c", "\uf0b7 ", "\u00ad", "\u200b"]:
        assert pdf_ingest.control_ratio(_chunk_con(base, extra, 12)) == 0.0
    obs = _base_obs()
    obs.texts = [_chunk_con(base, "\uf0b7 ", 12) for _ in obs.texts]
    assert pdf_ingest.check_pdf(obs).verdict == "ready"
    obs.texts = [_chunk_con(base, "\x0c", 12) for _ in obs.texts]
    assert pdf_ingest.check_pdf(obs).verdict == "ready"


def test_circunfleja_francesa_no_es_mojibake() -> None:
    """Regresion UniDoc 0691155: la circunfleja francesa no es mojibake."""
    assert pdf_ingest.has_mojibake("AVIS SUR LE CÂBLAGE DU BOÎTIER") is False
    assert pdf_ingest.has_mojibake("guÃ© rota") is True
    assert pdf_ingest.has_mojibake("guÃ¡ rota") is True
    obs = _base_obs()
    base = "AVIS SUR LE CÂBLAGE DU BOÎTIER. " * 25
    obs.texts = [base for _ in obs.texts]
    assert pdf_ingest.check_pdf(obs).verdict == "ready"


def test_controles_reales_siguen_siendo_fallo() -> None:
    """C0, C1 y sustitutos sin mapa (U+FFFE) siguen contando."""
    base = "El informe anual trae cifras claras. " * 20
    for extra in ["\x07", "\x01", "\x00", "\u0089", "\ufffe"]:
        assert pdf_ingest.counts_as_control(extra) is True
    for extra in ["\x07", "\x01", "\u0089", "\ufffe"]:
        chunk = _chunk_con(base, extra, 12)
        assert pdf_ingest.control_ratio(chunk) > pdf_ingest.CONTROL_RATIO_MAX
        obs = _base_obs()
        obs.texts = [chunk for _ in obs.texts]
        assert pdf_ingest.check_pdf(obs).verdict == "fail"
    assert pdf_ingest.has_mojibake(_chunk_con(base, "\ufffd", 12)) is True
    obs = _base_obs()
    obs.texts = [_chunk_con(base, "\ufffd", 12) for _ in obs.texts]
    assert pdf_ingest.check_pdf(obs).verdict == "fail"


def test_texto_corto_sin_motivo_es_fallo() -> None:
    """Pocos caracteres indexados sin motivo registrado es fallo."""
    obs = _base_obs()
    obs.texts = ["corto"]
    obs.locators = [{"type": "page", "start": 1, "end": 1}]
    obs.error = None
    obs.diagnostic = None
    verdict = pdf_ingest.check_pdf(obs)
    assert verdict.verdict == "fail"


def test_texto_corto_con_motivo_pasa() -> None:
    """Pocos caracteres con aviso registrado no es fallo por esa causa."""
    manifest = pdf_ingest.ManifestPdf(
        document_id="doc-2", title="Corto", pages=2, sha256="x", extracted_chars=100
    )
    obs = pdf_ingest.PdfObservation(
        manifest=manifest,
        upload_status=202,
        upload_document_id="server-2",
        detail_status="indexed",
        page_count=2,
        chunk_count=1,
        error=None,
        diagnostic="1 paginas contienen poco o ningun texto",
        locators=[{"type": "page", "start": 1, "end": 1}],
        texts=["texto suficiente para superar el liston de esta prueba minima y clara"],
        seconds=0.5,
        local_sha_ok=True,
        reupload_status=200,
        reupload_document_id="server-2",
        reupload_duplicate=True,
    )
    verdict = pdf_ingest.check_pdf(obs)
    assert verdict.verdict == "ready"


def test_aislamiento_detecta_fugas() -> None:
    """Resultados del tenant A en la busqueda de B son fuga."""
    leaks = pdf_ingest.isolation_leaks({"id-a"}, [{"document_id": "id-a"}])
    assert leaks == ["id-a"]
    assert pdf_ingest.isolation_leaks({"id-a"}, [{"document_id": "id-b"}]) == []


def test_resumen_puntua_fallos_y_fugas() -> None:
    """Fallos y fugas son duros; lo limitado solo se cuenta aparte."""
    rows = [
        {"document_id": "a", "verdict": "ready"},
        {"document_id": "b", "verdict": "fail"},
    ]
    state, _, summary = pdf_ingest.summarize(rows, [], 0, True, 1.0)
    assert state == "hard_failed" and summary["n_fail"] == 1
    state_leak, _, _ = pdf_ingest.summarize(
        [{"document_id": "a", "verdict": "ready"}], ["x"], 0, True, 1.0
    )
    assert state_leak == "hard_failed"
    state_ok, reason_ok, _ = pdf_ingest.summarize(
        [{"document_id": "a", "verdict": "ready"}], [], 2, True, 1.0
    )
    assert state_ok == "passed" and "limitados" in reason_ok


def test_manifiesto_real_trae_24() -> None:
    """El manifiesto congelado trae los 24 PDF esperados."""
    manifest = pdf_ingest.load_manifest()
    assert len(manifest) == 24
    assert {entry.pages for entry in manifest} != set()
    assert all(len(entry.sha256) == 64 for entry in manifest)


def test_etapa_sin_skynet_es_infra(tmp_path: Path) -> None:
    """Sin host no hay servicio aislado: infra, sin red."""
    resultado = stages.run_pdf_ingest(tmp_path, None, timeout=10.0)
    assert resultado["state"] == "infra_error"
    assert (tmp_path / "pdf-ingest.json").is_file()


def test_run_escribe_resultados_con_dobles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Con dobles, el run escribe pdf-ingest.json y los resultados versionables."""
    summary: dict[str, Any] = {
        "rows": [],
        "n_ready": 0,
        "n_unsupported": 0,
        "n_fail": 0,
        "n_total": 0,
        "leaks": [],
        "limited_429_503": 0,
        "deploy_equal": True,
        "elapsed_s": 1.0,
    }
    monkeypatch.setattr(
        pdf_ingest,
        "run_remote",
        Mock(return_value={"rows": [], "state": "passed", "reason": "ok", "summary": summary}),
    )
    monkeypatch.setattr(pdf_ingest, "REPO_ROOT", tmp_path)
    resultado = pdf_ingest.run(tmp_path, "skynet-ts", timeout=10.0)
    assert resultado["state"] == "passed"
    assert (tmp_path / "pdf-ingest.json").is_file()
    assert (tmp_path / "eval" / "results" / f"pdf-ingest-{pdf_ingest.PDF_INGEST_DATE}.md").is_file()
    assert (
        tmp_path / "eval" / "results" / f"pdf-ingest-{pdf_ingest.PDF_INGEST_DATE}.json"
    ).is_file()
