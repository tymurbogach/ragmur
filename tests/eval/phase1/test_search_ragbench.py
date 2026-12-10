"""Etapa search_ragbench M04: texto de cada artículo, secciones y métricas.

El cálculo real sobre la RTX 5080 lo hace `search_ext_compute` sobre Skynet.
Aquí se prueba en pequeño con datos inventados (sin datos reales en Git): la
composición del texto (tablas en su sitio, sin imágenes), los finales de
sección, los señuelos de secciones de oro, las métricas por documento y por
sección, el desglose por origen y tipo, el aislamiento duro y los contratos
de la etapa.
"""

import gzip
import json
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from eval.phase1.nli_data import half_of
from eval.phase1.runner import STAGE_TIMEOUTS, STAGES

from eval.external import loaders, registry
from eval.phase1 import datasets, search_ext_data, search_ragbench, stages


def test_registro_en_runner_con_plazo_de_menos_de_2_h() -> None:
    """La etapa existe y su plazo queda por debajo de 2 h (regla del ciclo M)."""
    assert "search_ragbench" in STAGES
    assert STAGE_TIMEOUTS["search_ragbench"] == search_ragbench.SEARCH_RAGBENCH_TIMEOUT
    assert stages.SEARCH_RAGBENCH_TIMEOUT_FALLBACK == search_ragbench.SEARCH_RAGBENCH_TIMEOUT
    assert search_ragbench.SEARCH_RAGBENCH_TIMEOUT < 7200.0


def test_registro_lleva_preguntas_y_etiquetas() -> None:
    """`ensure()` cubre `queries.json` y `qrels.json` de Open RAGBench."""
    paths = {entry.relative_path for entry in registry.REGISTRY}
    assert "open_ragbench/pdf/arxiv/queries.json" in paths
    assert "open_ragbench/pdf/arxiv/qrels.json" in paths


def test_texto_de_seccion_pone_tablas_y_quita_imagenes() -> None:
    """Tabla en su marcador, imagen fuera (también la suelta) y saltos `\\n`."""
    suelta = "![img-9.jpeg](img-9.jpeg)"
    text = f"# T\r\nantes ![table_0](table_0) medio ![img-0.jpeg](img-0.jpeg) {suelta}"
    out, tables, images = search_ragbench.section_text(
        text, (("table_0", "| a | b |"),), ("img-0.jpeg",)
    )
    assert "| a | b |" in out and "table_0" not in out
    assert "img-" not in out and "\r" not in out
    assert (tables, images) == (1, 2)


def test_tabla_sin_marcador_va_al_final() -> None:
    """Una tabla sin marcador no se pierde: va al final de la sección."""
    out, tables, _ = search_ragbench.section_text("# T\ntexto", (("table_1", "| x |"),), ())
    assert out.endswith("| x |") and tables == 1


def test_articulo_cubre_el_texto_con_sus_secciones() -> None:
    """Título delante de la sección 0 y finales que cubren el texto entero."""
    text, ends, _, _ = search_ragbench.compose_paper(
        "Un título", [("# A\nuno", (), ()), ("# B\ndos", (), ())]
    )
    assert text.startswith("Un título\n\n# A")
    assert ends[-1] == len(text)
    slices = search_ext_data.section_slices(text, ends)
    assert [ordinal for ordinal, _ in slices] == [0, 1]
    assert "uno" in slices[0][1] and "dos" not in slices[0][1]
    assert slices[1][1] == "# B\ndos"


def test_seccion_vacia_falla_cerrada() -> None:
    """Una sección que queda vacía (solo una imagen) es un error, no un hueco."""
    with pytest.raises(ValueError, match="vacía"):
        search_ragbench.compose_paper("", [("![img-0.jpeg](img-0.jpeg)", (), ("img-0.jpeg",))])


def test_cortes_de_seccion_invalidos_fallan() -> None:
    """Finales que no cubren el texto o que no crecen fallan cerrados."""
    with pytest.raises(ValueError, match="cubren"):
        search_ext_data.section_slices("abcdef", [3])
    with pytest.raises(ValueError, match="vacía"):
        search_ext_data.section_slices("abcdef", [3, 3, 6])


def test_senuelo_copia_solo_las_secciones_de_oro() -> None:
    """El señuelo de un artículo marcado son sus secciones de oro, en orden."""
    text, ends, _, _ = search_ragbench.compose_paper(
        "", [("# A\nuno", (), ()), ("# B\ndos", (), ()), ("# C\ntres", (), ())]
    )
    decoys = search_ragbench.gold_section_texts(
        ["p1#2", "p1#0", "p1#2", "p2#0"], {"p1"}, {"p1": text}, {"p1": ends}
    )
    assert decoys == {"p1": "# A\nuno\n\n# C\ntres"}


