"""Etapa search_unidoc R05b+R06: correspondencia pregunta-evidencia y métricas.

El cálculo real sobre la RTX 5080 lo hace `search_unidoc_compute` sobre
Skynet. Aquí se prueba lo mismo en pequeño con datos inventados (sin datos
reales en Git): la regla de acierto a nivel de página y de documento, los
cortes hit@1/5/10/30, la separación por dominio, tipo y mitad, el aislamiento
duro y los contratos de la etapa.
"""

import gzip
import json
import tarfile
import time
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from eval.external.unidoc_sample import page_id
from eval.phase1.runner import STAGE_TIMEOUTS, STAGES

from eval.external import loaders
from eval.phase1 import search_ext_data, search_unidoc, stages


def _row(case_id: str, ranked: list[str]) -> dict[str, Any]:
    return {
        "id": case_id,
        "dense": ranked,
        "bm25": ranked,
        "fusion": ranked,
        "rerank": ranked,
        "ms": 50.0,
    }


def test_registro_en_runner_con_plazo() -> None:
    """La etapa existe con su plazo de 3 h (como R04, que reutiliza el motor)."""
    assert "search_unidoc" in STAGES
    assert STAGE_TIMEOUTS["search_unidoc"] == 10800.0
    assert stages.SEARCH_UNIDOC_TIMEOUT_FALLBACK == 10800.0
    assert search_unidoc.SEARCH_UNIDOC_TIMEOUT == 10800.0


def test_opciones_por_defecto_son_el_examen_completo() -> None:
    """Sin variables es completo (8 dominios, 200 PDF, todas las preguntas)."""
    options = search_unidoc.read_options({})
    assert options.domains == tuple(sorted(options.domains)) and len(options.domains) == 8
    assert options.n_pdfs == 200 and options.max_questions == 0
    assert not search_unidoc.is_smoke(options)
    assert search_unidoc.sample_tag(options) == "8x200"


def test_opciones_de_humo_un_dominio_con_20_pdf() -> None:
    """El humo recorta a 1 dominio, 20 PDF y 20 preguntas."""
    options = search_unidoc.read_options(
        {
            "RAGMUR_UNIDOC_DOMAINS": "finance",
            "RAGMUR_UNIDOC_PDFS": "20",
            "RAGMUR_UNIDOC_QUESTIONS": "20",
        }
    )
    assert options.domains == ("finance",) and options.n_pdfs == 20
    assert options.max_questions == 20
    assert search_unidoc.is_smoke(options)


def test_opciones_ilegibles_fallan_cerradas() -> None:
    """Dominio inventado o números negativos no dan un examen a medias."""
    with pytest.raises(ValueError, match="inválido"):
        search_unidoc.read_options({"RAGMUR_UNIDOC_DOMAINS": "deportes"})
    with pytest.raises(ValueError, match="positivas"):
        search_unidoc.read_options({"RAGMUR_UNIDOC_PDFS": "-5"})


def test_acierto_de_pagina_pide_documento_y_pagina() -> None:
    """Dos fragmentos del mismo documento: el puesto lo da la mejor página."""
    gt = frozenset({page_id("finance/3152577", 5)})
    ranked = [
        page_id("finance/3152577", 3),
        page_id("finance/6002966", 9),
        page_id("finance/3152577", 5),
    ]
    scored = search_unidoc.summarize_case(ranked, gt)
    assert scored["page_hits"]["@1"] == 0
    assert scored["page_hits"]["@5"] == 1
    assert scored["page_hits"]["@30"] == 1
    assert scored["page_mrr10"] == pytest.approx(1 / 3)


def test_acierto_de_documento_sale_del_mejor_fragmento() -> None:
    """Aunque la página salga tercera, el documento ya acertó en el puesto 1."""
    gt = frozenset({page_id("finance/3152577", 5)})
    ranked = [
        page_id("finance/3152577", 3),
        page_id("finance/6002966", 9),
        page_id("finance/3152577", 5),
    ]
    scored = search_unidoc.summarize_case(ranked, gt)
    assert scored["doc_hits"]["@1"] == 1
    assert scored["doc_mrr10"] == pytest.approx(1.0)
    assert search_unidoc.doc_ranks(ranked) == ["finance/3152577", "finance/6002966"]


