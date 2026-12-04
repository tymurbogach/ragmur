"""Etapa search_mldr R04: agrupación por documento y métricas dev/test.

El cálculo real sobre la RTX 5080 lo hace `search_ext_compute` sobre Skynet.
Aquí se prueba lo mismo en pequeño con datos inventados (sin datos reales en
Git): la regla de agrupación (el puesto del documento es el de su mejor
fragmento), los cortes hit@1/5/10/30, la separación entre `dev` y `test`, el
aislamiento duro y los contratos de la etapa.
"""

from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from eval.phase1.runner import STAGE_TIMEOUTS, STAGES

from eval.phase1 import search_ext_data, search_mldr, stages


def test_registro_en_runner_con_plazo() -> None:
    """La etapa existe con su plazo de 3 h (medido en el humo R04c)."""
    assert "search_mldr" in STAGES
    assert STAGE_TIMEOUTS["search_mldr"] == 10800.0
    assert stages.SEARCH_MLDR_TIMEOUT_FALLBACK == 10800.0
    assert search_mldr.SEARCH_MLDR_TIMEOUT == 10800.0


def test_agrupacion_mejor_fragmento_gana() -> None:
    """Dos fragmentos del mismo documento: el puesto es el del mejor (1º)."""
    fragmentos = ["d1", "d2", "d1", "d3"]
    assert search_ext_data.group_chunks_to_docs(fragmentos) == ["d1", "d2", "d3"]
    assert search_ext_data.recall_at_k(fragmentos, {"d1"}, 1) == pytest.approx(1.0)
    assert search_ext_data.recall_at_k(["d2", "d1"], {"d1"}, 1) == pytest.approx(0.0)
    assert search_ext_data.recall_at_k(["d2", "d1"], {"d1"}, 5) == pytest.approx(1.0)


def test_agrupacion_empates_no_inflan() -> None:
    """El mismo fragmento repetido (empate del buscador) cuenta una vez."""
    assert search_ext_data.group_chunks_to_docs(["rel", "rel", "x", "rel"]) == ["rel", "x"]
    assert search_ext_data.rr_at(["rel", "rel"], {"rel"}, 10) == pytest.approx(1.0)


def test_agrupacion_documento_ausente_no_puntua() -> None:
    """Un documento fuera de la lista no recibe ningún puesto inventado."""
    assert "ausente" not in search_ext_data.group_chunks_to_docs(["d1", "d2"])
    assert search_ext_data.recall_at_k(["d1", "d2"], {"ausente"}, 30) == pytest.approx(0.0)
    assert search_ext_data.rr_at(["d1", "d2"], {"ausente"}, 10) == pytest.approx(0.0)
    assert search_ext_data.ndcg_at_k(["d1", "d2"], {"ausente": 1}, 10) == pytest.approx(0.0)


def test_hit1_mide_el_primer_puesto() -> None:
    """Acierto en el puesto 2: hit@1 falla y hit@5 acierta (un positivo)."""
    filas = [{"id": "mldr-es-dev:q1", "dense": ["x", "rel"], "ms": 50.0}]
    notas = {"mldr-es-dev:q1": {"rel": 1}}
    mitades = {"mldr-es-dev:q1": "selection"}
    resumen = search_ext_data.summarize_rows(filas, notas, mitades, search_mldr.HIT_AT)
    denso = resumen["stages"]["dense"]["all"]["recall"]
    assert denso["@1"]["rate"] == pytest.approx(0.0)
    assert denso["@5"]["rate"] == pytest.approx(1.0)
    assert resumen["stages"]["dense"]["all"]["mrr10"] == pytest.approx(0.5)


def _resumen_limpio() -> tuple[dict[str, Any], dict[str, Any]]:
    """Preparado y cálculo sintéticos y limpios: 2 dev + 2 test."""
    casos = [
        {"id": "mldr-es-dev:q1", "grades": {"d1": 1}, "half": "selection", "split": "dev"},
        {"id": "mldr-es-dev:q2", "grades": {"d2": 1}, "half": "confirmation", "split": "dev"},
        {"id": "mldr-es-test:q3", "grades": {"d3": 1}, "half": "selection", "split": "test"},
        {"id": "mldr-es-test:q4", "grades": {"d4": 1}, "half": "confirmation", "split": "test"},
    ]
    preparado = {
        "cases": casos,
        "n_corpus": 10,
        "n_distractors": 6,
        "n_marked": 4,
        "smoke": True,
    }
    iso = search_ext_data.zero_iso()
    iso.update(
        {
            "control_read": 2,
            "cross_tenant_reads": 4,
            "cross_owner_reads": 4,
            "b_queries": min(search_ext_data.N_B_PROBES, 4),
            "b_results": 4,
        }
    )
    filas = [
        {
            "id": caso["id"],
            "dense": [doc],
            "bm25": [doc],
            "fusion": [doc],
            "rerank": [doc],
            "ms": 100.0,
        }
        for caso, doc in zip(casos, ["d1", "d2", "d3", "d4"], strict=True)
    ]
    carga = {
        "meta": {"n_docs": 10, "index_s": 1.0, "search_s": 2.0, "rrf_k": 60},
        "iso": iso,
        "rows": filas,
    }
    return preparado, carga