def _row(case_id: str, docs: list[str], sections: list[str]) -> dict[str, Any]:
    """Fila de cálculo con la misma lista en las cuatro etapas."""
    row: dict[str, Any] = {"id": case_id, "ms": 40.0}
    for stage in search_ext_data.STAGES_4:
        row[stage] = list(docs)
        row[f"{stage}_sections"] = list(sections)
    return row


def _resumen_limpio() -> tuple[dict[str, Any], dict[str, Any]]:
    """Preparado y cálculo sintéticos y limpios: 2 preguntas, 2 orígenes."""
    casos = [
        {
            "id": "open-ragbench:q1",
            "grades": {"p1": 1},
            "half": "selection",
            "section": "p1#2",
            "source": "text",
            "query_type": "extractive",
        },
        {
            "id": "open-ragbench:q2",
            "grades": {"p2": 1},
            "half": "confirmation",
            "section": "p2#0",
            "source": "text-table",
            "query_type": "abstractive",
        },
    ]
    preparado = {
        "cases": casos,
        "n_corpus": 5,
        "n_distractors": 3,
        "n_marked": 2,
        "smoke": True,
        "corpus_sha256": "abc",
    }
    iso = search_ext_data.zero_iso()
    iso.update(
        {
            "control_read": 2,
            "cross_tenant_reads": 2,
            "cross_owner_reads": 2,
            "b_queries": min(search_ext_data.N_B_PROBES, 2),
            "b_results": 4,
        }
    )
    filas = [
        # q1: documento en 1º, sección de oro en 2º puesto.
        _row("open-ragbench:q1", ["p1", "p3"], ["p1#0", "p1#2", "p3#1"]),
        # q2: documento y sección en 1º.
        _row("open-ragbench:q2", ["p2"], ["p2#0"]),
    ]
    carga = {
        "meta": {"n_docs": 5, "index_s": 1.0, "search_s": 2.0, "rrf_k": 60},
        "iso": iso,
        "rows": filas,
    }
    return preparado, carga


def test_resumen_mide_documento_y_seccion_por_mitad() -> None:
    """Limpio: passed con documento y sección aparte, y mitades separadas."""
    estado, motivo, resumen = search_ragbench.summarize(*_resumen_limpio())
    assert estado == "passed"
    assert "0 fugas" in motivo and "2 preguntas" in motivo
    documento = resumen["metrics"]["document"]["stages"]["rerank"]["all"]["recall"]
    seccion = resumen["metrics"]["section"]["stages"]["rerank"]["all"]["recall"]
    assert documento["@1"]["rate"] == pytest.approx(1.0)
    assert seccion["@1"]["rate"] == pytest.approx(0.5)
    assert seccion["@5"]["rate"] == pytest.approx(1.0)
    assert set(seccion["@1"]) == {"rate", "n", "wilson_lo", "wilson_hi"}
    assert resumen["metrics"]["section"]["stages"]["fusion"]["selection"]["n"] == 1
    assert resumen["metrics"]["section"]["stages"]["fusion"]["confirmation"]["n"] == 1
    assert resumen["corpus"]["n_selection"] == 1 and resumen["corpus"]["n_confirmation"] == 1


def test_desglose_por_origen_y_tipo_solo_fusion_y_reordenador() -> None:
    """El desglose trae cada valor con su n y solo fusión y reordenador."""
    _, _, resumen = search_ragbench.summarize(*_resumen_limpio())
    origen = resumen["breakdown"]["section"]["source"]
    assert set(origen) == {"text", "text-table"}
    assert origen["text"]["n"] == 1
    assert set(origen["text"]["stages"]) == {"fusion", "rerank"}
    assert origen["text"]["stages"]["rerank"]["all"]["recall"]["@1"]["rate"] == pytest.approx(0.0)
    assert origen["text-table"]["stages"]["fusion"]["all"]["recall"]["@30"]["rate"] == 1.0
    tipo = resumen["breakdown"]["document"]["query_type"]
    assert set(tipo) == {"abstractive", "extractive"}


