"""Etapa search_ragbench M04: examen de búsqueda de texto en inglés con Open RAGBench.

Open RAGBench (`vectara/open_ragbench`, partición `pdf/arxiv`) trae 1.000
artículos de arXiv ya extraídos a JSON por sus autores (secciones con tablas
en Markdown e imágenes en base64) y 3.045 preguntas en inglés. Cada pregunta
la generó un LLM (`gpt-4o-mini`) a partir de UNA sección; la etiqueta (qué
artículo y qué sección) sale de esa construcción, no de un juicio del LLM.
Por eso vale como examen según la regla 2 de `AGENTS.md`, pero sus preguntas
son «de plata» (hechas por máquina), no humanas.

La etapa mide BÚSQUEDA DE TEXTO, no ingesta de PDF: no usa los PDF. Cada
artículo entra por el pipeline real de ingesta (troceador 800/120, bge-m3,
BM25, Qdrant) como un documento con una parte por sección. El localizador
tiene la forma del extractor Markdown real, pero los cortes son las
secciones del conjunto (el extractor real corta en cada título). Texto de
cada artículo:

- el título y dos saltos de línea delante de la sección 0;
- cada tabla Markdown en el sitio de su marcador `![table_N](table_N)`;
- los marcadores de imagen `![img-N.jpeg](img-N.jpeg)` se quitan (el
  buscador de texto no ve imágenes; nunca viaja ningún base64);
- dos saltos de línea entre secciones;
- un artículo sin secciones (3 de ruido) usa su resumen como sección 0.

Los señuelos de aislamiento copian solo las secciones de oro de los 200
artículos marcados (como las páginas de evidencia de UniDoc), no el
artículo entero: así la ingesta cabe en el plazo de menos de 2 h.

El motor es el de `search_mldr` (R04): `search_ext_data` (métricas puras),
`search_ext_compute` (cálculo con GPU) y `search_ext.run_remote`. Con los
finales de sección en el preparado, el cálculo devuelve además la lista de
secciones de cada etapa. Se mide a nivel de DOCUMENTO (el artículo) y de
SECCIÓN (la sección de la que salió la pregunta). Las preguntas se parten
en selección y confirmación por el hash de su id (`nli_data.half_of`): un
ajuste se elige en selección y se confirma en confirmación. El informe
versionable queda en `eval/results/search-ragbench-<fecha>.md` y `.json`.
"""

from __future__ import annotations

import gzip
import json
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Final

from eval.phase1 import datasets, search_ext, search_ext_data, skynet
from eval.phase1.runner import REPO_ROOT, read_commit, write_json
from eval.phase1.search_ext_data import (
    N_B_PROBES,
    SEARCH_EXT_SEED,
    ExtOptions,
    read_options,
)

SEARCH_RAGBENCH_DATE: Final[str] = "2026-12-10"
# Plazo de la etapa: por debajo de 2 h (regla del ciclo M para órdenes en
# Skynet). Medido en el portátil con el troceador real (2026-12-10): 167.429
# fragmentos del examen más 2 x 9.394 de señuelos. MLDR-es indexó ~240.000
# fragmentos en 3.772 s (~0,016 s por fragmento): ~50 min de ingesta. Las
# 3.045 consultas a ~0,3 s suman ~15 min. Unos 70 min en total con el
# arranque: el plazo es ~1,7 veces la estimación.
SEARCH_RAGBENCH_TIMEOUT: Final[float] = 7000.0
RAGBENCH_PREPARED_NAME: Final[str] = "search_ragbench.json.gz"
N_RAGBENCH_DOCS: Final[int] = 1000
N_RAGBENCH_QUERIES: Final[int] = 3045
# Huella del corpus entero (1.000 JSON), medida el 2026-12-10 con
# `loaders.open_ragbench_corpus_digest`: nombre y SHA-256 de cada fichero.
RAGBENCH_CORPUS_SHA256: Final[str] = (
    "c48017453b156b66b25d76acb0f5c88dcde841e325aeda558086ce615dccb5f6"
)
# Cortes del acierto. Con un positivo por pregunta, hit@k es recall@k.
HIT_AT: Final[tuple[int, ...]] = (1, 5, 10, 30)
# Etapas del desglose por tipo: la fusión (con su techo a 30) y el reordenador.
BREAKDOWN_STAGES: Final[tuple[str, ...]] = ("fusion", "rerank")
# Campos del desglose: de qué se generó la pregunta y su tipo.
BREAKDOWN_FIELDS: Final[tuple[str, ...]] = ("source", "query_type")
SECTION_SEPARATOR: Final[str] = "\n\n"
# Marcador de imagen suelto (su id no está en las imágenes de esa sección).
_STRAY_IMAGE: Final[re.Pattern[str]] = re.compile(r"!\[(img-[^\]\s]*)\]\(\1\)")


