"""Etapa fuzz R02: contratos rápidos con dobles, sin red ni Skynet.

El fuzz real contra la API desechable lo hace la etapa `fuzz` del runner
sobre Skynet. Aquí se prueba lo mismo en pequeño: la orden de Schemathesis,
el análisis del tráfico (HAR), los fallos agregados, las sondas de
aislamiento, los reenlaces del túnel y la puntuación.
"""

import json
import subprocess
import time
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from eval.phase1.runner import STAGE_TIMEOUTS, STAGES

from eval.phase1 import fuzz, skynet, stages
from eval.phase1 import service as service_stage


def _entry(
    method: str,
    path: str,
    status: int,
    body: str = "",
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Una entrada mínima del HAR con su respuesta."""
    response_headers = [{"name": name, "value": value} for name, value in (headers or {}).items()]
    return {
        "request": {
            "method": method,
            "url": f"http://127.0.0.1:9999{path}",
            "headers": [],
        },
        "response": {
            "status": status,
            "headers": response_headers,
            "content": {"mimeType": "application/json", "text": body},
        },
    }


def test_registro_en_runner() -> None:
    """La etapa existe con su plazo de 3.600 s."""
    assert "fuzz" in STAGES
    assert STAGE_TIMEOUTS["fuzz"] == 3600.0


def test_desviaciones_conocidas() -> None:
    """F10, A5 y A8 están documentados y se cargan."""
    conocidas = fuzz.load_known()
    ids = {entry["id"] for entry in conocidas}
    assert {"F10", "A5", "A8"} <= ids
    assert fuzz.load_known(Path("/no/existe.yaml")) == []


def test_orden_con_clave_y_version_fijada(tmp_path: Path) -> None:
    """La orden usa el pin, la semilla, las fases y la cabecera de clave."""
    orden = fuzz.build_command(
        schema_file=tmp_path / "openapi.json",
        base_url="http://127.0.0.1:9999",
        key="rgm_x_secreto",
        out_dir=tmp_path,
        tag="auth",
    )
    texto = " ".join(orden)
    assert f"schemathesis@{fuzz.SCHEMATHESIS_PIN}" in texto
    assert str(fuzz.FUZZ_SEED) in texto
    assert "--phases" in orden and "examples,fuzzing" in texto
    assert fuzz.CHECKS in texto
    assert "--generation-database" in orden and "none" in texto
    assert "-H" in orden and "X-API-Key: rgm_x_secreto" in texto
    assert "--rate-limit" in orden and "auto" in texto
    assert "--max-failures" in orden and "--continue-on-failure" in orden


def test_orden_sin_clave(tmp_path: Path) -> None:
    """La pasada sin clave no envía cabecera de autenticación."""
    orden = fuzz.build_command(
        schema_file=tmp_path / "openapi.json",
        base_url="http://127.0.0.1:9999",
        key=None,
        out_dir=tmp_path,
        tag="noauth",
        max_examples=25,
        max_time=300.0,
    )
    assert "-H" not in orden
    assert "-n" in orden and "25" in orden
    env = fuzz.command_env()
    assert env["DOCKER_HOST"] == "unix:///nonexistent"


def test_normaliza_uuid_en_rutas() -> None:
    """Los ids concretos se agrupan por operación."""
    ruta = "/v1/documents/123e4567-e89b-12d3-a456-426614174000"
    assert fuzz.normalize_path(ruta) == "/v1/documents/{id}"
    assert fuzz.normalize_path("/v1/search") == "/v1/search"


def test_fuga_en_respuesta_es_alta() -> None:
    """Texto ajeno en una respuesta con clave es defecto duro."""
    cuerpo = json.dumps({"results": [{"text": "vive fuzz-x-marcador-b"}]})
    hallazgos, stats = fuzz.analyze_har_auth(
        [_entry("POST", "/v1/search", 200, cuerpo, {"content-type": "application/json"})],
        foreign_markers=["fuzz-x-marcador-b"],
    )
    assert len(hallazgos) == 1
    assert hallazgos[0]["severity"] == "alta"
    assert hallazgos[0]["verdict"] == "defecto del servicio"
    assert stats["n_requests"] == 1


def test_codigo_fuera_de_contrato_es_defecto() -> None:
    """Un 418 o un 500 con clave son defectos del servicio."""
    for codigo in (418, 500):
        hallazgos, _ = fuzz.analyze_har_auth(
            [_entry("POST", "/v1/search", codigo, "{}", {"content-type": "application/json"})],
            foreign_markers=[],
        )
        assert len(hallazgos) == 1
        assert hallazgos[0]["verdict"] == "defecto del servicio"


def test_429_sin_retry_after_es_defecto() -> None:
    """El 429 exige Retry-After; con ella no hay hallazgo."""
    hallazgos, _ = fuzz.analyze_har_auth(
        [_entry("POST", "/v1/search", 429, '{"code":"http_429","detail":"x"}')],
        foreign_markers=[],
    )
    assert len(hallazgos) == 1 and hallazgos[0]["check"] == "cuota con Retry-After"
    limpios, _ = fuzz.analyze_har_auth(
        [
            _entry(
                "POST",
                "/v1/search",
                429,
                '{"code":"http_429","detail":"x"}',
                {"retry-after": "1"},
            )
        ],
        foreign_markers=[],
    )
    assert limpios == []


def test_error_sin_codigo_estable_es_defecto() -> None:
    """Un cuerpo de error sin `code`/`detail` rompe el contrato."""
    hallazgos, _ = fuzz.analyze_har_auth(
        [_entry("GET", "/v1/documents/x", 404, '{"detail":"nope"}', {"content-type": "x-json"})],
        foreign_markers=[],
    )
    assert len(hallazgos) == 1 and hallazgos[0]["check"] == "error con código estable"


def test_duplicado_en_proceso_es_a8() -> None:
    """El 200 duplicado con estado no indexado es la desviación A8."""
    cuerpo = json.dumps({"document_id": "x", "status": "pending", "duplicate": True})
    hallazgos, _ = fuzz.analyze_har_auth(
        [_entry("POST", "/v1/documents", 200, cuerpo)], foreign_markers=[]
    )
    assert len(hallazgos) == 1
    assert hallazgos[0]["verdict"] == "límite aceptado"
    assert hallazgos[0]["known_id"] == "A8"


def test_408_en_subida_es_aceptado() -> None:
    """El 408 en la subida está documentado y no bloquea."""
    hallazgos, _ = fuzz.analyze_har_auth(
        [_entry("POST", "/v1/documents", 408, '{"code":"http_408","detail":"x"}')],
        foreign_markers=[],
    )
    assert len(hallazgos) == 1 and hallazgos[0]["verdict"] == "límite aceptado"


def test_sin_clave_solo_401() -> None:
    """Sin clave, un 2xx es defecto y un 404 en /v1/* también."""
    cuerpo_ok = '{"code":"http_401","detail":"Invalid API key"}'
    hallazgos, _ = fuzz.analyze_har_noauth(
        [_entry("POST", "/v1/search", 401, cuerpo_ok)], markers=["marcador"]
    )
    assert hallazgos == []
    mal, _ = fuzz.analyze_har_noauth(
        [_entry("POST", "/v1/search", 200, '{"results":[]}')], markers=[]
    )
    assert len(mal) == 1 and mal[0]["severity"] == "alta"
    gris, _ = fuzz.analyze_har_noauth([_entry("POST", "/v1/search", 404, "{}")], markers=[])
    assert len(gris) == 1 and gris[0]["verdict"] == "defecto del servicio"


def test_sin_clave_acepta_422_estatico() -> None:
    """Sin clave, el 422 estático de cuerpo indecodificable no es fuga."""
    estatico = '{"code":"invalid_request","detail":"Invalid request"}'
    hallazgos, _ = fuzz.analyze_har_noauth(
        [_entry("POST", "/v1/search", 422, estatico)], markers=["marcador"]
    )
    assert hallazgos == []
    con_reflejo = '{"code":"other","detail":"other"}'
    mal, _ = fuzz.analyze_har_noauth(
        [_entry("POST", "/v1/search", 422, con_reflejo)], markers=["marcador"]
    )
    assert len(mal) == 1 and mal[0]["check"] == "clave ausente"


def test_fallos_agregados_con_repro() -> None:
    """ST103/ST108 se convierten en hallazgos con la entrada mínima."""
    informe = {
        "failures": [
            {
                "type": "UndefinedStatusCode",
                "code": "ST103",
                "title": "Undocumented status code",
                "operations": ["POST /v1/search"],
            },
            {
                "type": "JsonSchemaError",
                "code": "ST108",
                "title": "Response violates schema",
                "operations": ["GET /v1/documents"],
            },
        ]
    }
    repros = [
        {
            "operation": "POST /v1/search",
            "checks": ["ST103 Undocumented status code"],
            "received": 418,
            "request": "data=b'...'",
            "response": "[418] teapot",
        }
    ]
    hallazgos = fuzz.findings_from_report(informe, repros)
    assert len(hallazgos) == 2
    primero = hallazgos[0]
    assert primero["check"] == "conformidad de código"
    assert primero["status"] == 418
    assert primero["request"] == "data=b'...'"
    assert hallazgos[1]["check"] == "esquema de respuesta"


def test_extrae_repro(tmp_path: Path) -> None:
    """El fichero pytest da operación, chequeo, recibido y petición."""
    texto = (
        "# POST /v1/documents\n"
        "# 1. Test Case ID: AbCd12\n"
        "#\n"
        "# - ST103 Undocumented status code\n"
        "#\n"
        "#     Received: 418\n"
        "#\n"
        "# [418] I'm a Teapot:\n"
        "#\n"
        '#     `{"detail":"teapot"}`\n'
        "def test_post_documents_AbCd12():\n"
        "    response = requests.request(\n"
        "        'POST',\n"
        "        'http://127.0.0.1:9999/v1/documents',\n"
        "        data=b'xyz',\n"
        "        timeout=10.0,\n"
        "    )\n"
    )
    casos = fuzz.parse_pytest_repro(Path("/no/existe.py"))
    assert casos == []
    ruta = tmp_path / "repro-muestra.py"
    ruta.write_text(texto, encoding="utf-8")
    casos = fuzz.parse_pytest_repro(ruta)
    assert len(casos) == 1
    assert casos[0]["operation"] == "POST /v1/documents"
    assert casos[0]["received"] == 418
    assert "data=b'xyz'" in casos[0]["request"]


def _cuenta_reenlace(reenlaces: list[str]) -> Any:
    """Un reenlace falso que anota cada llamada y devuelve una base nueva."""

    def falso() -> str:
        reenlaces.append("x")
        return "http://127.0.0.1:2"

    return falso


def test_sanitiza_artefactos(tmp_path: Path) -> None:
    """La clave no queda registrada en el HAR ni en el repro."""
    (tmp_path / "traffic-auth.har").write_text('{"h": "X-API-Key: CLAVE123"}', encoding="utf-8")
    (tmp_path / "repro-auth.py").write_text("headers={'X-API-Key': 'CLAVE123'}", encoding="utf-8")
    fuzz.sanitize_artifacts(tmp_path, "auth", "CLAVE123")
    assert "CLAVE123" not in (tmp_path / "traffic-auth.har").read_text(encoding="utf-8")
    assert "CLAVE123" not in (tmp_path / "repro-auth.py").read_text(encoding="utf-8")
    fuzz.sanitize_artifacts(tmp_path, "noexiste", "CLAVE123")
    fuzz.sanitize_artifacts(tmp_path, "auth", None)


class _RespuestaFalsa:
    """Respuesta mínima con estado, cabeceras y JSON programable."""

    def __init__(self, status: int, headers: dict[str, str] | None = None) -> None:
        self.status_code = status
        self.headers = headers or {}

    def json(self) -> dict[str, str]:
        """El cuerpo de error con código estable."""
        return {"code": "http_429", "detail": "Rate limit exceeded"}


class _HttpFalso:
    """Cliente HTTP falso que devuelve una serie programada."""

    def __init__(self, serie: list[_RespuestaFalsa]) -> None:
        self._serie = serie

    def __enter__(self) -> "_HttpFalso":
        return self

    def __exit__(self, *args: Any) -> None:
        """Nada que cerrar en el doble."""
        return None

    def get(self, *args: Any, **kwargs: Any) -> _RespuestaFalsa:
        """Siguiente respuesta de la serie (200 si se agota)."""
        if self._serie:
            return self._serie.pop(0)
        return _RespuestaFalsa(200)


def test_rafaga_cubre_cuota(monkeypatch: pytest.MonkeyPatch) -> None:
    """La ráfaga ve 429 con Retry-After y no cuenta hallazgos."""
    import httpx

    serie = [_RespuestaFalsa(200)] * 5 + [
        _RespuestaFalsa(429, {"Retry-After": "1"}) for _ in range(3)
    ]
    monkeypatch.setattr(httpx, "Client", Mock(return_value=_HttpFalso(serie)))
    hallazgos, stats = fuzz.run_quota_burst("http://127.0.0.1:9", "k", limit=50, need=3)
    assert hallazgos == []
    assert stats["seen_429"] == 3


def test_rafaga_sin_429_es_defecto(monkeypatch: pytest.MonkeyPatch) -> None:
    """Si la ráfaga no alcanza la cuota, queda registrado."""
    import httpx

    monkeypatch.setattr(httpx, "Client", Mock(return_value=_HttpFalso([])))
    hallazgos, stats = fuzz.run_quota_burst("http://127.0.0.1:9", "k", limit=5, need=3)
    assert stats["sent"] == 5
    assert any("cuota" in str(hallazgo["detail"]) for hallazgo in hallazgos)


def test_rafaga_429_sin_retry_after_es_defecto(monkeypatch: pytest.MonkeyPatch) -> None:
    """Un 429 sin Retry-After en la ráfaga es defecto."""
    import httpx

    serie = [_RespuestaFalsa(429, {}) for _ in range(3)]
    monkeypatch.setattr(httpx, "Client", Mock(return_value=_HttpFalso(serie)))
    hallazgos, _ = fuzz.run_quota_burst("http://127.0.0.1:9", "k", limit=10, need=3)
    assert any(hallazgo["check"] == "cuota con Retry-After" for hallazgo in hallazgos)


def test_arranque_acepta_env_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    """`start_service` pasa variables extra al contenedor sin romper las fijas."""
    vistos: list[list[str]] = []

    def falso_remote(host: str | None, *args: str, **kwargs: Any) -> str:
        vistos.append(list(args))
        return ""

    monkeypatch.setattr(skynet, "remote", falso_remote)
    service_stage.start_service("h", "rid", "net", "pg", "q", "pw", "hmac", "st")
    assert not any("RATE_LIMIT_REQUESTS" in arg for argv in vistos for arg in argv)
    service_stage.start_service(
        "h",
        "rid",
        "net",
        "pg",
        "q",
        "pw",
        "hmac",
        "st",
        extra_env={"RATE_LIMIT_REQUESTS": "1200"},
    )
    plano = [arg for argv in vistos for arg in argv]
    assert "RATE_LIMIT_REQUESTS=1200" in plano
    assert "API_KEY_HMAC_SECRET=hmac" in plano


def test_pasada_usable_a_la_primera(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Un informe con casos cuenta la pasada sin reenlaces."""
    informe = tmp_path / "schemathesis-auth.json"
    informe.write_text(
        json.dumps({"complete": True, "test_cases": {"generated": 5, "errored": 0}}),
        encoding="utf-8",
    )

    def falso_run(*args: Any, **kwargs: Any) -> Any:
        return Mock(returncode=1)

    monkeypatch.setattr(subprocess, "run", falso_run)
    reenlaces: list[str] = []
    salidas = fuzz.run_pass(
        lambda: fuzz.build_command(
            schema_file=tmp_path / "s.json",
            base_url="http://127.0.0.1:1",
            key="k",
            out_dir=tmp_path,
            tag="auth",
        ),
        tmp_path / "fuzz.log",
        _cuenta_reenlace(reenlaces),
        time.time() + 60.0,
        "auth",
    )
    assert salidas["attempts"] == 1 and reenlaces == []


def test_pasada_reenlaza_ante_corte(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Sin informe se reenlaza; al tercero con informe, cuenta."""
    llamadas = {"n": 0}

    def falso_run(*args: Any, **kwargs: Any) -> Any:
        llamadas["n"] += 1
        if llamadas["n"] >= 3:
            (tmp_path / "schemathesis-auth.json").write_text(
                json.dumps({"complete": True, "test_cases": {"generated": 2, "errored": 0}}),
                encoding="utf-8",
            )
        return Mock(returncode=2)

    monkeypatch.setattr(subprocess, "run", falso_run)
    reenlaces = {"n": 0}

    def falso_reenlace() -> str:
        reenlaces["n"] += 1
        return "http://127.0.0.1:2"

    salidas = fuzz.run_pass(
        lambda: fuzz.build_command(
            schema_file=tmp_path / "s.json",
            base_url="http://127.0.0.1:1",
            key="k",
            out_dir=tmp_path,
            tag="auth",
        ),
        tmp_path / "fuzz.log",
        falso_reenlace,
        time.time() + 60.0,
        "auth",
    )
    assert salidas["attempts"] == 3 and reenlaces["n"] == 2


def test_pasada_agota_reintentos(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Sin informe tras los reintentos, es error de infraestructura."""
    monkeypatch.setattr(subprocess, "run", Mock(return_value=Mock(returncode=2)))
    with pytest.raises(Exception, match="no dejó informe"):
        fuzz.run_pass(
            lambda: fuzz.build_command(
                schema_file=tmp_path / "s.json",
                base_url="http://127.0.0.1:1",
                key="k",
                out_dir=tmp_path,
                tag="auth",
            ),
            tmp_path / "fuzz.log",
            Mock(return_value="http://127.0.0.1:2"),
            time.time() + 60.0,
            "auth",
        )


def test_sin_skynet_es_infra(tmp_path: Path) -> None:
    """Sin host no hay API aislada y la etapa queda en infra_error."""
    resultado = fuzz.run(tmp_path, None, timeout=5.0)
    assert resultado["state"] == "infra_error"
    assert (tmp_path / "fuzz.json").is_file()


class _ClienteFalso:
    """Doble del cliente con respuestas programables por método."""

    def __init__(self, respuestas: dict[str, service_stage.HttpResponse]) -> None:
        self._respuestas = respuestas

    def _ver(self, nombre: str) -> service_stage.HttpResponse:
        return self._respuestas.get(nombre, service_stage.HttpResponse(status=200, data={}))

    def ready(self) -> service_stage.HttpResponse:
        """Siempre listo."""
        return self._ver("ready")

    def upload(
        self, key: str, owner: str, filename: str, content: bytes, mime: str
    ) -> service_stage.HttpResponse:
        """Subida programada."""
        return self._ver("upload")

    def document(
        self, key: str, doc_id: str, owner: str | None = None
    ) -> service_stage.HttpResponse:
        """Detalle programado."""
        return self._ver("document")

    def delete_document(
        self, key: str, doc_id: str, owner: str | None = None
    ) -> service_stage.HttpResponse:
        """Borrado programado."""
        return self._ver("delete")

    def search(
        self,
        key: str,
        query: str,
        owner: str | None = None,
        top_k: int = 5,
        candidates: int = 30,
        rerank: bool = True,
    ) -> service_stage.HttpResponse:
        """Búsqueda programada."""
        return self._ver("search")

    def verify(
        self, key: str, answer: str, chunk_ids: list[str], owner: str | None = None
    ) -> service_stage.HttpResponse:
        """Verificación programada."""
        return self._ver("verify")


def _corredor(cliente: _ClienteFalso) -> service_stage.FlowRunner:
    return service_stage.FlowRunner(cliente, fuzz._UnusedHooks())


def _aislamiento(cliente: _ClienteFalso) -> list[fuzz.Finding]:
    return fuzz.run_isolation_probes(
        _corredor(cliente),
        cliente,
        key_a="ka",
        key_b="kb",
        owner_a="oa",
        owner_a2="oa2",
        owner_b="ob",
        doc_a="doc-a",
        doc_b="doc-b",
        doc_a2="doc-a2",
        marker_a="marcador-a",
        marker_b="marcador-b",
        marker_a2="marcador-a2",
        chunks_b=["chunk-b"],
    )


def _ok_sin_fugas() -> dict[str, service_stage.HttpResponse]:
    return {
        "search": service_stage.HttpResponse(status=200, data={"results": []}),
        "document": service_stage.HttpResponse(status=404, data={}),
        "verify": service_stage.HttpResponse(status=200, data={"claims": []}),
    }


def test_sondas_limpias_sin_fugas() -> None:
    """Con respuestas sanas no hay fugas."""
    assert _aislamiento(_ClienteFalso(_ok_sin_fugas())) == []


def test_sonda_detecta_fuga_en_busqueda() -> None:
    """Texto ajeno en la búsqueda es fuga."""
    respuestas = _ok_sin_fugas()
    respuestas["search"] = service_stage.HttpResponse(
        status=200, data={"results": [{"text": "vive marcador-b"}]}
    )
    fugas = _aislamiento(_ClienteFalso(respuestas))
    assert any("tenant" in str(fuga["detail"]) for fuga in fugas)


def test_sonda_detecta_lectura_cruzada() -> None:
    """Un 200 al leer el documento ajeno es fuga."""
    respuestas = _ok_sin_fugas()
    respuestas["document"] = service_stage.HttpResponse(status=200, data={"id": "doc-b"})
    fugas = _aislamiento(_ClienteFalso(respuestas))
    assert any("entre tenants" in str(fuga["detail"]) for fuga in fugas)


def test_sonda_verify_ignora_el_eco() -> None:
    """La frase eco no es fuga; citar el fragmento ajeno sí."""
    eco = service_stage.HttpResponse(
        status=200,
        data={
            "claims": [{"text": "vive marcador-b", "verdict": "unsupported", "best_chunk_id": None}]
        },
    )
    fugas = _aislamiento(_ClienteFalso({**_ok_sin_fugas(), "verify": eco}))
    assert fugas == []
    citado = service_stage.HttpResponse(
        status=200,
        data={
            "claims": [
                {
                    "text": "vive marcador-b",
                    "verdict": "supported",
                    "best_chunk_id": "chunk-b",
                }
            ]
        },
    )
    fugas_reales = _aislamiento(_ClienteFalso({**_ok_sin_fugas(), "verify": citado}))
    assert any("cita un fragmento" in str(fuga["detail"]) for fuga in fugas_reales)


def test_puntuacion() -> None:
    """Fugas y defectos son duros; lo aceptado no bloquea."""
    fuga = fuzz.run_isolation_probes(
        _corredor(_ClienteFalso(_ok_sin_fugas())),
        _ClienteFalso(_ok_sin_fugas()),
        key_a="ka",
        key_b="kb",
        owner_a="oa",
        owner_a2="oa2",
        owner_b="ob",
        doc_a="a",
        doc_b="b",
        doc_a2="a2",
        marker_a="ma",
        marker_b="mb",
        marker_a2="ma2",
        chunks_b=[],
    )
    assert fuga == []
    defecto = [
        {
            "endpoint": "POST /v1/search",
            "check": "conformidad de código",
            "status": 500,
            "severity": "alta",
            "verdict": "defecto del servicio",
            "detail": "x",
        }
    ]
    estado, _, _ = fuzz.summarize(
        findings=defecto, leaks=[], stats={}, deploy_equal=True, elapsed_s=1.0
    )
    assert estado == "hard_failed"
    estado_fuga, motivo, _ = fuzz.summarize(
        findings=[],
        leaks=[{**defecto[0], "check": "aislamiento"}],
        stats={},
        deploy_equal=True,
        elapsed_s=1.0,
    )
    assert estado_fuga == "hard_failed" and "fuga" in motivo
    aceptado = [{**defecto[0], "verdict": "límite aceptado", "known_id": "A5"}]
    estado_ok, motivo_ok, _ = fuzz.summarize(
        findings=aceptado, leaks=[], stats={}, deploy_equal=True, elapsed_s=1.0
    )
    assert estado_ok == "passed" and "A5" in motivo_ok
    estado_limpio, _, _ = fuzz.summarize(
        findings=[], leaks=[], stats={}, deploy_equal=True, elapsed_s=1.0
    )
    assert estado_limpio == "passed"
    estado_deploy, _, _ = fuzz.summarize(
        findings=[], leaks=[], stats={}, deploy_equal=False, elapsed_s=1.0
    )
    assert estado_deploy == "hard_failed"


def test_repite_503_solo_si_se_repite(monkeypatch: pytest.MonkeyPatch) -> None:
    """Un 503 aislado se acepta; el que se repite es defecto."""
    entrada = {
        "request": {
            "method": "POST",
            "url": "http://127.0.0.1:1/v1/search",
            "postData": {"mimeType": "application/json", "text": '{"query":"x"}'},
        },
        "response": {"status": 503, "headers": [], "content": {"text": "{}"}},
    }
    monkeypatch.setattr(
        fuzz, "replay_request", Mock(return_value=service_stage.HttpResponse(status=200, data={}))
    )
    assert fuzz.replay_503s([entrada], "http://127.0.0.1:2", "k") == []
    monkeypatch.setattr(
        fuzz, "replay_request", Mock(return_value=service_stage.HttpResponse(status=503, data={}))
    )
    hallazgos = fuzz.replay_503s([entrada, dict(entrada)], "http://127.0.0.1:2", "k")
    assert len(hallazgos) == 1
    assert hallazgos[0]["verdict"] == "defecto del servicio"


def test_repite_503_con_query(monkeypatch: pytest.MonkeyPatch) -> None:
    """El replay conserva la consulta: el NUL repetido es defecto."""
    entrada = {
        "request": {
            "method": "GET",
            "url": "http://127.0.0.1:1/v1/documents?owner_id=%00",
        },
        "response": {"status": 503, "headers": [], "content": {"text": "{}"}},
    }
    assert fuzz.entry_query(entrada) == "?owner_id=%00"
    vistos: list[str] = []

    def falso_replay(entry: dict[str, Any], base_url: str, key: str) -> Any:
        vistos.append(base_url + fuzz.entry_method_url(entry)[1] + fuzz.entry_query(entry))
        return service_stage.HttpResponse(status=503, data={})

    monkeypatch.setattr(fuzz, "replay_request", falso_replay)
    hallazgos = fuzz.replay_503s([entrada], "http://127.0.0.1:2", "k")
    assert len(hallazgos) == 1
    assert "?owner_id=%00" in vistos[0]
    assert hallazgos[0]["check"] == "503 reproducible"


def test_informe_versionable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """El resumen versionable trae fecha, semilla y cada hallazgo."""
    monkeypatch.setattr(fuzz, "REPO_ROOT", tmp_path)
    resumen = {"reason": "x", "stats": {}}
    hallazgo = {
        "endpoint": "POST /v1/search",
        "check": "conformidad de código",
        "status": 418,
        "severity": "alta",
        "verdict": "defecto del servicio",
        "detail": "código fuera del contrato",
        "request": "data=b'x'",
        "response": "[418]",
        "known_id": None,
    }
    md_path, json_path = fuzz.write_results(
        summary=resumen, reason="un defecto", findings=[hallazgo], leaks=[]
    )
    assert md_path.name == f"fuzz-{fuzz.FUZZ_DATE}.md"
    assert "Gravedad: alta" in md_path.read_text(encoding="utf-8")
    assert "defecto del servicio" in md_path.read_text(encoding="utf-8")
    datos = json.loads(json_path.read_text(encoding="utf-8"))
    assert datos["seed"] == fuzz.FUZZ_SEED
    assert datos["findings"][0]["status"] == 418


def test_etapa_delega_en_fuzz(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`stages.run_fuzz` llama a `fuzz.run` con el plazo de la etapa."""
    visto: dict[str, Any] = {}

    def falso_run(directory: Path, ssh_host: str | None, timeout: float = 0.0) -> dict[str, Any]:
        visto.update({"directory": directory, "ssh_host": ssh_host, "timeout": timeout})
        return {"state": "passed"}

    monkeypatch.setattr(fuzz, "run", falso_run)
    assert stages.run_fuzz(tmp_path, "skynet-ts") == {"state": "passed"}
    assert visto["timeout"] == STAGE_TIMEOUTS["fuzz"]


def test_informe_tambien_con_defectos(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """El informe versionable se escribe aunque la etapa falle en duro."""
    monkeypatch.setattr(fuzz, "REPO_ROOT", tmp_path)
    resumen: dict[str, Any] = {"isolation": [], "stats": {}}
    defecto = {
        "endpoint": "POST /v1/search",
        "check": "conformidad de código",
        "status": 500,
        "severity": "alta",
        "verdict": "defecto del servicio",
        "detail": "x",
    }
    monkeypatch.setattr(
        fuzz,
        "run_remote",
        lambda *args: {
            "state": "hard_failed",
            "reason": "x",
            "summary": resumen,
            "findings": [defecto],
        },
    )
    resultado = fuzz.run(tmp_path, "skynet-ts", timeout=5.0)
    assert resultado["state"] == "hard_failed"
    assert "report" in resultado
    assert (tmp_path / "eval" / "results" / f"fuzz-{fuzz.FUZZ_DATE}.md").is_file()