def test_resumen_con_fuga_incompleto_o_sin_secciones_es_duro() -> None:
    """Fuga, filas de menos, documentos distintos o filas sin secciones: duro."""
    preparado, carga = _resumen_limpio()
    sucio = dict(carga["iso"])
    sucio["owner_leaks"] = 1
    estado, motivo, _ = search_ragbench.summarize(preparado, {**carga, "iso": sucio})
    assert estado == "hard_failed" and "owner_leaks" in motivo
    estado, _, _ = search_ragbench.summarize(preparado, {**carga, "rows": carga["rows"][:-1]})
    assert estado == "hard_failed"
    carga_docs = {**carga, "meta": {**carga["meta"], "n_docs": 99}}
    estado, motivo, _ = search_ragbench.summarize(preparado, carga_docs)
    assert estado == "hard_failed" and "documentos" in motivo
    sin_secciones = [dict(row) for row in carga["rows"]]
    del sin_secciones[0]["rerank_sections"]
    estado, motivo, _ = search_ragbench.summarize(preparado, {**carga, "rows": sin_secciones})
    assert estado == "hard_failed" and "secciones" in motivo


def test_seccion_acertada_con_documento_fallado_es_incoherente() -> None:
    """Si la sección sale y su artículo no, el instrumento está roto: duro."""
    preparado, carga = _resumen_limpio()
    filas = [dict(row) for row in carga["rows"]]
    filas[1]["fusion"] = ["p9"]
    estado, motivo, _ = search_ragbench.summarize(preparado, {**carga, "rows": filas})
    assert estado == "hard_failed" and "incoherentes" in motivo


def test_informe_explica_terminos_origen_y_techo() -> None:
    """El informe cita sección, hit@k, Wilson, el LLM generador y el techo @30."""
    _, _, resumen = search_ragbench.summarize(*_resumen_limpio())
    texto = search_ragbench.render_report(resumen)
    for marca in (
        "HUMO",
        "SECCIÓN",
        "hit@k",
        "Wilson",
        "inglés",
        "gpt-4o-mini",
        "no son humanas",
        "@30 es",
        "igual al @10",
        "selección o en confirmación",
        "0 fugas",
        "CC BY-NC 4.0",
        "No consta",
        "text-table",
        "extractive",
    ):
        assert marca in texto, marca


def test_nombres_de_informe_humo_y_final() -> None:
    """El humo lleva `smoke` en el nombre; el final no."""
    humo, _ = search_ragbench.result_paths(True)
    final, final_json = search_ragbench.result_paths(False)
    fecha = search_ragbench.SEARCH_RAGBENCH_DATE
    assert humo.name == f"search-ragbench-smoke-{fecha}.md"
    assert final.name == f"search-ragbench-{fecha}.md"
    assert final_json.name == f"search-ragbench-{fecha}.json"


def test_etapa_sin_skynet_es_infra(tmp_path: Path) -> None:
    """Sin host no hay GPU: la etapa queda como infraestructura, sin red."""
    resultado = search_ragbench.run(tmp_path, None, timeout=10.0)
    assert resultado["state"] == "infra_error"
    assert (tmp_path / "search_ragbench.json").is_file()


def test_sellados_bloquean_la_preparacion(monkeypatch: pytest.MonkeyPatch) -> None:
    """Con sellados, la preparación falla cerrada antes de leer nada."""
    monkeypatch.setattr(datasets, "sealed_precheck", Mock(return_value=["sellado"]))
    with pytest.raises(datasets.SealedError):
        search_ragbench.prepare_ragbench(search_ext_data.read_options({}))