def _placeholder(item_id: str) -> str:
    """Marcador Markdown de una tabla o imagen dentro del texto de sección."""
    return f"![{item_id}]({item_id})"


def section_text(
    text: str, tables: tuple[tuple[str, str], ...], image_ids: tuple[str, ...]
) -> tuple[str, int, int]:
    """Texto indexable de una sección: tablas en su sitio y sin imágenes.

    Devuelve `(texto, tablas_puestas, imágenes_quitadas)`. Una tabla sin
    marcador se añade al final de la sección (su texto nunca se pierde).
    Los finales de línea se normalizan a `\\n`, como hace el troceador.
    """
    out = text
    inlined = 0
    for table_id, table in tables:
        marker = _placeholder(table_id)
        out = out.replace(marker, table) if marker in out else f"{out}\n\n{table}"
        inlined += 1
    dropped = 0
    for image_id in image_ids:
        marker = _placeholder(image_id)
        if marker in out:
            out = out.replace(marker, "")
            dropped += 1
    out, stray = _STRAY_IMAGE.subn("", out)
    dropped += stray
    return out.replace("\r\n", "\n").replace("\r", "\n"), inlined, dropped


def compose_paper(
    title: str, sections: list[tuple[str, tuple[tuple[str, str], ...], tuple[str, ...]]]
) -> tuple[str, list[int], int, int]:
    """Texto completo de un artículo y el final acumulado de cada sección.

    La sección 0 lleva delante el título; cada sección salvo la última
    termina con dos saltos de línea. Las secciones cubren el texto entero
    sin huecos (ver `search_ext_data.section_slices`). Falla con
    `ValueError` si una sección queda vacía.
    """
    parts: list[str] = []
    ends: list[int] = []
    tables_total = 0
    images_total = 0
    position = 0
    clean_title = title.replace("\r\n", "\n").replace("\r", "\n").strip()
    for index, (text, tables, image_ids) in enumerate(sections):
        body, inlined, dropped = section_text(text, tables, image_ids)
        if not body.strip():
            raise ValueError(f"sección {index} vacía tras quitar las imágenes")
        tables_total += inlined
        images_total += dropped
        if index == 0 and clean_title:
            body = f"{clean_title}{SECTION_SEPARATOR}{body}"
        if index < len(sections) - 1:
            body = f"{body}{SECTION_SEPARATOR}"
        parts.append(body)
        position += len(body)
        ends.append(position)
    if not parts:
        raise ValueError("artículo sin secciones")
    return "".join(parts), ends, tables_total, images_total


def gold_section_texts(
    sections: list[str],
    marked: set[str],
    texts: dict[str, str],
    ends_by_doc: dict[str, list[int]],
) -> dict[str, str]:
    """Texto de señuelo por artículo marcado: sus secciones de oro, en orden.

    Como las páginas de evidencia de UniDoc: el señuelo copia lo que
    responde a las preguntas, no el artículo entero (los artículos de arXiv
    son largos y la copia entera duplicaría la ingesta de los marcados).
    """
    wanted: dict[str, set[int]] = {}
    for key in sections:
        doc_id, _, ordinal = key.rpartition("#")
        if doc_id in marked:
            wanted.setdefault(doc_id, set()).add(int(ordinal))
    out: dict[str, str] = {}
    for doc_id in sorted(wanted):
        slices = dict(search_ext_data.section_slices(texts[doc_id], ends_by_doc[doc_id]))
        out[doc_id] = SECTION_SEPARATOR.join(
            slices[ordinal].strip() for ordinal in sorted(wanted[doc_id])
        )
    return out