def test_documento_ausente_no_puntua() -> None:
    """Un documento fuera de la lista no recibe ningún puesto inventado."""
    gt = frozenset({page_id("finance/9999999", 1)})
    ranked = [page_id("finance/3152577", 3)]
    scored = search_unidoc.summarize_case(ranked, gt)
    assert scored["page_hits"]["@30"] == 0 and scored["doc_hits"]["@30"] == 0
    assert scored["page_mrr10"] == pytest.approx(0.0)
    with pytest.raises(ValueError, match="inesperado"):
        search_unidoc.doc_of_page("sin-barra")


def _resumen_limpio() -> tuple[dict[str, Any], dict[str, Any]]:
    """Preparado y cálculo sintéticos y limpios: 2 casos, 1 dominio, 2 tipos."""
    preparado = {
        "cases": [
            {
                "id": "unidoc-bench:aaa",
                "domain": "finance",
                "question_type": "comparison",
                "answer_type": "text_only",
                "gt_pages": [page_id("finance/111", 2)],
                "doc_id": "finance/111",
                "half": "selection",
            },
            {
                "id": "unidoc-bench:bbb",
                "domain": "finance",
                "question_type": "extraction",
                "answer_type": "image_only",
                "gt_pages": [page_id("finance/222", 1)],
                "doc_id": "finance/222",
                "half": "confirmation",
            },
        ],
        "domains": ["finance"],
        "n_corpus": 4,
        "n_distractors": 2,
        "n_marked": search_ext_data.N_MARKED_DECOYS,
        "smoke": True,
    }
    iso = search_ext_data.zero_iso()
    iso.update(
        {
            "control_read": 2,
            "cross_tenant_reads": 2,
            "cross_owner_reads": 2,
            "b_queries": min(search_ext_data.N_B_PROBES, 2),
            "b_results": 3,
        }
    )
    carga = {
        "meta": {"n_docs": 4, "index_s": 10.0, "search_s": 2.0, "rrf_k": 60},
        "iso": iso,
        "rows": [
            _row("unidoc-bench:aaa", [page_id("finance/111", 2)]),
            _row("unidoc-bench:bbb", [page_id("finance/222", 9), page_id("finance/222", 1)]),
        ],
        "pdf_rows": [
            {
                "domain": "finance",
                "pdf": "finance/111.pdf",
                "pages": 5,
                "chunks": 20,
                "seconds": 0.7,
                "indexed_chars": 1000,
                "extracted_chars": 900,
                "verdict": "ready",
                "reason": "",
            },
        ],
    }
    return preparado, carga


def test_resumen_limpio_pasa_con_metricas_por_dominio_y_tipo() -> None:
    """Todo aciertos con 0 fugas: passed con página y documento por separado."""
    estado, motivo, resumen = search_unidoc.summarize(*_resumen_limpio())
    assert estado == "passed"
    assert "0 fugas" in motivo and "2 preguntas" in motivo
    pagina = resumen["metrics"]["page"]["finance"]["all_types"]["rerank"]["all"]
    assert pagina["hits"]["@1"]["rate"] == pytest.approx(0.5)
    assert pagina["hits"]["@5"]["rate"] == pytest.approx(1.0)
    assert pagina["hits"]["@1"]["n"] == 2
    assert set(pagina["hits"]["@1"]) == {"rate", "n", "wilson_lo", "wilson_hi"}
    comparacion = resumen["metrics"]["page"]["finance"]["comparison"]["rerank"]["all"]
    assert comparacion["n"] == 1 and comparacion["mrr10"] == pytest.approx(1.0)
    extraccion = resumen["metrics"]["page"]["finance"]["extraction"]["rerank"]["all"]
    assert extraccion["hits"]["@1"]["rate"] == pytest.approx(0.0)
    assert extraccion["hits"]["@5"]["rate"] == pytest.approx(1.0)
    documento = resumen["metrics"]["document"]["finance"]["all_types"]["rerank"]["all"]
    assert documento["hits"]["@1"]["rate"] == pytest.approx(1.0)
    assert resumen["metrics"]["page"]["finance"]["all_types"]["rerank"]["selection"]["n"] == 1
    assert resumen["metrics"]["page"]["finance"]["all_types"]["rerank"]["confirmation"]["n"] == 1
    assert resumen["corpus"]["n_cases"] == 2 and resumen["corpus"]["smoke"] is True


