"""Etapa search_miracl R03: opciones, preparado, reanudación y aislamiento.

El cálculo real en la RTX 5080 lo hace `search_ext_compute` sobre Skynet. Aquí
se prueba lo mismo en pequeño con dobles: las opciones de entorno, el
constructor del subconjunto con un mini-corpus inventado (sin datos reales en
Git), la reanudación, el detector de fugas con marcador y los contratos de la
etapa (limpieza y nombres de informe).
"""

from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from eval.phase1.runner import STAGE_TIMEOUTS, STAGES

from eval.phase1 import search_ext, search_ext_compute, search_ext_data, stages


def _mini_cases() -> list[search_ext_data.ExamCase]:
    """Tres casos inventados con relevantes y notas distintas."""
    return [
        search_ext_data.make_case("miracl-es-dev:q1", "pregunta uno", {"d1": 1, "d2": 2}),
        search_ext_data.make_case("miracl-es-dev:q2", "pregunta dos", {"d3": 1}),
        search_ext_data.make_case("miracl-es-dev:q3", "pregunta tres", {"d4": 1, "d5": 1}),
    ]


def _mini_ids() -> set[str]:
    """Diez ids inventados que cubren los relevantes del mini-corpus."""
    return {f"d{i}" for i in range(1, 11)}


def test_registro_en_runner_con_plazo_largo() -> None:
    """La etapa existe con su plazo de 14.400 s."""
    assert "search_miracl" in STAGES
    assert STAGE_TIMEOUTS["search_miracl"] == 14400.0
    assert stages.SEARCH_MIRACL_TIMEOUT_FALLBACK == 14400.0


def test_opciones_por_defecto_son_el_examen_completo() -> None:
    """Sin entorno: 330.357 distractores y todas las consultas, no es humo."""
    options = search_ext_data.read_options({})
    assert options.n_distractors == search_ext_data.FULL_N_DISTRACTORS
    assert options.max_queries == 0
    assert not search_ext_data.is_smoke(options)


def test_opciones_de_humo_recortan() -> None:
    """Con entorno: 3.000 distractores y 60 consultas, es humo."""
    options = search_ext_data.read_options(
        {"RAGMUR_SEARCH_EXT_DISTRACTORS": "3000", "RAGMUR_SEARCH_EXT_QUERIES": "60"}
    )
    assert (options.n_distractors, options.max_queries) == (3000, 60)
    assert search_ext_data.is_smoke(options)


def test_opciones_rotas_fallan() -> None:
    """Ni texto ni negativos: fallan antes de tocar la red."""
    with pytest.raises(ValueError):
        search_ext_data.read_options({"RAGMUR_SEARCH_EXT_DISTRACTORS": "muchos"})
    with pytest.raises(ValueError):
        search_ext_data.read_options({"RAGMUR_SEARCH_EXT_QUERIES": "-1"})


def test_subconjunto_con_mini_corpus() -> None:
    """Con 10 ids y 4 distractores: corpus = 5 relevantes + 4, señuelos y ruido."""
    first = search_ext_data.build_subset(_mini_cases(), _mini_ids(), 4, seed=7, max_queries=0)
    assert len(first.cases) == 3
    assert len(first.corpus_ids) == 5 + 4
    assert set(first.corpus_ids) >= {"d1", "d2", "d3", "d4", "d5"}
    assert first.marked_ids == tuple(sorted({"d1", "d2", "d3", "d4", "d5"})[:200])
    assert first.noise_ids and not (set(first.noise_ids) & set(first.corpus_ids))
    # Determinista: repetir da lo mismo; recortar a 2 consultas cambia el corpus.
    second = search_ext_data.build_subset(_mini_cases(), _mini_ids(), 4, seed=7, max_queries=0)
    assert first == second
    assert (
        len(
            search_ext_data.build_subset(_mini_cases(), _mini_ids(), 4, seed=7, max_queries=2).cases
        )
        == 2
    )


def test_muestreo_compatible_con_subsets() -> None:
    """El relleno coincide con `subsets.sample_distractors` (mismo algoritmo)."""
    from eval.external.subsets import sample_distractors

    subset = search_ext_data.build_subset(_mini_cases(), _mini_ids(), 4, seed=7, max_queries=0)
    relevant = {"d1", "d2", "d3", "d4", "d5"}
    expected = sample_distractors(_mini_ids(), relevant, 4, 7)
    assert subset.corpus_ids == tuple(sorted(relevant) + expected)


def test_subconjunto_sin_consultas_falla() -> None:
    """Vacío o sin relevantes: falla cerrado, nunca lista corta en silencio."""
    with pytest.raises(ValueError):
        search_ext_data.build_subset([], _mini_ids(), 4, seed=7, max_queries=0)
    sin_relevantes = [search_ext_data.ExamCase("q", "?", (), (), "selection")]
    with pytest.raises(ValueError):
        search_ext_data.build_subset(sin_relevantes, _mini_ids(), 4, seed=7, max_queries=0)


