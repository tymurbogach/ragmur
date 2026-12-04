"""Etapa pilot R00c: contratos rápidos con dobles, sin red ni GPU.

El cálculo real en la RTX 5080 lo hace la etapa `pilot` del runner sobre
Skynet. Aquí se prueba lo mismo en pequeño: el resumen sobre una salida
sintética, el detector de fugas y los contratos rápidos de la etapa.
"""

from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from eval.phase1.runner import STAGE_TIMEOUTS, STAGES

from eval.phase1 import pilot, stages


def _payload(ms: list[float] | None = None) -> dict[str, Any]:
    """Una salida completa y limpia del cálculo."""
    rows = [
        {"name": f"doc{i}.pdf", "status": "ok", "pages": 10, "chunks": 20, "seconds": 5.0}
        for i in range(pilot.N_PDFS)
    ]
    return {
        "phase_a": {"n_passages": pilot.N_MIRACL_TIMED, "n_chunks": 5200, "seconds": 100.0},
        "phase_b": {"n_docs": pilot.N_MLDR_DOCS, "n_chunks": 12000, "seconds": 300.0},
        "phase_c": {
            "n_pdfs": pilot.N_PDFS,
            "n_ok": pilot.N_PDFS,
            "n_chunks": 1000,
            "seconds_index": 200.0,
            "pdfs": rows,
        },
        "phase_d": {
            "n_queries": pilot.N_QUERIES,
            "ms_per_query": ms if ms is not None else [200.0] * pilot.N_QUERIES,
            "n_nli_pairs": 100,
            "seconds_nli": 20.0,
        },
        "iso": {
            "tenant_results": 3000,
            "tenant_leaks": 0,
            "owner_results": 3000,
            "owner_leaks": 0,
            "cross_tenant_reads": 100,
            "cross_tenant_read_leaks": 0,
            "cross_owner_reads": 100,
            "cross_owner_read_leaks": 0,
            "control_read": 5,
        },
        "host": {
            "vram_before_mib": 1000,
            "vram_peak_mib": 9000,
            "disk_laptop_gb": 100.0,
            "disk_skynet_gb": 200.0,
            "disk_skynet_method": "df",
        },
        "qdrant_bytes_empty": 1000,
        "qdrant_bytes_full": 21000,
        "vram": {"torch_peak_mb": 8000.0},
        "gpu": "RTX 5080",
        "index": {"collection": "p1pilot", "points_count": 60000},
        "chunk": {"size": 800, "overlap": 120},
        "models": {"dense": ["bge-m3", "r1"]},
    }


def _meta() -> dict[str, Any]:
    return {"pdf": {"domain": "finance"}, "n_miracl_relevant": 2987}


def test_registro_en_runner() -> None:
    """La etapa existe con su plazo de 5.400 s."""
    assert "pilot" in STAGES
    assert STAGE_TIMEOUTS["pilot"] == 5400.0
    assert stages.PILOT_TIMEOUT_FALLBACK == 5400.0


def test_puerta_incluye_antifuga_externa() -> None:
    """La puerta compartida cita el control anti-fuga externo rápido."""
    texto = " ".join(stages.static_command())
    assert "eval.external.leak_check" in texto and "--fast" in texto
    assert "docker" not in texto and "ssh" not in texto


def test_resumen_deriva_ritmos() -> None:
    """El resumen deriva ritmos y extrapolaciones de una salida limpia."""
    estado, motivo, summary = pilot.summarize(_meta(), _payload())
    assert estado == "passed"
    assert summary["miracl"]["passages_per_s"] == pytest.approx(50.0)
    assert summary["miracl"]["min_per_1k_passages"] == pytest.approx(1 / 3, abs=1e-2)
    assert summary["pdf"]["n_ok"] == pilot.N_PDFS
    assert summary["latency"]["p50_ms"] == pytest.approx(200.0)
    assert summary["latency"]["nli_ms_per_pair"] == pytest.approx(200.0)
    assert "0 fugas" in motivo


def test_fuga_real_es_fallo_duro() -> None:
    """Una fuga de verdad sale con hard_failed."""
    payload = _payload()
    payload["iso"] = {**payload["iso"], "cross_owner_read_leaks": 3}
    estado, motivo, _ = pilot.summarize(_meta(), payload)
    assert estado == "hard_failed" and "aislamiento" in motivo


def test_calculo_incompleto_es_duro() -> None:
    """Fases ausentes o a medias son fallo duro, no una medida parcial."""
    estado, _, _ = pilot.summarize(_meta(), {"phase_a": {}})
    assert estado == "hard_failed"
    corto = _payload(ms=[1.0] * 10)
    estado, _, _ = pilot.summarize(_meta(), corto)
    assert estado == "hard_failed"


def test_percentil_lineal() -> None:
    """El percentil interpola entre valores ordenados."""
    assert pilot.percentile([1.0, 2.0, 3.0, 4.0], 50) == pytest.approx(2.5)
    assert pilot.percentile([5.0], 95) == pytest.approx(5.0)
    with pytest.raises(ValueError):
        pilot.percentile([], 50)


