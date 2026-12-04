"""Etapa load R09b: calculos puros con dobles, sin red ni Skynet.

La carga real con Locust contra la API desechable la hace la etapa
`load` del runner sobre Skynet. Aqui se prueba lo mismo en pequeno: el
detector de fugas sobre cuerpos falsos, el contador de 500, el calculo
del punto de ruptura, el analisis de la salida de Locust y la limpieza
de la etapa con dobles.
"""

from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

from eval.phase1.runner import STAGE_TIMEOUTS, STAGES

from eval.phase1 import load, skynet, stages
from eval.phase1 import service as service_stage


def _event(endpoint: str, status: int | None, latency: float, step: str = "5u") -> dict[str, Any]:
    """Un evento minimo de peticion para agregar."""
    return {
        "step": step,
        "endpoint": endpoint,
        "status": status,
        "latency_ms": latency,
        "ok": status in (200, 202, 429, 503),
    }


def _step(
    n: int,
    errors: int,
    n_500: int,
    search_p95: float,
    users: int = 5,
) -> dict[str, Any]:
    """Un resumen de peldano minimo para la ruptura."""
    return {
        "users": users,
        "n": n,
        "n_errors": errors,
        "error_share": round(errors / n, 4) if n else 0.0,
        "n_500": n_500,
        "endpoints": {"POST /v1/search": {"n": n, "p50_ms": 1.0, "p95_ms": search_p95}},
    }


def test_registro_en_runner() -> None:
    """La etapa existe con su plazo de 5.400 s."""
    assert "load" in STAGES
    assert STAGE_TIMEOUTS["load"] == 5400.0
    assert stages.LOAD_TIMEOUT_FALLBACK == 5400.0
    assert load.LOAD_TIMEOUT_FALLBACK == 5400.0


def test_marcadores_unicos_por_espacio() -> None:
    """Cada tenant y dueno tiene su marcador distinto."""
    seen = set()
    for tenant in load.TENANT_NAMES:
        for suffix in load.OWNER_SUFFIXES:
            marker = load.marker_text("run1", tenant, suffix)
            assert tenant in marker and suffix in marker
            seen.add(marker)
    assert len(seen) == len(load.TENANT_NAMES) * len(load.OWNER_SUFFIXES)


def test_documento_trae_su_marcador() -> None:
    """El TXT de prueba contiene el marcador para aislar por contenido."""
    filename, data, mime = load.build_doc("marcador-r09b", 3)
    assert filename.endswith(".txt") and mime == "text/plain"
    assert data.decode("utf-8").count("marcador-r09b") >= 2


def test_orden_locust_con_pin_y_semilla(tmp_path: Path) -> None:
    """La orden usa el pin fijado, la semilla y el peldano pedido."""
    orden = load.build_locust_command(
        locustfile=tmp_path / "locustfile.py",
        base_url="http://127.0.0.1:9999",
        users=25,
        spawn=5,
        hold_s=240,
        csv_prefix=tmp_path / "locust-step1",
    )
    texto = " ".join(orden)
    assert f"locust@{load.LOCUST_PIN}" in texto
    assert "--headless" in orden and "--host" in orden
    assert "25" in orden and "240s" in texto
    env = load.locust_env(
        tenants_json="[]",
        step="25u",
        events_path=tmp_path / "ev.jsonl",
        leaks_path=tmp_path / "leaks.jsonl",
    )
    assert env["LOAD_SEED"] == str(load.LOCUST_SEED)
    assert env["LOAD_STEP"] == "25u"
    assert env["DOCKER_HOST"] == "unix:///nonexistent"


def test_detector_de_fugas_en_cuerpos_falsos() -> None:
    """El cuerpo propio pasa; uno ajeno se marca."""
    marcadores = ["carga-run-a-uno", "carga-run-b-uno"]
    assert load.foreign_in_body("texto carga-run-a-uno fin", "carga-run-a-uno", marcadores) == []
    assert load.foreign_in_body("texto carga-run-b-uno fin", "carga-run-a-uno", marcadores) == [
        "carga-run-b-uno"
    ]