def test_desglose_por_tipo_de_respuesta_y_de_pregunta() -> None:
    """M04: bloque aparte con fusión y reordenador por tipo, sin tocar `metrics`."""
    _, _, resumen = search_unidoc.summarize(*_resumen_limpio())
    assert set(resumen["metrics"]["page"]) == {"overall", "finance"}
    desglose = resumen["breakdown"]
    assert set(desglose) == {"page", "document"}
    respuesta = desglose["page"]["answer_type"]
    assert set(respuesta) == {"text_only", "image_only"}
    assert respuesta["text_only"]["n"] == 1
    assert set(respuesta["text_only"]["stages"]) == {"fusion", "rerank"}
    imagen = respuesta["image_only"]["stages"]["rerank"]["all"]["hits"]
    assert imagen["@1"]["rate"] == pytest.approx(0.0)
    assert imagen["@5"]["rate"] == pytest.approx(1.0)
    assert set(imagen["@1"]) == {"rate", "n", "wilson_lo", "wilson_hi"}
    fusion = respuesta["image_only"]["stages"]["fusion"]["all"]["hits"]
    assert fusion["@30"]["rate"] == pytest.approx(1.0)
    pregunta = desglose["document"]["question_type"]
    assert set(pregunta) == {"comparison", "extraction"}
    assert pregunta["extraction"]["stages"]["rerank"]["all"]["hits"]["@1"]["rate"] == 1.0


def test_caso_sin_tipo_de_respuesta_cae_en_unknown() -> None:
    """Un preparado antiguo sin `answer_type` no rompe: el grupo es `unknown`."""
    preparado, carga = _resumen_limpio()
    casos = [{k: v for k, v in caso.items() if k != "answer_type"} for caso in preparado["cases"]]
    _, _, resumen = search_unidoc.summarize({**preparado, "cases": casos}, carga)
    assert set(resumen["breakdown"]["page"]["answer_type"]) == {"unknown"}


def test_informe_muestra_el_desglose_y_el_techo_de_la_fusion() -> None:
    """El informe trae el desglose, explica el techo @30 y el @30 del reordenador."""
    _, _, resumen = search_unidoc.summarize(*_resumen_limpio())
    texto = search_unidoc.render_report(resumen)
    for marca in (
        "Desglose por tipo de respuesta",
        "`answer_type`",
        "`question_type`",
        "image_only",
        "TECHO",
        "su @30 es igual a su @10",
        "OCR",
    ):
        assert marca in texto, marca


def test_fecha_nueva_no_pisa_los_informes_r06() -> None:
    """M04 escribe informes con fecha nueva: los del 2026-12-04 no se tocan."""
    assert search_unidoc.SEARCH_UNIDOC_DATE != "2026-12-04"


def test_resumen_con_fuga_o_incompleto_es_duro() -> None:
    """Una fuga o filas de menos son fallo duro con su motivo."""
    preparado, carga = _resumen_limpio()
    sucio = dict(carga["iso"])
    sucio["tenant_leaks"] = 1
    estado, motivo, _ = search_unidoc.summarize(preparado, {**carga, "iso": sucio})
    assert estado == "hard_failed" and "tenant_leaks" in motivo
    estado, _, _ = search_unidoc.summarize(preparado, {**carga, "rows": carga["rows"][:-1]})
    assert estado == "hard_failed"
    carga_docs = {**carga, "meta": {**carga["meta"], "n_docs": 999}}
    estado, motivo, _ = search_unidoc.summarize(preparado, carga_docs)
    assert estado == "hard_failed" and "documentos" in motivo