def test_uuids_deterministas_y_separados() -> None:
    """Mismo docid, mismo UUID; el señuelo nunca colisiona con el examen."""
    assert search_ext_data.uuid_for_doc("d1") == search_ext_data.uuid_for_doc("d1")
    assert search_ext_data.uuid_for_chunk("d1") != search_ext_data.uuid_for_doc("d1")
    assert search_ext_data.uuid_for_point("d1", 0) == search_ext_data.uuid_for_point("d1", 0)
    assert search_ext_data.uuid_for_point("d1", 0) != search_ext_data.uuid_for_point("d1", 1)
    assert search_ext_data.uuid_for_decoy("d1", "B") != search_ext_data.uuid_for_chunk("d1")
    assert search_ext_data.uuid_for_decoy("d1", "B") != search_ext_data.uuid_for_decoy("d1", "Ao2")
    assert search_ext_data.uuid_for_decoy_point("d1", "B", 0) != search_ext_data.uuid_for_point(
        "d1", 0
    )
    assert search_ext_data.uuid_for_decoy_point(
        "d1", "B", 0
    ) != search_ext_data.uuid_for_decoy_point("d1", "Ao2", 0)
    with pytest.raises(ValueError):
        search_ext_data.uuid_for_decoy("d1", "C")


def test_marcador_solo_en_senuelos() -> None:
    """El señuelo añade el marcador; el pasaje normal no lo trae."""
    limpio = search_ext_data.passage_text("Título", "cuerpo")
    assert not search_ext_data.contains_marker(limpio)
    assert search_ext_data.passage_text("", "cuerpo") == "cuerpo"
    assert search_ext_data.contains_marker(search_ext_data.decoy_text(limpio))


def test_reanudacion_conserva_filas_iso_e_ingeridos() -> None:
    """El parcial guarda filas, aislamiento, ingeridos y señuelos-B."""
    iso = search_ext_data.zero_iso()
    snapshot = {"rows": [{"id": "q1"}], "iso": iso, "ingested": ["d1"], "b_done": 1}
    rows, got_iso, ingested, b_done = search_ext_compute.extract_resume(snapshot)
    assert [row["id"] for row in rows] == ["q1"]
    assert got_iso == iso and ingested == {"d1"} and b_done == 1
    with pytest.raises(ValueError):
        search_ext_compute.extract_resume({"iso": iso})
    with pytest.raises(ValueError):
        search_ext_compute.extract_resume({"rows": [], "iso": {**iso, "b_leaks": -1}})


def test_detector_caza_fuga_y_marcador() -> None:
    """La autoprueba ve cada fuga; el estado limpio pasa con sus sondas."""
    assert search_ext_data.injected_leak_check(2, 1)
    iso = search_ext_data.zero_iso()
    iso.update(
        {
            "control_read": 2,
            "cross_tenant_reads": 2,
            "cross_owner_reads": 2,
            "b_queries": 1,
            "b_results": 3,
        }
    )
    assert search_ext_data.check_isolation(iso, 2, 1) == []
    for key in ("tenant_leaks", "owner_leaks", "b_leaks"):
        envenenado = dict(iso)
        envenenado[key] = 1
        assert any(key in fuga for fuga in search_ext_data.check_isolation(envenenado, 2, 1))


def _resumen_limpio(n: int = 3) -> tuple[dict[str, Any], dict[str, Any]]:
    """Preparado y cálculo sintéticos y limpios con `n` casos."""
    cases = [
        {"id": f"q{i}", "grades": {"d1": 1}, "half": "selection" if i % 2 == 0 else "confirmation"}
        for i in range(n)
    ]
    prepared = {"cases": cases, "n_corpus": 10, "n_distractors": 9, "n_marked": 1, "smoke": True}
    iso = search_ext_data.zero_iso()
    iso.update(
        {
            "control_read": 2,
            "cross_tenant_reads": n,
            "cross_owner_reads": n,
            "b_queries": min(search_ext_data.N_B_PROBES, n),
            "b_results": 4,
        }
    )
    payload = {
        "meta": {"n_docs": 10, "index_s": 1.0, "search_s": 2.0, "rrf_k": 2},
        "iso": iso,
        "rows": [
            {
                "id": f"q{i}",
                "dense": ["d1"],
                "bm25": ["d1"],
                "fusion": ["d1"],
                "rerank": ["d1"],
                "ms": 100.0,
            }
            for i in range(n)
        ],
    }
    return prepared, payload