def _write(path: Path, payload: Any) -> None:
    """Escribe un JSON inventado creando sus carpetas."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _fake_root(tmp_path: Path) -> Path:
    """Raíz inventada: 4 artículos (uno sin secciones) y 3 preguntas."""
    base = tmp_path / "datos" / "open_ragbench" / "pdf" / "arxiv"
    for number in range(1, 4):
        _write(
            base / "corpus" / f"p{number}.json",
            {
                "id": f"p{number}",
                "title": f"Titulo {number}",
                "abstract": "resumen",
                "sections": [
                    {"section_id": 0, "text": "# A\nuno", "tables": {}, "images": {}},
                    {
                        "section_id": 1,
                        "text": "# B\n![table_0](table_0)\n![img-0.jpeg](img-0.jpeg)",
                        "tables": {"table_0": "| t |"},
                        "images": {"img-0.jpeg": "QkFTRTY0"},
                    },
                ],
            },
        )
    _write(
        base / "corpus" / "p4.json",
        {"id": "p4", "title": "Sin secciones", "abstract": "solo resumen", "sections": []},
    )
    _write(
        base / "queries.json",
        {
            "qa": {"query": "pregunta a", "type": "extractive", "source": "text"},
            "qb": {"query": "pregunta b", "type": "abstractive", "source": "text-table"},
            "qc": {"query": "pregunta c", "type": "extractive", "source": "text-image"},
        },
    )
    _write(
        base / "qrels.json",
        {
            "qa": {"doc_id": "p1", "section_id": 0},
            "qb": {"doc_id": "p1", "section_id": 1},
            "qc": {"doc_id": "p2", "section_id": 1},
        },
    )
    return tmp_path / "datos"


def _prepare(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> Any:
    """Prepara con la raíz inventada y devuelve las notas y el preparado."""
    root = _fake_root(tmp_path)
    monkeypatch.setattr(loaders, "default_root", Mock(return_value=root))
    monkeypatch.setattr(registry, "ensure", Mock(return_value=None))
    monkeypatch.setattr(datasets, "sealed_precheck", Mock(return_value=[]))
    monkeypatch.setattr(datasets, "PREPARED_DIR", tmp_path / "prepared")
    _, digest = loaders.open_ragbench_corpus_digest(root)
    monkeypatch.setattr(search_ragbench, "N_RAGBENCH_DOCS", 4)
    monkeypatch.setattr(search_ragbench, "RAGBENCH_CORPUS_SHA256", digest)
    _, notes = search_ragbench.prepare_ragbench(search_ext_data.read_options(env))
    with gzip.open(
        tmp_path / "prepared" / search_ragbench.RAGBENCH_PREPARED_NAME, "rt", encoding="utf-8"
    ) as stream:
        return notes, json.load(stream)


def test_preparacion_de_humo_con_datos_inventados(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Humo: 2 preguntas por id, secciones, señuelos de oro y nada de base64."""
    notes, payload = _prepare(
        tmp_path,
        monkeypatch,
        {"RAGMUR_SEARCH_EXT_QUERIES": "2", "RAGMUR_SEARCH_EXT_DISTRACTORS": "1"},
    )
    assert payload["meta"]["smoke"] is True
    assert [case["id"] for case in payload["cases"]] == ["open-ragbench:qa", "open-ragbench:qb"]
    for case in payload["cases"]:
        assert case["half"] == half_of(case["id"])
        assert case["relevant_ids"] == ["p1"] and case["grades"] == {"p1": 1}
    assert payload["cases"][1]["section"] == "p1#1"
    assert payload["cases"][1]["source"] == "text-table"
    passages = {entry["doc_id"]: entry for entry in payload["passages"]}
    assert len(passages) == 2 and "p1" in passages
    for entry in passages.values():
        assert entry["title"] == ""
        assert entry["section_ends"][-1] == len(entry["text"])
    assert "| t |" in passages["p1"]["text"]
    assert payload["marked"] == ["p1"]
    assert passages["p1"]["decoy_text"] == "Titulo 1\n\n# A\nuno\n\n# B\n| t |"
    raw = json.dumps(payload)
    assert "QkFTRTY0" not in raw and "img-0" not in raw
    assert notes["n_cases"] == 2 and notes["tables_inlined"] == 3


def test_preparacion_sin_secciones_usa_el_resumen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un artículo sin secciones entra con su resumen como sección 0."""
    notes, payload = _prepare(
        tmp_path,
        monkeypatch,
        {"RAGMUR_SEARCH_EXT_QUERIES": "3", "RAGMUR_SEARCH_EXT_DISTRACTORS": "9"},
    )
    passages = {entry["doc_id"]: entry for entry in payload["passages"]}
    assert set(passages) == {"p1", "p2", "p3", "p4"}
    assert passages["p4"]["text"] == "Sin secciones\n\nsolo resumen"
    assert passages["p4"]["section_ends"] == [len(passages["p4"]["text"])]
    assert notes["abstract_only"] == 1


def test_examen_completo_exige_todas_las_preguntas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sin opciones es el examen completo: con 3 preguntas falla cerrado."""
    with pytest.raises(ValueError, match="3045"):
        _prepare(tmp_path, monkeypatch, {})


def test_corpus_distinto_falla_cerrado(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Si la huella del corpus no es la medida, no se prepara nada."""
    root = _fake_root(tmp_path)
    monkeypatch.setattr(loaders, "default_root", Mock(return_value=root))
    monkeypatch.setattr(registry, "ensure", Mock(return_value=None))
    monkeypatch.setattr(datasets, "sealed_precheck", Mock(return_value=[]))
    with pytest.raises(ValueError, match="huella"):
        search_ragbench.prepare_ragbench(search_ext_data.read_options({}))