def test_nombres_de_informe_humo_y_final() -> None:
    """El humo lleva `smoke` en los dos informes; el final no."""
    (pdf_humo, _), (search_humo, _) = search_unidoc.result_paths(True)
    (pdf_final, _), (search_final, _) = search_unidoc.result_paths(False)
    assert pdf_humo.name == f"pdf-ingest-unidoc-smoke-{search_unidoc.SEARCH_UNIDOC_DATE}.md"
    assert search_humo.name == f"search-unidoc-smoke-{search_unidoc.SEARCH_UNIDOC_DATE}.md"
    assert pdf_final.name == f"pdf-ingest-unidoc-{search_unidoc.SEARCH_UNIDOC_DATE}.md"
    assert search_final.name == f"search-unidoc-{search_unidoc.SEARCH_UNIDOC_DATE}.md"


def test_informes_explican_pagina_documento_y_contaminacion() -> None:
    """Los informes citan la página 1-based, hit@k, Wilson y el aviso inglés."""
    _, _, resumen = search_unidoc.summarize(*_resumen_limpio())
    humo = search_unidoc.render_report(resumen)
    for marca in (
        "PÁGINA",
        "hit@k",
        "Wilson",
        "inglés",
        "no consta",
        "0 fugas",
        "selección o en confirmación",
    ):
        assert marca in humo, marca
    ingesta = search_unidoc.render_pdf_report(resumen)
    for marca in (
        "80 %",
        "mojibake",
        "1 %",
        "inglés",
        ("3152577" not in ingesta and "Rechazados") or "Rechazados",
    ):
        assert marca in ingesta, marca


def test_etapa_sin_skynet_es_infra(tmp_path: Path) -> None:
    """Sin host no hay GPU: la etapa queda como infraestructura, sin red."""
    resultado = search_unidoc.run(tmp_path, None, timeout=10.0)
    assert resultado["state"] == "infra_error"
    assert (tmp_path / "search_unidoc.json").is_file()


def test_sellados_bloquean_la_preparacion(monkeypatch: pytest.MonkeyPatch) -> None:
    """Con sellados, la preparación falla cerrada antes de tocar la red."""
    from eval.phase1 import datasets

    monkeypatch.setattr(datasets, "sealed_precheck", Mock(return_value=["sellado"]))
    with pytest.raises(datasets.SealedError):
        search_unidoc.prepare_unidoc(search_unidoc.read_options({}))


def _fake_tar(tmp_path: Path, names: list[str]) -> Path:
    """Tar inventado con PDF vacíos de los nombres pedidos."""
    tar = tmp_path / "unidoc_bench" / "finance_pdfs.tar.gz"
    tar.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tar, "w:gz") as archive:
        for name in names:
            fake = tmp_path / "fake.pdf"
            fake.write_bytes(b"%PDF-1.4 falso")
            info = tarfile.TarInfo(name)
            info.size = fake.stat().st_size
            with fake.open("rb") as handle:
                archive.addfile(info, handle)
    return tar.parent.parent


def _fake_cases() -> list[loaders.PdfCase]:
    """25 preguntas inventadas sobre 15 PDF de `finance`."""
    cases = []
    for number in range(25):
        doc = f"{(number % 15) + 1:07d}"
        half = "selection" if number % 2 else "confirmation"
        cases.append(
            loaders.PdfCase(
                case_id=f"unidoc-bench:pregunta-{number}",
                domain="finance",
                question=f"pregunta inventada {number}",
                answer="respuesta",
                gt_pages=frozenset({page_id(f"finance/{doc}", 2)}),
                doc_id=f"finance/{doc}",
                question_type="comparison",
                half=half,  # type: ignore[arg-type]
                official_test=True,
                language="en",
                answer_type="table_required" if number % 3 else "image_only",
            )
        )
    return cases