def prepare_ragbench(options: ExtOptions) -> tuple[Path, dict[str, Any]]:
    """Prepara consultas, corpus y señuelos, y escribe el preparado `.gz`.

    Examen completo (sin opciones): las 3.045 preguntas sobre los 1.000
    artículos enteros (cabe en el presupuesto de MLDR-es, ~10.000
    documentos: no hace falta recorte). Humo (con opciones): las
    `max_queries` primeras preguntas por id y `n_distractors` artículos de
    relleno (como mucho los que haya). Falla cerrado si el corpus no es el
    medido (huella), si una etiqueta apunta a un artículo o a una sección
    que no existe, o si un sellado asoma.
    """
    from eval.external import loaders
    from eval.external.registry import ensure

    sealed = datasets.sealed_precheck()
    if sealed:
        raise datasets.SealedError("; ".join(sealed))
    ensure()
    n_files, digest = loaders.open_ragbench_corpus_digest()
    if n_files != N_RAGBENCH_DOCS or digest != RAGBENCH_CORPUS_SHA256:
        raise ValueError(
            f"corpus Open RAGBench distinto del medido: {n_files} ficheros, huella {digest}"
        )
    texts: dict[str, str] = {}
    ends_by_doc: dict[str, list[int]] = {}
    n_tables = 0
    n_images = 0
    n_abstract_only = 0
    for paper in loaders.iter_open_ragbench_papers():
        parts = [(section.text, section.tables, section.image_ids) for section in paper.sections]
        if not parts:
            # Sin secciones (3 artículos de ruido): el resumen hace de sección 0.
            parts = [(paper.abstract, (), ())]
            n_abstract_only += 1
        text, ends, tables, images = compose_paper(paper.title, parts)
        texts[paper.doc_id] = text
        ends_by_doc[paper.doc_id] = ends
        n_tables += tables
        n_images += images
    raw_cases = list(loaders.iter_open_ragbench_cases())
    exam_cases: list[search_ext_data.ExamCase] = []
    extra: dict[str, dict[str, Any]] = {}
    for case in raw_cases:
        if case.doc_id not in ends_by_doc:
            raise ValueError(f"la pregunta {case.case_id} apunta a un artículo ausente")
        if case.section_id >= len(ends_by_doc[case.doc_id]):
            raise ValueError(f"la pregunta {case.case_id} apunta a una sección ausente")
        exam_cases.append(search_ext_data.make_case(case.case_id, case.query, {case.doc_id: 1}))
        extra[case.case_id] = {
            "section": search_ext_data.section_key(case.doc_id, case.section_id),
            "query_type": case.query_type,
            "source": case.source,
        }
    all_ids = set(texts)
    smoke = search_ext_data.is_smoke(options)
    if smoke:
        selected = exam_cases[: options.max_queries] if options.max_queries else exam_cases
        relevant = {doc for case in selected for doc in case.relevant}
        n_fill = min(options.n_distractors, len(all_ids - relevant))
        subset = search_ext_data.build_subset(selected, all_ids, n_fill, SEARCH_EXT_SEED, 0)
    else:
        if len(exam_cases) != N_RAGBENCH_QUERIES:
            raise ValueError(
                f"Open RAGBench trae {len(exam_cases)} preguntas frente a {N_RAGBENCH_QUERIES}"
            )
        relevant = {doc for case in exam_cases for doc in case.relevant}
        subset = search_ext_data.build_subset(
            exam_cases, all_ids, len(all_ids) - len(relevant), SEARCH_EXT_SEED, 0
        )
    n_relevant = len({doc for case in subset.cases for doc in case.relevant})
    decoys = gold_section_texts(
        [str(extra[case.case_id]["section"]) for case in subset.cases],
        set(subset.marked_ids),
        texts,
        ends_by_doc,
    )
    payload = {
        "kind": "ragbench",
        "cases": [
            {
                "id": case.case_id,
                "query": case.query,
                "relevant_ids": list(case.relevant),
                "grades": dict(zip(case.relevant, case.grades, strict=True)),
                "half": case.half,
                **extra[case.case_id],
            }
            for case in subset.cases
        ],
        "passages": [
            {
                "doc_id": doc_id,
                "title": "",
                "text": texts[doc_id],
                "section_ends": ends_by_doc[doc_id],
                **({"decoy_text": decoys[doc_id]} if doc_id in decoys else {}),
            }
            for doc_id in subset.corpus_ids
        ],
        "marked": list(subset.marked_ids),
        "noise": list(subset.noise_ids),
        "meta": {
            "dataset": loaders.RAGBENCH_DATASET,
            "split": "pdf/arxiv",
            "language": "en",
            "n_distractors": len(subset.corpus_ids) - n_relevant,
            "seed": SEARCH_EXT_SEED,
            "smoke": smoke,
            "corpus_sha256": digest,
        },
    }
    prepared = datasets.PREPARED_DIR / RAGBENCH_PREPARED_NAME
    prepared.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = prepared.with_name(prepared.name + ".tmp")
    with gzip.open(tmp_path, mode="wt", encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False)
    tmp_path.replace(prepared)
    notes_meta = {
        "n_cases": len(subset.cases),
        "n_corpus": len(subset.corpus_ids),
        "n_marked": len(subset.marked_ids),
        "n_chars": sum(len(texts[doc_id]) for doc_id in subset.corpus_ids),
        "decoy_chars": sum(len(text) for text in decoys.values()),
        "abstract_only": n_abstract_only,
        "tables_inlined": n_tables,
        "images_dropped": n_images,
        "prepared": str(prepared),
        "bytes": prepared.stat().st_size,
    }
    return prepared, notes_meta