def test_resumen_separa_dev_y_test() -> None:
    """Todo aciertos con 0 fugas: passed con métricas dev y test aparte."""
    preparado, carga = _resumen_limpio()
    estado, motivo, resumen = search_mldr.summarize(preparado, carga)
    assert estado == "passed"
    assert "0 fugas" in motivo and "2 dev + 2 test" in motivo
    assert resumen["corpus"]["n_dev"] == 2 and resumen["corpus"]["n_test"] == 2
    for split in ("dev", "test"):
        rerank = resumen["metrics"][split]["stages"]["rerank"]["all"]["recall"]
        assert rerank["@1"]["rate"] == pytest.approx(1.0)
        assert rerank["@1"]["n"] == 2
    assert resumen["metrics"]["dev"]["stages"]["dense"]["selection"]["n"] == 1
    assert resumen["metrics"]["dev"]["stages"]["dense"]["confirmation"]["n"] == 1


def test_resumen_con_test_vacio_no_rompe() -> None:
    """El humo solo-dev deja test a cero sin romper el informe."""
    preparado, carga = _resumen_limpio()
    preparado["cases"] = [c for c in preparado["cases"] if c["split"] == "dev"]
    carga["rows"] = [r for r in carga["rows"] if str(r["id"]).startswith("mldr-es-dev:")]
    carga["iso"] = {**carga["iso"], "b_queries": min(search_ext_data.N_B_PROBES, 2)}
    estado, _, resumen = search_mldr.summarize(preparado, carga)
    assert estado == "passed"
    assert resumen["metrics"]["test"]["n_cases"] == 0
    assert resumen["corpus"]["n_test"] == 0


def test_resumen_con_fuga_o_incompleto_es_duro() -> None:
    """Una fuga o filas de menos son fallo duro con su motivo."""
    preparado, carga = _resumen_limpio()
    sucio = dict(carga["iso"])
    sucio["tenant_leaks"] = 1
    estado, motivo, _ = search_mldr.summarize(preparado, {**carga, "iso": sucio})
    assert estado == "hard_failed" and "tenant_leaks" in motivo
    estado, _, _ = search_mldr.summarize(preparado, {**carga, "rows": carga["rows"][:-1]})
    assert estado == "hard_failed"


def test_filas_fuera_de_dev_y_test_fallan() -> None:
    """Una fila sin partición conocida es fallo duro, no se ignora."""
    preparado, carga = _resumen_limpio()
    preparado["cases"] = [
        {**preparado["cases"][0], "id": "mldr-es-otro:q9", "split": "otro"},
        *preparado["cases"][1:],
    ]
    filas = [{**carga["rows"][0], "id": "mldr-es-otro:q9"}, *carga["rows"][1:]]
    estado, motivo, _ = search_mldr.summarize(preparado, {**carga, "rows": filas})
    assert estado == "hard_failed"
    assert "dev y test" in motivo


def test_subconjunto_completo_cubre_todo_el_corpus() -> None:
    """El examen completo ingiere TODOS los documentos: sin ruido exterior."""
    casos = [
        search_ext_data.make_case(f"mldr-es-dev:q{i}", f"pregunta {i}", {f"d{i}": 1})
        for i in range(1, 6)
    ]
    ids = {f"d{i}" for i in range(1, 11)}
    subconjunto = search_ext_data.build_subset(casos, ids, 5, seed=7, max_queries=0)
    assert set(subconjunto.corpus_ids) == ids
    assert subconjunto.noise_ids == ()
    assert len(subconjunto.marked_ids) == 5


def test_nombres_de_informe_humo_y_final() -> None:
    """El humo lleva `smoke`; el final no."""
    humo = search_mldr.result_paths(True)
    final = search_mldr.result_paths(False)
    assert humo[0].name == f"search-mldr-smoke-{search_ext_data.SEARCH_MLDR_DATE}.md"
    assert final[0].name == f"search-mldr-{search_ext_data.SEARCH_MLDR_DATE}.md"


def test_informe_explica_documentos_y_contaminacion() -> None:
    """El informe cita la agrupación, hit@1, Wilson, train y 0 fugas."""
    _, _, resumen = search_mldr.summarize(*_resumen_limpio())
    texto = search_mldr.render_report(resumen)
    for marca in (
        "MEJOR fragmento",
        "hit@1",
        "Wilson",
        "solo `dev` y `test`, nunca `train`",
        "0 fugas",
        "documentos enteros",
    ):
        assert marca in texto, marca


def test_etapa_sin_skynet_es_infra(tmp_path: Path) -> None:
    """Sin host no hay GPU: la etapa queda como infraestructura, sin red."""
    resultado = search_mldr.run(tmp_path, None, timeout=10.0)
    assert resultado["state"] == "infra_error"
    assert (tmp_path / "search_mldr.json").is_file()


def test_sellados_bloquean_la_preparacion(monkeypatch: pytest.MonkeyPatch) -> None:
    """Con sellados, la preparación falla cerrada antes de tocar la red."""
    from eval.phase1 import datasets

    monkeypatch.setattr(datasets, "sealed_precheck", Mock(return_value=["sellado"]))
    with pytest.raises(datasets.SealedError):
        search_mldr.prepare_mldr(search_ext_data.read_options({}))