def test_agregado_cuenta_500_y_limitados() -> None:
    """Los 500 cuentan como error; 429/503, como limitados."""
    eventos = [
        _event("POST /v1/search", 200, 120.0),
        _event("POST /v1/search", 500, 30.0),
        _event("POST /v1/search", 429, 5.0),
        _event("POST /v1/search", 503, 8.0),
        _event("POST /v1/verify", 200, 90.0),
    ]
    resumen = load.summarize_events(eventos, 60.0)
    assert resumen["n"] == 5
    assert resumen["n_500"] == 1
    assert resumen["n_errors"] == 1
    assert resumen["n_429_503"] == 2
    assert resumen["endpoints"]["POST /v1/search"]["n"] == 4


def test_percentiles_sobre_falsos() -> None:
    """p50/p95/p99 se calculan por interpolacion."""
    eventos = [_event("POST /v1/search", 200, float(ms)) for ms in (10, 20, 30, 40, 50)]
    resumen = load.summarize_events(eventos, 10.0)
    punto = resumen["endpoints"]["POST /v1/search"]
    assert punto["p50_ms"] == 30.0
    assert punto["p95_ms"] == 48.0
    assert resumen["rps"] == 0.5


def test_ruptura_por_errores() -> None:
    """Mas del 5 % de errores marca la ruptura en ese peldano."""
    punto = load.find_breakpoint([_step(100, 1, 0, 100.0), _step(100, 9, 2, 110.0, users=25)])
    assert punto["index"] == 1
    assert "5 %" in str(punto["reason"])


def test_ruptura_por_p95_doble() -> None:
    """Un p95 que duplica la base marca ruptura sin errores."""
    punto = load.find_breakpoint([_step(100, 0, 0, 100.0), _step(100, 1, 0, 250.0, users=25)])
    assert punto["index"] == 1
    assert "duplica" in str(punto["reason"])


def test_sin_ruptura_en_verde() -> None:
    """Errores bajos y p95 estable no marcan ruptura."""
    punto = load.find_breakpoint([_step(100, 1, 0, 100.0), _step(100, 2, 0, 150.0, users=25)])
    assert punto["index"] is None


def test_analisis_csv_de_locust(tmp_path: Path) -> None:
    """La salida CSV de Locust se resume por punto."""
    csv_path = tmp_path / "locust-step0_stats.csv"
    csv_path.write_text(
        "Type,Name,Request Count,Failure Count,Median Response Time,Average Response Time,"
        "Min,Max,Average Content Size,Requests/s,Failures/s,50%,66%,75%,80%,90%,95%,98%,99%,"
        "99.9%,99.99%,100%\n"
        "GET,GET /v1/documents,10,1,50,60,10,200,100,0.5,0.05,50,55,60,65,70,90,95,99,100,100,200\n"
        "POST,Aggregated,10,1,50,60,10,200,100,0.5,0.05,50,55,60,65,70,90,95,99,100,100,200\n",
        encoding="utf-8",
    )
    tabla = load.parse_locust_stats_csv(csv_path)
    assert tabla["GET /v1/documents"]["requests"] == 10
    assert tabla["GET /v1/documents"]["failures"] == 1
    assert tabla["GET /v1/documents"]["p95_ms"] == 90.0
    assert "Aggregated" not in tabla
    assert load.parse_locust_stats_csv(tmp_path / "falta.csv") == {}