def test_resumen_publica_sin_umbral() -> None:
    """Todo aciertos con 0 fugas es passed con métricas por etapa y mitad."""
    prepared, payload = _resumen_limpio()
    estado, motivo, resumen = search_ext.summarize(prepared, payload)
    assert estado == "passed"
    assert "0 fugas" in motivo
    assert resumen["metrics"]["stages"]["rerank"]["all"]["recall"]["@5"]["rate"] == pytest.approx(
        1.0
    )
    assert resumen["corpus"]["smoke"] is True


def test_resumen_con_fuga_o_incompleto_es_duro() -> None:
    """Una fuga o filas de menos son fallo duro con su motivo."""
    prepared, payload = _resumen_limpio()
    sucio = dict(payload["iso"])
    sucio["b_leaks"] = 2
    estado, motivo, _ = search_ext.summarize(prepared, {**payload, "iso": sucio})
    assert estado == "hard_failed" and "b_leaks" in motivo
    estado, _, _ = search_ext.summarize(prepared, {**payload, "rows": payload["rows"][:-1]})
    assert estado == "hard_failed"


def test_nombres_de_informe_humo_y_final() -> None:
    """El humo lleva `smoke` (ignorado por Git); el final no."""
    humo = search_ext.result_paths(True)
    final = search_ext.result_paths(False)
    assert humo[0].name == f"search-miracl-smoke-{search_ext_data.SEARCH_MIRACL_DATE}.md"
    assert final[0].name == f"search-miracl-{search_ext_data.SEARCH_MIRACL_DATE}.md"


def test_informe_explica_dificultad_y_contaminacion() -> None:
    """El informe cita distractores, etiquetas humanas y el aviso de bge-m3."""
    prepared, payload = _resumen_limpio()
    _, _, resumen = search_ext.summarize(prepared, payload)
    texto = search_ext.render_report(resumen)
    for marca in ("333.333", "Etiquetas humanas", "bge-m3", "solo `dev`", "Wilson", "0 fugas"):
        assert marca in texto, marca


def test_calculo_sin_cargadores_de_conjuntos() -> None:
    """El cálculo del contenedor no importa cargadores de datasets ni LLM."""
    root = Path(__file__).resolve().parents[3] / "eval" / "phase1"
    forbidden = (
        "eval.external",
        "loaders",
        "snapshot_download",
        "litellm",
        "openai",
        "pyarrow",
    )
    for name in ("search_ext_compute.py", "search_ext_data.py"):
        source = (root / name).read_text(encoding="utf-8")
        for marker in forbidden:
            assert marker not in source, f"{name} menciona {marker}"


def test_etapa_sin_skynet_es_infra(tmp_path: Path) -> None:
    """Sin host no hay GPU: la etapa queda como infraestructura, sin red."""
    resultado = search_ext.run(tmp_path, None, timeout=10.0)
    assert resultado["state"] == "infra_error"
    assert (tmp_path / "search_miracl.json").is_file()


def test_sellados_bloquean_la_preparacion(monkeypatch: pytest.MonkeyPatch) -> None:
    """Con sellados, la preparación falla cerrada antes de tocar la red."""
    from eval.phase1 import datasets

    monkeypatch.setattr(datasets, "sealed_precheck", Mock(return_value=["sellado"]))
    with pytest.raises(datasets.SealedError):
        search_ext.prepare_miracl(search_ext_data.read_options({}))


def test_limpieza_retira_recursos_en_fallo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Si el cálculo falla, Qdrant, API y red se retiran igual (`finally`)."""
    from eval.phase1 import skynet

    retirados: list[str] = []

    monkeypatch.setattr(skynet, "create_network", lambda host, run_id: "red")
    monkeypatch.setattr(skynet, "run_qdrant", lambda host, run_id, red: "qdrant")
    monkeypatch.setattr(search_ext, "start_api", lambda host, run_id, red, q: "api")
    monkeypatch.setattr(search_ext, "copy_code", lambda host, api, log: None)
    monkeypatch.setattr(search_ext, "deploy_snapshot", lambda host: set())
    monkeypatch.setattr(search_ext, "wait_for_gpu", lambda host, fecha, log: None)
    monkeypatch.setattr(
        skynet, "stop_container", lambda host, nombre: retirados.append(f"stop:{nombre}")
    )
    monkeypatch.setattr(
        skynet, "remove_network", lambda host, nombre: retirados.append(f"red:{nombre}")
    )
    monkeypatch.setattr(search_ext, "wait_compute", Mock(side_effect=skynet.SkynetError("corte")))
    with pytest.raises(skynet.SkynetError):
        search_ext.run_remote("h", "run1", tmp_path, lambda mensaje: None, tmp_path / "x.log", 1.0)
    assert "stop:api" in retirados and "stop:qdrant" in retirados and "red:red" in retirados