def test_propuesta_respeta_topos() -> None:
    """La propuesta cabe en 90 min (R03) y estima las GPU totales."""
    _, _, summary = pilot.summarize(_meta(), _payload())
    proposed = pilot.proposal(summary)
    assert proposed["r03"]["queries"] == 648
    assert proposed["r03"]["ingest_minutes"] <= 90.0
    assert proposed["r04"]["queries_dev"] == 200
    assert proposed["r05b_r06"]["questions_per_domain"] == 200
    assert proposed["r05b_r06"]["pdfs_per_domain"] == 200
    assert proposed["gpu_hours_total"] > 0


def test_etapa_pilot_sin_skynet_es_infra() -> None:
    """Sin host no hay GPU: la etapa queda como infraestructura."""
    resultado = stages.run_pilot(Path("/tmp/inexistente"), None, timeout=10.0)
    assert resultado["state"] == "infra_error"


def test_run_escribe_resultados_con_dobles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Con dobles, el run escribe pilot.json y los resultados versionables."""
    monkeypatch.setattr(pilot, "prepare", Mock(return_value=(tmp_path, tmp_path, _meta(), [])))
    monkeypatch.setattr(pilot, "run_remote", Mock(return_value=_payload()))
    monkeypatch.setattr(pilot, "PILOT_DATE", "2099-01-01")
    monkeypatch.setattr(pilot, "REPO_ROOT", tmp_path)
    resultado = pilot.run(tmp_path, "skynet-ts", timeout=10.0)
    assert resultado["state"] == "passed"
    assert (tmp_path / "pilot.json").is_file()
    assert (tmp_path / "eval" / "results" / "pilot-2099-01-01.md").is_file()
    assert (tmp_path / "eval" / "results" / "pilot-2099-01-01.json").is_file()


def _fakes_espera(monkeypatch: pytest.MonkeyPatch) -> None:
    """Dobles para la espera: contenedor vivo, sin marcador, sin error."""
    from eval.phase1 import search as search_stage

    monkeypatch.setattr(pilot, "compute_done", lambda host, api: True)
    monkeypatch.setattr(pilot, "compute_error", lambda host, api: None)
    monkeypatch.setattr(search_stage, "collect_text", lambda host, api, path: "{}")
    monkeypatch.setattr(search_stage, "container_alive", lambda host, api: True)
    monkeypatch.setattr(pilot, "vram_used_mib", lambda host: 100)


def test_espera_devuelve_carga_y_pico(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Con marcador, la espera devuelve la carga y el pico de VRAM."""
    _fakes_espera(monkeypatch)
    payload, pico = pilot.wait_compute("h", "api", tmp_path, 9999999999.0, lambda mensaje: None)
    assert payload == {} and pico == 100


def test_espera_con_marcador_de_error_falla(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El marcador de error del cálculo falla sin esperar al plazo."""
    from eval.phase1 import search as search_stage
    from eval.phase1 import skynet

    monkeypatch.setattr(search_stage, "compute_done", lambda host, api: False)
    monkeypatch.setattr(pilot, "compute_error", lambda host, api: "IndexError: list")
    monkeypatch.setattr(pilot, "vram_used_mib", lambda host: None)
    with pytest.raises(skynet.SkynetError, match="falló"):
        pilot.wait_compute("h", "api", tmp_path, 9999999999.0, lambda mensaje: None)


def test_espera_con_proceso_muerto_falla(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Proceso muerto sin salida: fallo de infraestructura, no cuelgue."""
    from eval.phase1 import search as search_stage
    from eval.phase1 import skynet

    monkeypatch.setattr(search_stage, "compute_done", lambda host, api: False)
    monkeypatch.setattr(pilot, "compute_error", lambda host, api: None)
    monkeypatch.setattr(pilot, "compute_pid", lambda host, api: 1234)
    monkeypatch.setattr(pilot, "compute_process_dead", lambda host, api, pid: True)
    monkeypatch.setattr(pilot, "compute_output_present", lambda host, api: False)
    monkeypatch.setattr(search_stage, "container_alive", lambda host, api: True)
    monkeypatch.setattr(pilot, "vram_used_mib", lambda host: None)
    with pytest.raises(skynet.SkynetError, match="murió sin dejar salida"):
        pilot.wait_compute("h", "api", tmp_path, 9999999999.0, lambda mensaje: None)


def test_marcador_propio_del_piloto(monkeypatch: pytest.MonkeyPatch) -> None:
    """La espera mira /tmp/pilot-done, no el marcador de otra etapa."""
    from eval.phase1 import skynet

    vistos: list[tuple[str, ...]] = []

    def falso_remote(host: str | None, *args: str, **kwargs: Any) -> str:
        vistos.append(args)
        raise skynet.SkynetError("sin marcador")

    monkeypatch.setattr(skynet, "remote", falso_remote)
    assert pilot.compute_done("h", "api") is False
    assert any("/tmp/pilot-done" in args for args in vistos)
    assert all("/tmp/search-done" not in args for args in vistos)