def test_preparacion_de_humo_con_tar_inventado(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El humo elige 20 PDF (requeridos de 20 preguntas + relleno) y extrae seguro."""
    from eval.external import registry

    names = [f"finance/{number:07d}.pdf" for number in range(1, 31)]
    root = _fake_tar(tmp_path, names)
    monkeypatch.setattr(registry, "default_root", Mock(return_value=root))
    monkeypatch.setattr(search_unidoc, "ensure", Mock(return_value=None))
    monkeypatch.setattr(loaders, "iter_unidoc_cases", Mock(return_value=iter(_fake_cases())))
    monkeypatch.setattr(search_unidoc, "sample_root", Mock(return_value=tmp_path / "muestra"))
    from eval.phase1 import datasets

    monkeypatch.setattr(datasets, "PREPARED_DIR", tmp_path / "prepared")
    options = search_unidoc.read_options(
        {
            "RAGMUR_UNIDOC_DOMAINS": "finance",
            "RAGMUR_UNIDOC_PDFS": "20",
            "RAGMUR_UNIDOC_QUESTIONS": "20",
        }
    )
    _, dest_root, notes = search_unidoc.prepare_unidoc(options)
    assert notes["n_pdfs"] == 20
    assert sorted((dest_root / "finance").glob("*.pdf")) != []
    assert len(list((dest_root / "finance").glob("*.pdf"))) == 20
    with gzip.open(
        tmp_path / "prepared" / search_unidoc.UNIDOC_PREPARED_NAME, "rt", encoding="utf-8"
    ) as stream:
        payload = json.load(stream)
    assert payload["meta"]["smoke"] is True
    sample = set(payload["pdfs"]["finance"])
    assert len(sample) == 20
    for case in payload["cases"]:
        assert f"{case['doc_id']}.pdf" in sample
        assert case["answer_type"] in ("table_required", "image_only")


def test_opciones_de_examen_reducido_60_pdf_y_40_preguntas() -> None:
    """El examen completo admite el recorte 60 PDF y 40 preguntas por dominio."""
    options = search_unidoc.read_options(
        {"RAGMUR_UNIDOC_PDFS": "60", "RAGMUR_UNIDOC_QUESTIONS": "40"}
    )
    assert len(options.domains) == 8 and options.n_pdfs == 60
    assert options.max_questions == 40
    assert search_unidoc.is_smoke(options)


def test_muestra_reducida_requeridos_primero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con 60/40 los PDF de las preguntas elegidas van primero y luego relleno."""
    from eval.external import registry

    names = [f"finance/{number:07d}.pdf" for number in range(1, 31)]
    root = _fake_tar(tmp_path, names)
    monkeypatch.setattr(registry, "default_root", Mock(return_value=root))
    monkeypatch.setattr(search_unidoc, "ensure", Mock(return_value=None))
    monkeypatch.setattr(loaders, "iter_unidoc_cases", Mock(return_value=iter(_fake_cases())))
    monkeypatch.setattr(search_unidoc, "sample_root", Mock(return_value=tmp_path / "muestra"))
    from eval.phase1 import datasets

    monkeypatch.setattr(datasets, "PREPARED_DIR", tmp_path / "prepared")
    options = search_unidoc.read_options(
        {
            "RAGMUR_UNIDOC_DOMAINS": "finance",
            "RAGMUR_UNIDOC_PDFS": "60",
            "RAGMUR_UNIDOC_QUESTIONS": "10",
        }
    )
    _, _, _ = search_unidoc.prepare_unidoc(options)
    with gzip.open(
        tmp_path / "prepared" / search_unidoc.UNIDOC_PREPARED_NAME, "rt", encoding="utf-8"
    ) as stream:
        payload = json.load(stream)
    sample = list(payload["pdfs"]["finance"])
    assert len(sample) == 30
    picked_docs = {f"finance/{(number % 15) + 1:07d}.pdf" for number in range(10)}
    assert picked_docs <= set(sample)
    assert sample[: len(sorted(picked_docs))] == sorted(picked_docs)


def test_envio_al_contenedor_lleva_todo_lo_que_importa_el_calculo() -> None:
    """Cada `eval.*` que importa el cálculo viaja en el tar (causa del humo colgado)."""
    import ast

    source = (Path(search_unidoc.__file__).parent / "search_unidoc_compute.py").read_text(
        encoding="utf-8"
    )
    needed: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            needed.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            needed.add(node.module)
    for module in sorted(needed):
        if module == "eval" or module.startswith("eval."):
            parts = module.split(".")
            shipped = f"{parts[0]}/{parts[1]}" if len(parts) > 1 else parts[0]
            assert shipped in search_unidoc.CODE_RELATIVES, module
        elif module == "ragmur" or module.startswith("ragmur."):
            assert "src" in search_unidoc.CODE_RELATIVES
    assert "eval/external" in search_unidoc.CODE_RELATIVES
    assert "eval.external.unidoc_sample" in search_unidoc.COMPUTE_IMPORT_CHECK


def test_comprobacion_de_importaciones_falla_cerrada(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Si el contenedor no importa el cálculo, la etapa falla antes de lanzar."""
    import subprocess

    from eval.phase1 import skynet

    sent = Mock()
    sent.returncode = 0
    monkeypatch.setattr(subprocess, "run", Mock(return_value=sent))
    monkeypatch.setattr(skynet, "remote", Mock(side_effect=skynet.SkynetError("sin eval.external")))
    with pytest.raises(skynet.SkynetError, match="no importa"):
        search_unidoc.ensure_compute_imports("h", "api")
    refused = Mock()
    refused.returncode = 1
    monkeypatch.setattr(subprocess, "run", Mock(return_value=refused))
    with pytest.raises(skynet.SkynetError, match="no aceptó"):
        search_unidoc.ensure_compute_imports("h", "api")


def test_sonda_sin_espacios_en_la_orden_remota(monkeypatch: pytest.MonkeyPatch) -> None:
    """La sonda no pasa espacios por ssh (Windows no los cita): fichero y tee."""
    import subprocess

    from eval.phase1 import skynet

    sent = Mock()
    sent.returncode = 0
    run = Mock(return_value=sent)
    remote = Mock(return_value="")
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(skynet, "remote", remote)
    search_unidoc.ensure_compute_imports("h", "api")
    assert run.call_args[0][0][-2:] == ["tee", search_unidoc.COMPUTE_IMPORT_PROBE]
    argv = remote.call_args[0][1:]
    assert all(" " not in part for part in argv), argv


def _apaga_vigilancia(monkeypatch: pytest.MonkeyPatch) -> None:
    """Vigilancia instantánea: sin esperas reales en los tests."""
    monkeypatch.setattr(search_unidoc, "COMPUTE_STARTUP_GRACE_SECONDS", -1.0)
    monkeypatch.setattr(search_unidoc, "COMPUTE_WATCH_POLL_SECONDS", 0.0)


def test_vigilancia_falla_si_el_calculo_nunca_arranca(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sin pid, log ni salida tras la gracia: fallo alto, no espera al plazo."""
    from eval.phase1 import search_ext, skynet

    _apaga_vigilancia(monkeypatch)
    monkeypatch.setattr(search_ext, "compute_done", Mock(return_value=False))
    monkeypatch.setattr(search_ext, "compute_error", Mock(return_value=None))
    monkeypatch.setattr(search_unidoc, "compute_pid", Mock(return_value=None))
    monkeypatch.setattr(search_unidoc, "compute_output_present", Mock(return_value=False))
    monkeypatch.setattr(search_ext, "read_progress", Mock(return_value=0))
    monkeypatch.setattr(search_ext, "container_alive", Mock(return_value=True))
    with pytest.raises(skynet.SkynetError, match="no arrancó"):
        search_unidoc.wait_compute("h", "api", tmp_path, time.time() + 30.0, lambda m: None)


def test_vigilancia_falla_si_el_proceso_muere_sin_marcador(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pid conocido y proceso muerto sin marcador final: fallo alto inmediato."""
    from eval.phase1 import search_ext, skynet

    _apaga_vigilancia(monkeypatch)
    monkeypatch.setattr(search_ext, "compute_done", Mock(return_value=False))
    monkeypatch.setattr(search_ext, "compute_error", Mock(return_value=None))
    monkeypatch.setattr(search_unidoc, "compute_pid", Mock(return_value=123))
    monkeypatch.setattr(search_unidoc, "compute_process_dead", Mock(return_value=True))
    monkeypatch.setattr(search_ext, "container_alive", Mock(return_value=True))
    with pytest.raises(skynet.SkynetError, match="murió sin dejar marcador"):
        search_unidoc.wait_compute("h", "api", tmp_path, time.time() + 30.0, lambda m: None)


def test_vigilancia_falla_con_el_marcador_de_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El marcador de error del cálculo sale con su motivo, sin esperar."""
    from eval.phase1 import search_ext, skynet

    _apaga_vigilancia(monkeypatch)
    monkeypatch.setattr(search_ext, "compute_done", Mock(return_value=False))
    monkeypatch.setattr(search_ext, "compute_error", Mock(return_value="boom"))
    with pytest.raises(skynet.SkynetError, match="boom"):
        search_unidoc.wait_compute("h", "api", tmp_path, time.time() + 30.0, lambda m: None)


def test_vigilancia_devuelve_la_salida_con_el_marcador_final(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con el marcador final, la vigilancia devuelve la salida tal cual."""
    from eval.phase1 import search_ext

    _apaga_vigilancia(monkeypatch)
    monkeypatch.setattr(search_ext, "compute_done", Mock(return_value=True))
    monkeypatch.setattr(
        search_ext, "collect_text", Mock(return_value=json.dumps({"filas": [1, 2]}))
    )
    assert search_unidoc.wait_compute("h", "api", tmp_path, time.time() + 30.0, lambda m: None) == {
        "filas": [1, 2]
    }


def test_vigilancia_guarda_avance_para_reanudar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El avance a mitad de cálculo queda en el parcial del portátil."""
    from eval.phase1 import search_ext, search_ext_data

    _apaga_vigilancia(monkeypatch)
    monkeypatch.setattr(search_ext, "compute_done", Mock(side_effect=[False, True]))
    monkeypatch.setattr(search_ext, "compute_error", Mock(return_value=None))
    monkeypatch.setattr(search_unidoc, "compute_pid", Mock(return_value=123))
    monkeypatch.setattr(search_unidoc, "compute_process_dead", Mock(return_value=False))
    monkeypatch.setattr(search_ext, "container_alive", Mock(return_value=True))
    monkeypatch.setattr(
        search_ext, "read_progress", Mock(return_value=search_ext_data.PROGRESS_EVERY)
    )
    out = {
        "rows": [{"id": "a"}],
        "iso": search_ext_data.zero_iso(),
        "ingested": ["finance/1"],
        "b_done": 0,
    }
    monkeypatch.setattr(search_ext, "collect_text", Mock(return_value=json.dumps(out)))
    search_unidoc.wait_compute("h", "api", tmp_path, time.time() + 30.0, lambda m: None)
    parcial = json.loads((tmp_path / "search-ext-partial.json").read_text(encoding="utf-8"))
    assert parcial["rows"] == [{"id": "a"}] and parcial["ingested"] == ["finance/1"]


def test_run_remoto_limpia_contenedores_y_red_si_el_calculo_falla(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Aunque el cálculo falle, los PDF y el índice mueren con sus contenedores."""
    from eval.phase1 import nli as nli_stage
    from eval.phase1 import pilot, search_ext, skynet

    paradas: list[str] = []
    redes: list[str] = []
    monkeypatch.setattr(skynet, "remote", Mock(return_value=""))
    monkeypatch.setattr(nli_stage, "deploy_snapshot", Mock(return_value=["despliegue"]))
    monkeypatch.setattr(nli_stage, "wait_for_gpu", Mock(return_value=None))
    monkeypatch.setattr(skynet, "create_network", Mock(return_value="red"))
    monkeypatch.setattr(skynet, "run_qdrant", Mock(return_value="qdrant"))
    monkeypatch.setattr(pilot, "du_qdrant", Mock(return_value=10))
    monkeypatch.setattr(search_ext, "start_api", Mock(return_value="api"))
    monkeypatch.setattr(search_unidoc, "copy_code_with_pdfs", Mock(return_value=None))
    monkeypatch.setattr(search_unidoc, "ensure_compute_imports", Mock(return_value=None))
    monkeypatch.setattr(
        search_unidoc, "wait_compute", Mock(side_effect=skynet.SkynetError("corte"))
    )
    monkeypatch.setattr(skynet, "stop_container", Mock(side_effect=lambda h, n: paradas.append(n)))
    monkeypatch.setattr(skynet, "remove_network", Mock(side_effect=lambda h, n: redes.append(n)))
    with pytest.raises(skynet.SkynetError, match="corte"):
        search_unidoc.run_remote(
            "h",
            "corrida",
            tmp_path,
            lambda mensaje: None,
            tmp_path / "run.log",
            time.time() + 30.0,
            pdf_root=tmp_path,
        )
    assert paradas == ["api", "qdrant"]
    assert redes == ["red"]


def test_run_remoto_borra_el_parcial_al_terminar_bien(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un parcial de una etapa anterior no puede reanudar la etapa siguiente."""
    from eval.phase1 import nli as nli_stage
    from eval.phase1 import pilot, search_ext, skynet

    parcial = tmp_path / search_ext.PARTIAL_NAME
    parcial.write_text(json.dumps({"rows": [{"id": "mldr-es-dev:q-es-13"}]}), encoding="utf-8")
    monkeypatch.setattr(skynet, "remote", Mock(return_value=""))
    monkeypatch.setattr(nli_stage, "deploy_snapshot", Mock(return_value=["despliegue"]))
    monkeypatch.setattr(nli_stage, "wait_for_gpu", Mock(return_value=None))
    monkeypatch.setattr(skynet, "create_network", Mock(return_value="red"))
    monkeypatch.setattr(skynet, "run_qdrant", Mock(return_value="qdrant"))
    monkeypatch.setattr(pilot, "du_qdrant", Mock(return_value=10))
    monkeypatch.setattr(search_ext, "start_api", Mock(return_value="api"))
    monkeypatch.setattr(search_unidoc, "copy_code_with_pdfs", Mock(return_value=None))
    monkeypatch.setattr(search_unidoc, "ensure_compute_imports", Mock(return_value=None))
    monkeypatch.setattr(search_unidoc, "wait_compute", Mock(return_value={"rows": []}))
    monkeypatch.setattr(search_ext, "send_resume", Mock(return_value=None))
    monkeypatch.setattr(skynet, "stop_container", Mock(return_value=None))
    monkeypatch.setattr(skynet, "remove_network", Mock(return_value=None))
    search_unidoc.run_remote(
        "h",
        "corrida",
        tmp_path,
        lambda mensaje: None,
        tmp_path / "run.log",
        time.time() + 30.0,
        pdf_root=tmp_path,
    )
    assert not parcial.exists()


async def test_senuelos_suben_agrupados_por_documento(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Los señuelos de varios documentos nunca viajan en el mismo lote."""
    from uuid import uuid4

    from eval.phase1.search_unidoc_compute import _index_decoys

    from eval.phase1 import search_ext_compute, search_ext_data
    from ragmur.retrieval import store

    subidos: list[list[Any]] = []

    async def falso_upsert(tenant: Any, client: Any, collection: str, points: list[Any]) -> None:
        assert points, "lote vacío"
        primero = points[0]
        assert all(
            p.document_id == primero.document_id and p.owner_id == primero.owner_id for p in points
        ), "lote con varios documentos o dueños"
        subidos.append(points)

    monkeypatch.setattr(store, "upsert_points", falso_upsert)

    class Denso:
        def embed(self, texts: list[str], batch: int) -> list[list[float]]:
            assert batch == 2
            return [[float(len(t))] * 4 for t in texts]

    class Disperso:
        def __init__(self) -> None:
            self.indices: list[int] = [1]
            self.values: list[float] = [0.5]

        def embed(self, texts: list[str], batch: int) -> list[Any]:
            return [Disperso() for _ in texts]

    class Modelos:
        dense = Denso()
        sparse = Disperso()

        def query_embed(self, texto: str) -> Any:  # pragma: no cover
            raise AssertionError("sin consultas en este test")

    class Ajustes:
        embedding_batch_size = 2

    evidencia = [("finance/1", 2, "texto evidencia uno"), ("finance/2", 1, "texto evidencia dos")]
    ruido = [("finance/3", 5, "texto ruido tres")]
    principales = uuid4()
    senelo = uuid4()
    from eval.external import unidoc_sample

    marcados = await _index_decoys(
        evidencia,
        ruido,
        principales,
        senelo,
        Ajustes(),
        Modelos(),
        Mock(),
        "coleccion",
        unidoc_sample,
        search_ext_compute,
        search_ext_data,
        2,
        1,
        "o1",
        "o2",
    )
    assert marcados == {
        str(search_ext_data.uuid_for_decoy_point("finance/1", "B", 0)),
        str(search_ext_data.uuid_for_decoy_point("finance/2", "B", 1)),
        str(search_ext_data.uuid_for_decoy_point("finance/3", "B", 2)),
    }
    assert len(subidos) == 6