def _section_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Filas con la lista de SECCIONES de cada etapa en lugar de documentos."""
    return [
        {
            "id": row["id"],
            "ms": row.get("ms", 0.0),
            **{stage: list(row.get(f"{stage}_sections", [])) for stage in search_ext_data.STAGES_4},
        }
        for row in rows
    ]


def _incoherent(rows: list[dict[str, Any]], cases: dict[str, dict[str, Any]]) -> list[str]:
    """Casos con sección acertada y documento fallado en el mismo corte.

    Las secciones salen de los mismos fragmentos que los documentos: si la
    sección de oro está entre las k primeras, su artículo lo está entre los
    k primeros. Lo contrario delata un instrumento roto.
    """
    bad: list[str] = []
    for row in rows:
        case = cases[str(row["id"])]
        gold_doc = set(case["grades"])
        gold_section = str(case["section"])
        for stage in search_ext_data.STAGES_4:
            docs = search_ext_data.dedup(list(row.get(stage, [])))
            sections = list(row.get(f"{stage}_sections", []))
            for k in HIT_AT:
                if gold_section in sections[:k] and not gold_doc & set(docs[:k]):
                    bad.append(f"{row['id']}:{stage}@{k}")
    return bad


def _breakdown(
    rows: list[dict[str, Any]],
    grades: dict[str, dict[str, int]],
    halves: dict[str, str],
    field_by_case: dict[str, str],
) -> dict[str, Any]:
    """Métricas por valor de un campo, solo de fusión y reordenador."""
    out: dict[str, Any] = {}
    for value in sorted(set(field_by_case.values())):
        subset = [row for row in rows if field_by_case.get(str(row["id"])) == value]
        metrics = search_ext_data.summarize_rows(subset, grades, halves, HIT_AT)
        out[value] = {
            "n": len(subset),
            "stages": {stage: metrics["stages"][stage] for stage in BREAKDOWN_STAGES},
        }
    return out


def summarize(
    prepared_meta: dict[str, Any], payload: dict[str, Any]
) -> tuple[str, str, dict[str, Any]]:
    """Valida el cálculo, comprueba el aislamiento y calcula las métricas.

    Duro (salida 1): cálculo incompleto, filas sin secciones, secciones
    incoherentes con los documentos, detector ciego o fuga real. La calidad
    se publica tal cual, sin umbral, por mitad (selección y confirmación).
    """
    cases = prepared_meta.get("cases", [])
    case_by_id = {str(case["id"]): case for case in cases}
    case_ids = list(case_by_id)
    doc_grades = {case_id: dict(case["grades"]) for case_id, case in case_by_id.items()}
    section_grades = {case_id: {str(case["section"]): 1} for case_id, case in case_by_id.items()}
    halves = {case_id: str(case["half"]) for case_id, case in case_by_id.items()}
    meta = payload.get("meta")
    rows = payload.get("rows")
    iso = payload.get("iso")
    if not isinstance(meta, dict) or not isinstance(rows, list) or not isinstance(iso, dict):
        return "hard_failed", "salida del cálculo ilegible", {}
    if len(rows) != len(case_ids):
        return "hard_failed", f"{len(rows)} casos puntuados frente a {len(case_ids)}", {}
    if {str(row.get("id")) for row in rows} != set(case_ids):
        return "hard_failed", "las filas no cubren las preguntas preparadas", {}
    if int(meta.get("n_docs", -1)) != prepared_meta.get("n_corpus", -1):
        return (
            "hard_failed",
            f"documentos {meta.get('n_docs')} frente a {prepared_meta.get('n_corpus')}",
            {},
        )
    # El aislamiento va antes que las secciones: una fuga real añade
    # documentos sin secciones y no debe salir disfrazada de incoherencia.
    n_b = min(N_B_PROBES, len(case_ids))
    if not search_ext_data.injected_leak_check(len(case_ids), n_b):
        return "hard_failed", "el detector no caza la fuga inyectada", {}
    leaks = search_ext_data.check_isolation(iso, len(case_ids), n_b)
    if leaks:
        return "hard_failed", "fuga real: " + "; ".join(leaks[:4]), {"iso": iso}
    missing = [
        str(row.get("id"))
        for row in rows
        if not all(
            isinstance(row.get(f"{stage}_sections"), list) for stage in search_ext_data.STAGES_4
        )
    ]
    if missing:
        return "hard_failed", f"{len(missing)} filas sin lista de secciones", {}
    incoherent = _incoherent(rows, case_by_id)
    if incoherent:
        return "hard_failed", "secciones incoherentes: " + "; ".join(incoherent[:4]), {}
    section_rows = _section_rows(rows)
    metrics = {
        "document": search_ext_data.summarize_rows(rows, doc_grades, halves, HIT_AT),
        "section": search_ext_data.summarize_rows(section_rows, section_grades, halves, HIT_AT),
    }
    breakdown: dict[str, Any] = {"document": {}, "section": {}}
    for field in BREAKDOWN_FIELDS:
        values = {case_id: str(case.get(field, "unknown")) for case_id, case in case_by_id.items()}
        breakdown["document"][field] = _breakdown(rows, doc_grades, halves, values)
        breakdown["section"][field] = _breakdown(section_rows, section_grades, halves, values)
    empty = payload.get("qdrant_bytes_empty")
    full = payload.get("qdrant_bytes_full")
    qdrant_delta = (
        int(full) - int(empty) if isinstance(empty, int) and isinstance(full, int) else None
    )
    summary: dict[str, Any] = {
        "device": payload.get("device"),
        "gpu": payload.get("gpu"),
        "models": payload.get("models"),
        "commit": read_commit(),
        "config": {
            "candidates": search_ext_data.CANDIDATES,
            "top_k": search_ext_data.TOP_K,
            "rrf_k": meta.get("rrf_k"),
        },
        "corpus": {
            "dataset": "open-ragbench",
            "split": "pdf/arxiv",
            "language": "en",
            "n_cases": len(case_ids),
            "n_selection": sum(1 for half in halves.values() if half == "selection"),
            "n_confirmation": sum(1 for half in halves.values() if half == "confirmation"),
            "n_corpus": prepared_meta.get("n_corpus"),
            "n_distractors": prepared_meta.get("n_distractors"),
            "n_marked_decoys": prepared_meta.get("n_marked"),
            "corpus_sha256": prepared_meta.get("corpus_sha256"),
            "index_s": meta.get("index_s"),
            "search_s": meta.get("search_s"),
            "qdrant_bytes": qdrant_delta,
            "smoke": prepared_meta.get("smoke", False),
        },
        "iso": iso,
        "metrics": metrics,
        "breakdown": breakdown,
    }
    section_rerank = metrics["section"]["stages"]["rerank"]["all"]["recall"]["@5"]["rate"]
    doc_rerank = metrics["document"]["stages"]["rerank"]["all"]["recall"]["@5"]["rate"]
    reason = (
        f"{len(case_ids)} preguntas, rerank hit@5 sección {section_rerank:.1%} "
        f"y documento {doc_rerank:.1%}, 0 fugas"
    )
    return "passed", reason, summary


def result_paths(smoke: bool) -> tuple[Path, Path]:
    """Rutas versionables del informe (el humo lleva `smoke`, no es final)."""
    results = REPO_ROOT / "eval" / "results"
    tag = f"smoke-{SEARCH_RAGBENCH_DATE}" if smoke else SEARCH_RAGBENCH_DATE
    return results / f"search-ragbench-{tag}.md", results / f"search-ragbench-{tag}.json"


def write_results(summary: dict[str, Any]) -> tuple[Path, Path]:
    """Escribe `eval/results/search-ragbench-<fecha>.md` y `.json` (versionables)."""
    smoke = bool(summary["corpus"]["smoke"])
    md_path, json_path = result_paths(smoke)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps(
            {"date": SEARCH_RAGBENCH_DATE, "kind": "search-ragbench", "summary": summary},
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    md_path.write_text(render_report(summary), encoding="utf-8")
    return md_path, json_path


def _cell(block: dict[str, Any], k: int) -> str:
    """Celda `@k tasa [Wilson bajo, alto]`."""
    hit = block["recall"][f"@{k}"]
    return f"@{k} {hit['rate']:.4f} [{hit['wilson_lo']:.4f}, {hit['wilson_hi']:.4f}]"


def render_report(summary: dict[str, Any]) -> str:
    """Informe en español sencillo sobre el examen Open RAGBench."""
    corpus = summary["corpus"]
    metrics = summary["metrics"]
    breakdown = summary["breakdown"]
    iso = summary["iso"]
    smoke_note = (
        "HUMO (smoke): subconjunto recortado para probar el instrumento, no es el "
        "resultado final. El examen completo mide las 3.045 preguntas sobre los "
        "1.000 artículos enteros."
        if corpus["smoke"]
        else "Examen completo: las 3.045 preguntas sobre los 1.000 artículos enteros "
        "(sin recorte: cabe en el presupuesto de MLDR-es)."
    )

    def stage_row(level: str, stage: str, half: str) -> str:
        entry = metrics[level]["stages"][stage][half]
        recalls = " ".join(_cell(entry, k) for k in HIT_AT)
        return (
            f"| {stage} | {half} | n={entry['n']} | {recalls} | "
            f"{entry['mrr10']:.4f} | {entry['ndcg10']:.4f} |"
        )

    def breakdown_rows(level: str, field: str) -> list[str]:
        out: list[str] = []
        for value, block in breakdown[level][field].items():
            fusion = block["stages"]["fusion"]["all"]
            rerank = block["stages"]["rerank"]["all"]
            fusion_cells = " ".join(_cell(fusion, k) for k in (1, 5, 10, 30))
            rerank_cells = " ".join(_cell(rerank, k) for k in (1, 5, 10))
            out.append(f"| {value} | n={block['n']} | {fusion_cells} | {rerank_cells} |")
        return out

    lines = [
        f"# Examen de búsqueda Open RAGBench ({SEARCH_RAGBENCH_DATE})",
        "",
        smoke_note,
        "",
        "El examen pregunta al buscador en inglés sobre artículos de arXiv y",
        "comprueba si el ARTÍCULO correcto y la SECCIÓN de la que salió la",
        "pregunta aparecen entre los primeros resultados. Mide búsqueda de",
        "TEXTO en inglés: no usa los PDF, sino el texto que los autores del",
        "conjunto ya extrajeron. Cada artículo entra entero por el pipeline real",
        "(troceador de 800/120, bge-m3, BM25 y Qdrant) con una parte por",
        "sección: ningún fragmento mezcla dos secciones. El localizador tiene la",
        "forma del extractor Markdown real, pero los cortes son las secciones",
        "del conjunto (el extractor real corta en cada título). Cada etapa ordena",
        "fragmentos; el puesto de un artículo o de una sección es el de su MEJOR",
        "fragmento.",
        "",
        "Origen de las preguntas: no son humanas. Un LLM (`gpt-4o-mini`) generó",
        "cada pregunta a partir de una sección y otro paso con LLM filtró las",
        "malas. La respuesta correcta (artículo y sección) sale de esa",
        "construcción, no de un juicio del LLM, así que cumple la regla 2. Son",
        "preguntas «de plata»: suelen repetir palabras de su sección, lo que",
        "puede favorecer a BM25 frente a preguntas humanas.",
        "",
        "Términos: `hit@k` es la parte de preguntas con su artículo (o su",
        "sección) entre los k primeros; con un solo positivo por pregunta",
        "equivale al recall@k. `MRR@10` premia que el acierto salga arriba",
        "(media de 1/posición hasta el puesto 10). `nDCG@10` pesa además la",
        "posición (1 es perfecto). El intervalo de Wilson (95 %) dice entre qué",
        "valores puede estar el acierto real con las preguntas medidas. Cada",
        "pregunta cae en selección o en confirmación por el hash de su id: un",
        "ajuste se elige en selección y se confirma en confirmación. Datos en",
        "inglés: las cifras van aparte de las de español.",
        "",
        "## Alcance",
        "",
        "Conjunto: Open RAGBench (`vectara/open_ragbench`, partición `pdf/arxiv`,",
        "licencia CC BY-NC 4.0: solo evaluación). Idioma: inglés.",
        f"Preguntas: {corpus['n_cases']} ({corpus['n_selection']} de selección y "
        f"{corpus['n_confirmation']} de confirmación); corpus: {corpus['n_corpus']} "
        f"artículos ({corpus['n_distractors']} sin ninguna pregunta).",
        f"Huella del corpus: `{corpus['corpus_sha256']}`.",
        f"Señuelos: {corpus['n_marked_decoys']} artículos con pregunta copiados (solo sus",
        "secciones de oro, como las páginas de evidencia de UniDoc) con un marcador",
        "en otro tenant y en otro dueño.",
        f"Dispositivo: {summary['device']} ({summary['gpu']}); commit {summary['commit']}.",
        f"Modelos: {summary['models']}.",
        "",
        "Texto de cada artículo: título delante de la sección 0; cada tabla",
        "Markdown en el sitio de su marcador; los marcadores de imagen se quitan",
        "(un buscador de texto no ve imágenes); dos saltos de línea entre",
        "secciones. Tres artículos de ruido no traen secciones: entra su resumen.",
        "",
        "## Métricas a nivel de documento (artículo)",
        "",
        "| etapa | mitad | n | hit@1 @5 @10 @30 [Wilson 95 %] | MRR@10 | nDCG@10 |",
        "|---|---|---|---|---|---|",
    ]
    for stage in search_ext_data.STAGES_4:
        for half in ("all", "selection", "confirmation"):
            lines.append(stage_row("document", stage, half))
    lines += [
        "",
        "## Métricas a nivel de sección",
        "",
        "| etapa | mitad | n | hit@1 @5 @10 @30 [Wilson 95 %] | MRR@10 | nDCG@10 |",
        "|---|---|---|---|---|---|",
    ]
    for stage in search_ext_data.STAGES_4:
        for half in ("all", "selection", "confirmation"):
            lines.append(stage_row("section", stage, half))
    lines += [
        "",
        "Etapas: `dense` es solo vectores (bge-m3); `bm25` solo palabras (BM25);",
        "`fusion` mezcla ambas con RRF y da 30 candidatos; `rerank` reordena esos",
        "30 con el reordenador y se queda con 10. Por eso en `rerank` el @30 es",
        "igual al @10, y `fusion@30` es el techo: lo que la fusión no trae entre",
        "sus 30, el reordenador ya no lo puede subir.",
        "",
        "## Desglose por origen y por tipo de pregunta",
        "",
        "Origen (`source`): de qué se generó la pregunta (`text`, `text-image`,",
        "`text-table` o `text-table-image`). Tipo (`query_type`): `extractive`",
        "pide un dato literal; `abstractive` pide resumir o reformular. Solo",
        "fusión (@1, @5, @10 y su techo @30) y reordenador (@1, @5, @10), con",
        "todas las preguntas del grupo; las mitades están en el JSON.",
        "",
    ]
    for level, title in (("section", "sección"), ("document", "documento")):
        for field in BREAKDOWN_FIELDS:
            lines += [
                f"### Nivel de {title}, por `{field}`",
                "",
                "| valor | n | fusion @1 @5 @10 @30 [Wilson] | rerank @1 @5 @10 [Wilson] |",
                "|---|---|---|---|",
                *breakdown_rows(level, field),
                "",
            ]
    lines += [
        "## Aislamiento",
        "",
        "El examen vive en el tenant A con el dueño o1; las copias marcadas viven",
        "en el tenant B y en el tenant A con el dueño o2. Todas las preguntas",
        "corren como A/o1 y ningún resultado puede traer puntos ajenos",
        "(0 fugas, comprobado por tenant, dueño y marcador). Además se repiten "
        f"{iso.get('b_queries')} preguntas como B: B ve {iso.get('b_results')} "
        f"señuelos y 0 documentos de A (fugas de B: {iso.get('b_leaks')}).",
        "",
        "## Contaminación",
        "",
        "Aviso: los artículos son de arXiv entre enero de 2024 y marzo de 2025",
        "(por su número); solo 31 son de enero de 2024, antes de bge-m3",
        "(2024-02). No consta que el modelo ni el reordenador vieran el conjunto",
        "(no está en la lista de datos de ajuste de bge-m3). Aun así la cifra",
        "puede estar influida por memoria del modelo, no solo por búsqueda.",
        "",
        "## Coste",
        "",
        f"Ingesta: {corpus['index_s']} s; búsqueda: {corpus['search_s']} s; "
        f"latencia por pregunta p50 {metrics['document']['latency_ms']['p50']} ms y p95 "
        f"{metrics['document']['latency_ms']['p95']} ms sobre este tamaño de índice "
        f"(incluye las cuatro etapas); índice en disco: {corpus['qdrant_bytes']} bytes "
        "(Qdrant desechable, borrado al terminar).",
        "",
    ]
    return "\n".join(lines)


def run(
    directory: Path,
    ssh_host: str | None,
    timeout: float = SEARCH_RAGBENCH_TIMEOUT,
) -> dict[str, Any]:
    """Ejecuta la etapa search_ragbench y escribe su log, su JSON y los resultados."""
    log_path = directory / "search_ragbench.log"
    json_path = directory / "search_ragbench.json"
    notes: list[str] = []

    def log(message: str) -> None:
        notes.append(message)
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(message + "\n")

    started = time.time()
    result: dict[str, Any] = {"state": "infra_error", "reason": "sin empezar"}
    try:
        if ssh_host is None:
            raise skynet.SkynetError("sin Skynet no hay GPU para la etapa search_ragbench")
        options = read_options()
        queries_note = options.max_queries if options.max_queries else "todas"
        log(f"opciones: distractores={options.n_distractors} consultas={queries_note}")
        _, meta = prepare_ragbench(options)
        for key, value in meta.items():
            log(f"preparado: {key}={value}")
        with gzip.open(
            datasets.PREPARED_DIR / RAGBENCH_PREPARED_NAME, mode="rt", encoding="utf-8"
        ) as stream:
            prepared_payload = json.load(stream)
        prepared_meta = {
            "cases": prepared_payload["cases"],
            "n_corpus": len(prepared_payload["passages"]),
            "n_distractors": prepared_payload["meta"]["n_distractors"],
            "n_marked": len(prepared_payload["marked"]),
            "smoke": prepared_payload["meta"]["smoke"],
            "corpus_sha256": prepared_payload["meta"]["corpus_sha256"],
        }
        del prepared_payload
        payload = search_ext.run_remote(
            ssh_host,
            directory.name,
            directory,
            log,
            log_path,
            time.time() + timeout,
            RAGBENCH_PREPARED_NAME,
        )
        state, reason, summary = summarize(prepared_meta, payload)
        result = {
            "state": state,
            "reason": reason,
            "elapsed_s": round(time.time() - started, 1),
            "summary": summary,
            "log": str(log_path),
            "json": str(json_path),
        }
        if state == "passed":
            md_path, _ = write_results(summary)
            result["report"] = str(md_path)
    except datasets.SealedError as exc:
        result = {"state": "hard_failed", "reason": f"sellados: {exc}"}
    except ValueError as exc:
        result = {"state": "hard_failed", "reason": str(exc)}
    except skynet.SkynetError as exc:
        result = {"state": "infra_error", "reason": f"infraestructura: {exc}"}
    except (OSError, subprocess.SubprocessError) as exc:
        result = {"state": "infra_error", "reason": f"infraestructura: {exc}"}
    result.setdefault("log", str(log_path))
    result.setdefault("json", str(json_path))
    write_json(json_path, result)
    return result


__all__ = [
    "BREAKDOWN_FIELDS",
    "BREAKDOWN_STAGES",
    "HIT_AT",
    "N_RAGBENCH_DOCS",
    "N_RAGBENCH_QUERIES",
    "RAGBENCH_CORPUS_SHA256",
    "RAGBENCH_PREPARED_NAME",
    "SEARCH_RAGBENCH_DATE",
    "SEARCH_RAGBENCH_TIMEOUT",
    "compose_paper",
    "gold_section_texts",
    "prepare_ragbench",
    "render_report",
    "result_paths",
    "run",
    "section_text",
    "summarize",
    "write_results",
]