def test_resumen_duro_ante_500_y_fugas() -> None:
    """Un 500 o una fuga tumban la etapa aunque el resto pase."""
    estado, motivo, _ = load.summarize(
        step_stats=[_step(100, 1, 1, 100.0)],
        leaks=[],
        concurrency=[{"name": "a", "verdict": "pass", "detail": "ok"}],
        deploy_equal=True,
        elapsed_s=1.0,
    )
    assert estado == "hard_failed" and "500" in motivo
    estado, motivo, _ = load.summarize(
        step_stats=[_step(100, 0, 0, 100.0)],
        leaks=[{"endpoint": "search", "markers": ["x"]}],
        concurrency=[{"name": "a", "verdict": "pass", "detail": "ok"}],
        deploy_equal=True,
        elapsed_s=1.0,
    )
    assert estado == "hard_failed" and "fuga" in motivo


def test_resumen_duro_ante_concurrencia_rota() -> None:
    """Un escenario concurrente roto tumba la etapa."""
    estado, motivo, resumen = load.summarize(
        step_stats=[_step(100, 0, 0, 100.0)],
        leaks=[],
        concurrency=[{"name": "mismo-doc-10x", "verdict": "fail", "detail": "2 ids"}],
        deploy_equal=True,
        elapsed_s=1.0,
    )
    assert estado == "hard_failed" and "mismo-doc-10x" in motivo
    assert resumen["breakpoint"]["index"] is None


def test_resumen_en_verde_con_ruptura_anotada() -> None:
    """Sin 500 ni fugas la etapa pasa y la ruptura queda anotada."""
    estado, motivo, resumen = load.summarize(
        step_stats=[_step(100, 0, 0, 100.0), _step(100, 1, 0, 250.0, users=25)],
        leaks=[],
        concurrency=[{"name": "a", "verdict": "pass", "detail": "ok"}],
        deploy_equal=True,
        elapsed_s=1.0,
    )
    assert estado == "passed" and "ruptura" in motivo
    assert resumen["breakpoint"]["index"] == 1


def test_linea_de_limites_con_ruptura() -> None:
    """La frase de limites dice hasta donde aguanta y donde rompe."""
    linea = load._limits_line(
        {
            "steps": [
                {"users": 5, "p95_ms": 100.0},
                {"users": 25, "p95_ms": 150.0},
                {"users": 50, "p95_ms": 550.0},
            ],
            "breakpoint": {"index": 2, "reason": "p95 doble"},
        }
    )
    assert "25 usuarios" in linea and "50 usuarios" in linea


def test_paralelo_desempaqueta_trabajos() -> None:
    """`_parallel` pasa cada trabajo como argumentos sueltos, en orden."""
    seen: list[tuple[int, int]] = []

    def _anota(tenant: int, copia: int) -> str:
        seen.append((tenant, copia))
        return f"{tenant}-{copia}"

    out = load._parallel(_anota, [(0, 1), (2, 3)], workers=2)
    assert out == ["0-1", "2-3"]
    assert seen == [(0, 1), (2, 3)]


def test_reintentos_de_tunel_con_dobles(tmp_path: Path, monkeypatch: Any) -> None:
    """Sin eventos tras 3 reenlaces la etapa falla como infraestructura."""
    import subprocess as stdlib_subprocess

    box: dict[str, Any] = {}
    monkeypatch.setattr(
        stdlib_subprocess,
        "run",
        Mock(return_value=Mock(returncode=1)),
        raising=False,
    )
    with patch.object(service_stage, "link_api") as reenlazar:
        try:
            load.run_locust_step(
                host="skynet-ts",
                box=box,
                log_path=tmp_path / "load.log",
                locustfile=tmp_path / "locustfile.py",
                base_url="http://127.0.0.1:9999",
                users=5,
                spawn=5,
                hold_s=1,
                csv_prefix=tmp_path / "locust-step0",
                env=load.locust_env(
                    tenants_json="[]",
                    step="5u",
                    events_path=tmp_path / "vacio.jsonl",
                    leaks_path=tmp_path / "leaks.jsonl",
                ),
                deadline=9999999999.0,
            )
            raise AssertionError("debió fallar sin eventos")
        except skynet.SkynetError as exc:
            assert "sin eventos" in str(exc) or "no dejo eventos" in str(exc)
        assert reenlazar.call_count == load.TUNNEL_RETRIES
