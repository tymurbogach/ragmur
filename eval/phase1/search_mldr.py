"""Etapa search_mldr R04: examen de búsqueda sobre MLDR-es `dev` + `test`.

MLDR-es trae documentos LARGOS (media de unas 5.933 palabras): cada documento
se ingiere como UN documento por el pipeline real (troceador de 800/120,
bge-m3, BM25, Qdrant) y sale troceado en unos 25 fragmentos. El motor es el
mismo de la etapa `search_miracl` (R03): `search_ext_data` (métricas puras),
`search_ext_compute` (cálculo con GPU) y `search_ext.run_remote`
(orquestación). Lo específico de MLDR-es vive aquí (`prepare_mldr`): consultas
`dev` (200, con mitades de selección y confirmación) y `test` (200, oficial:
se publica aparte, sin barridos ni ajustes).

La métrica es a nivel de DOCUMENTO: cada etapa ordena fragmentos, y el puesto
de un documento es el de su mejor fragmento (ver
`group_chunks_to_docs`). Con un solo positivo por pregunta, el acierto hit@k
equivale al recall@k. El informe versionable queda en
`eval/results/search-mldr-<fecha>.md` y `.json`.
"""

from __future__ import annotations

import gzip
import json
import subprocess
import time
from pathlib import Path
from typing import Any

from eval.phase1 import datasets, search_ext, search_ext_data, skynet
from eval.phase1.runner import REPO_ROOT, read_commit, write_json
from eval.phase1.search_ext_data import (
    N_B_PROBES,
    SEARCH_EXT_SEED,
    SEARCH_MLDR_DATE,
    ExtOptions,
    read_options,
)

# Plazo de la etapa: 3 h. El humo R04c midió 0,39 s por documento indexado
# (cada fragmento se incrusta desde su propio texto) y el examen completo
# suma 9.951 documentos (~3.900 s de ingesta más ~150 s de búsqueda de 400
# consultas y sobrecarga: unos 73 min en total): el plazo es ~2x la medida.
SEARCH_MLDR_TIMEOUT = 10800.0
MLDR_PREPARED_NAME = "search_mldr.json.gz"
# El corpus MLDR-es entero: 9.551 documentos (TASKS.md §2). La etapa mide sobre
# todos; si falta alguno, falla cerrado en lugar de medir en silencio un recorte.
N_MLDR_DOCS = 9551
# Cortes del acierto por documento: con un positivo por pregunta, hit@k es recall@k.
HIT_AT: tuple[int, ...] = (1, 5, 10, 30)
# Humo: 10 consultas de `dev` + 10 de `test` (las primeras) y 280 documentos
# de relleno: unos 300 documentos con los relevantes de esas 20 consultas.
SMOKE_QUERIES_PER_SPLIT = 10
SMOKE_DISTRACTORS = 280


def qrels_scores(split: str) -> dict[str, dict[str, int]]:
    """Lee las notas de relevancia de MLDR-es (`dev` o `test`) por consulta.

    `loaders` solo expone el conjunto (nota > 0); para el nDCG graduado hacen
    falta las notas, así que se relee el mismo fichero del registro.
    """
    from eval.external import loaders
    from eval.external.registry import default_root

    if split not in ("dev", "test"):
        raise ValueError(f"partición MLDR inválida: {split!r} (vale dev o test)")
    path = default_root() / loaders._MLDR_QRELS_DIR / f"qrels.mldr-v1.0-es-{split}.tsv"
    grouped: dict[str, dict[str, int]] = {}
    with path.open(encoding="utf-8") as stream:
        for lineno, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) != 4:
                raise ValueError(f"{path}:{lineno}: línea qrels con {len(parts)} campos")
            query_id, _, doc_id, score = parts
            try:
                grade = int(score)
            except ValueError as exc:
                raise ValueError(f"{path}:{lineno}: nota no entera: {score!r}") from exc
            if grade > 0:
                grouped.setdefault(query_id, {})[doc_id] = grade
    return grouped


def corpus_ids() -> set[str]:
    """Todos los docids del corpus MLDR-es (una pasada, solo ids)."""
    from eval.external import loaders

    return {passage.doc_id for passage in loaders.iter_mldr_corpus()}


def prepare_mldr(options: ExtOptions) -> tuple[Path, dict[str, Any]]:
    """Prepara consultas, corpus y señuelos, y escribe el preparado `.gz`.

    Examen completo (sin opciones): las 400 consultas (`dev` + `test`) sobre
    los 9.551 documentos enteros. Humo (con opciones): 10 consultas de `dev`
    más 10 de `test` (las primeras) y 280 documentos de relleno, unos 300
    documentos con los relevantes de esas 20 consultas. En MLDR-es
    `max_queries` se reparte por partición (no es un recorte global como en
    MIRACL-es) y `n_distractors` es relleno hasta el total, no corpus fijo.
    """
    from eval.external import loaders
    from eval.external.registry import ensure

    sealed = datasets.sealed_precheck()
    if sealed:
        raise datasets.SealedError("; ".join(sealed))
    ensure()
    exam_cases: list[search_ext_data.ExamCase] = []
    for split in ("dev", "test"):
        grades = qrels_scores(split)
        for case in loaders.iter_mldr_cases(split):
            topic = case.case_id.split(":")[-1]
            case_grades = grades.get(topic, {})
            if set(case.relevant_ids) != set(case_grades):
                raise ValueError(f"qrels y cargador difieren en {case.case_id}")
            if not case_grades:
                raise ValueError(f"la consulta {case.case_id} no tiene relevantes")
            exam_cases.append(search_ext_data.make_case(case.case_id, case.query, case_grades))
    all_ids = corpus_ids()
    if len(all_ids) != N_MLDR_DOCS:
        raise ValueError(f"corpus MLDR-es incompleto: {len(all_ids)} frente a {N_MLDR_DOCS}")
    if search_ext_data.is_smoke(options):
        per_split = options.max_queries
        dev = [case for case in exam_cases if case.case_id.startswith("mldr-es-dev:")]
        test = [case for case in exam_cases if case.case_id.startswith("mldr-es-test:")]
        selected = dev[:per_split] + test[:per_split]
        subset = search_ext_data.build_subset(
            selected, all_ids, options.n_distractors, SEARCH_EXT_SEED, 0
        )
    else:
        relevant: set[str] = set()
        for exam in exam_cases:
            relevant.update(exam.relevant)
        subset = search_ext_data.build_subset(
            exam_cases, all_ids, len(all_ids) - len(relevant), SEARCH_EXT_SEED, 0
        )
    wanted = set(subset.corpus_ids) | set(subset.noise_ids)
    texts: dict[str, str] = {}
    from eval.external import loaders as _loaders

    for passage in _loaders.iter_mldr_corpus():
        if passage.doc_id in wanted and passage.doc_id not in texts:
            texts[passage.doc_id] = passage.text
            if len(texts) >= len(wanted):
                break
    missing = wanted - set(texts)
    if missing:
        raise ValueError(f"{len(missing)} documentos del subcorpus sin texto")
    n_relevant = len(_relevant_of(subset))
    payload = {
        "kind": "mldr",
        "cases": [
            {
                "id": case.case_id,
                "query": case.query,
                "relevant_ids": list(case.relevant),
                "grades": dict(zip(case.relevant, case.grades, strict=True)),
                "half": case.half,
                "split": "test" if case.case_id.startswith("mldr-es-test:") else "dev",
            }
            for case in subset.cases
        ],
        "passages": [
            {"doc_id": doc_id, "title": "", "text": texts[doc_id]} for doc_id in subset.corpus_ids
        ],
        "marked": list(subset.marked_ids),
        "noise": list(subset.noise_ids),
        "meta": {
            "dataset": "mldr-es",
            "splits": ["dev", "test"],
            "language": "es",
            "n_distractors": len(subset.corpus_ids) - n_relevant,
            "seed": SEARCH_EXT_SEED,
            "smoke": search_ext_data.is_smoke(options),
        },
    }
    prepared = datasets.PREPARED_DIR / MLDR_PREPARED_NAME
    prepared.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = prepared.with_name(prepared.name + ".tmp")
    with gzip.open(tmp_path, mode="wt", encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False)
    tmp_path.replace(prepared)
    notes_meta = {
        "n_cases": len(subset.cases),
        "n_corpus": len(subset.corpus_ids),
        "n_marked": len(subset.marked_ids),
        "prepared": str(prepared),
        "bytes": prepared.stat().st_size,
    }
    return prepared, notes_meta


def _relevant_of(subset: search_ext_data.ExamSubset) -> set[str]:
    """Une los relevantes de los casos del subconjunto."""
    relevant: set[str] = set()
    for case in subset.cases:
        relevant.update(case.relevant)
    return relevant


def summarize(
    prepared_meta: dict[str, Any], payload: dict[str, Any]
) -> tuple[str, str, dict[str, Any]]:
    """Valida el cálculo, comprueba el aislamiento y calcula las métricas.

    Duro (salida 1): cálculo incompleto, cifras que no cubren el preparado,
    detector ciego o fuga real. La calidad se publica tal cual, sin umbral.
    `dev` informa por mitad (selección y confirmación); `test` es la medida
    oficial y va aparte, sin barridos ni ajustes.
    """
    cases = prepared_meta.get("cases", [])
    case_ids = [str(case["id"]) for case in cases]
    grades_by_case = {str(case["id"]): dict(case["grades"]) for case in cases}
    halves_by_case = {str(case["id"]): str(case["half"]) for case in cases}
    splits_by_case = {str(case["id"]): str(case.get("split", "")) for case in cases}
    meta = payload.get("meta")
    rows = payload.get("rows")
    iso = payload.get("iso")
    if not isinstance(meta, dict) or not isinstance(rows, list) or not isinstance(iso, dict):
        return "hard_failed", "salida del cálculo ilegible", {}
    if len(rows) != len(case_ids):
        return "hard_failed", f"{len(rows)} casos puntuados frente a {len(case_ids)}", {}
    if {str(row.get("id")) for row in rows} != set(case_ids):
        return "hard_failed", "las filas no cubren las consultas preparadas", {}
    if int(meta.get("n_docs", -1)) != prepared_meta.get("n_corpus", -1):
        return (
            "hard_failed",
            f"documentos {meta.get('n_docs')} frente a {prepared_meta.get('n_corpus')}",
            {},
        )
    if not search_ext_data.injected_leak_check(len(case_ids), min(N_B_PROBES, len(case_ids))):
        return "hard_failed", "el detector no caza la fuga inyectada", {}
    n_b = min(N_B_PROBES, len(case_ids))
    leaks = search_ext_data.check_isolation(iso, len(case_ids), n_b)
    if leaks:
        return "hard_failed", "fuga real: " + "; ".join(leaks[:4]), {"iso": iso}
    dev_rows = [row for row in rows if splits_by_case.get(str(row.get("id"))) == "dev"]
    test_rows = [row for row in rows if splits_by_case.get(str(row.get("id"))) == "test"]
    if len(dev_rows) + len(test_rows) != len(rows):
        return "hard_failed", "hay filas fuera de dev y test", {}
    metrics = {
        "dev": search_ext_data.summarize_rows(dev_rows, grades_by_case, halves_by_case, HIT_AT),
        "test": search_ext_data.summarize_rows(test_rows, grades_by_case, halves_by_case, HIT_AT),
    }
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
            "dataset": "mldr-es",
            "splits": ["dev", "test"],
            "language": "es",
            "n_dev": len(dev_rows),
            "n_test": len(test_rows),
            "n_corpus": prepared_meta.get("n_corpus"),
            "n_distractors": prepared_meta.get("n_distractors"),
            "n_marked_decoys": prepared_meta.get("n_marked"),
            "index_s": meta.get("index_s"),
            "search_s": meta.get("search_s"),
            "qdrant_bytes": qdrant_delta,
            "smoke": prepared_meta.get("smoke", False),
        },
        "iso": iso,
        "metrics": metrics,
    }
    rerank_dev = metrics["dev"]["stages"]["rerank"]["all"]
    reason = (
        f"{len(dev_rows)} dev + {len(test_rows)} test, "
        f"rerank dev hit@5 {rerank_dev['recall']['@5']['rate']:.1%}, 0 fugas"
    )
    return "passed", reason, summary


def result_paths(smoke: bool) -> tuple[Path, Path]:
    """Rutas versionables del informe (el humo lleva `smoke`, no es final)."""
    results = REPO_ROOT / "eval" / "results"
    tag = f"smoke-{SEARCH_MLDR_DATE}" if smoke else SEARCH_MLDR_DATE
    return results / f"search-mldr-{tag}.md", results / f"search-mldr-{tag}.json"


def write_results(summary: dict[str, Any]) -> tuple[Path, Path]:
    """Escribe `eval/results/search-mldr-<fecha>.md` y `.json` (versionables)."""
    smoke = bool(summary["corpus"]["smoke"])
    md_path, json_path = result_paths(smoke)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps({"date": SEARCH_MLDR_DATE, "summary": summary}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    md_path.write_text(render_report(summary), encoding="utf-8")
    return md_path, json_path


def render_report(summary: dict[str, Any]) -> str:
    """Informe en español sencillo sobre el examen MLDR-es."""
    corpus = summary["corpus"]
    metrics = summary["metrics"]
    iso = summary["iso"]
    smoke_note = (
        "HUMO (smoke): subconjunto recortado para probar el instrumento, no es el "
        "resultado final. El examen completo mide 200 consultas de `dev` y 200 de "
        "`test` sobre los 9.551 documentos enteros."
        if corpus["smoke"]
        else "Examen completo: 200 consultas de `dev` y 200 de `test` sobre los "
        "9.551 documentos enteros."
    )

    def stage_row(split: str, stage: str, half: str) -> str:
        entry = metrics[split]["stages"][stage][half]

        def cell(k: int) -> str:
            block = entry["recall"][f"@{k}"]
            return f"@{k} {block['rate']:.4f} [{block['wilson_lo']:.4f}, {block['wilson_hi']:.4f}]"

        recalls = " ".join(cell(k) for k in HIT_AT)
        return (
            f"| {split} | {stage} | {half} | n={entry['n']} | {recalls} | "
            f"{entry['mrr10']:.4f} | {entry['ndcg10']:.4f} |"
        )

    lines = [
        f"# Examen de búsqueda MLDR-es ({SEARCH_MLDR_DATE})",
        "",
        smoke_note,
        "",
        "El examen pregunta al buscador con preguntas reales en español y comprueba",
        "si el documento largo que las responde (juzgado por personas) sale entre",
        "los primeros resultados. Cada documento entra ENTERO por el pipeline real",
        "y sale troceado en unos 25 fragmentos; cada etapa ordena fragmentos y el",
        "puesto del documento es el de su MEJOR fragmento (agrupación por",
        "documento). Ningún LLM crea etiquetas ni decide nada: la respuesta",
        "correcta sale de los juicios del conjunto y la nota la calcula un programa.",
        "",
        "Términos: `hit@k` es la parte de preguntas con su documento entre los k",
        "primeros (con un solo positivo por pregunta equivale al recall@k);",
        "`MRR@10` premia que el acierto salga arriba (media de 1/posición hasta el",
        "puesto 10); `nDCG@10` pesa además la nota de relevancia y la posición (1",
        "es perfecto). El intervalo de Wilson (95 %) dice entre qué valores puede",
        "estar el acierto real con las preguntas medidas. Cada consulta cae en",
        "selección o en confirmación por el hash de su id. `dev` sirve para mirar",
        "por mitades y `test` es la medida oficial: va aparte, sin barridos ni",
        "ajustes sobre ella.",
        "",
        "## Alcance",
        "",
        "Conjunto: MLDR-es, particiones `dev` (200) y `test` (200); solo esas dos,",
        "porque bge-m3 ya vio el `train` al entrenarse. Idioma: español.",
        f"Consultas: {corpus['n_dev']} dev + {corpus['n_test']} test; corpus: "
        f"{corpus['n_corpus']} documentos enteros.",
        f"Señuelos: {corpus['n_marked_decoys']} copias marcadas en otro tenant y otro dueño.",
        f"Dispositivo: {summary['device']} ({summary['gpu']}); commit {summary['commit']}.",
        f"Modelos: {summary['models']}.",
        "",
        "## Métricas por partición, etapa y mitad",
        "",
        "| part. | etapa | mitad | n | hit@1 @5 @10 @30 [Wilson 95 %] | MRR@10 | nDCG@10 |",
        "|---|---|---|---|---|---|---|",
    ]
    for split in ("dev", "test"):
        for stage in ("dense", "bm25", "fusion", "rerank"):
            for half in ("all", "selection", "confirmation"):
                lines.append(stage_row(split, stage, half))
    lines += [
        "",
        "Etapas: `dense` es solo vectores (bge-m3); `bm25` solo palabras (BM25);",
        "`fusion` mezcla ambas con RRF; `rerank` reordena las 30 de la fusión con",
        "el reordenador y se queda con 10. Cada lista de la etapa ordena",
        "fragmentos y se agrupa por documento antes de medir.",
        "",
        "## Aislamiento",
        "",
        "El examen vive en el tenant A con el dueño o1; las copias marcadas viven",
        "en el tenant B y en el tenant A con el dueño o2. Todas las consultas",
        "corren como A/o1 y ningún resultado puede traer puntos ajenos",
        "(0 fugas, comprobado por tenant, dueño y marcador). Además se repiten "
        f"{iso.get('b_queries')} consultas como B: B ve {iso.get('b_results')} "
        f"señuelos y 0 documentos de A (fugas de B: {iso.get('b_leaks')}).",
        "",
        "## Contaminación",
        "",
        "Aviso: bge-m3 vio el `train` de MLDR al entrenarse (está en sus datos de",
        "ajuste) y del reordenador se asume lo mismo (parte de bge-m3 sin mezcla",
        "publicada). Por eso el examen usa solo `dev` y `test`, nunca `train`; la",
        "cifra puede estar hinchada por memoria del modelo, no solo por búsqueda.",
        "",
        "## Coste",
        "",
        f"Ingesta: {corpus['index_s']} s; búsqueda: {corpus['search_s']} s; "
        f"latencia dev por consulta p50 {metrics['dev']['latency_ms']['p50']} ms y p95 "
        f"{metrics['dev']['latency_ms']['p95']} ms sobre este tamaño de índice; índice en "
        f"disco: {corpus['qdrant_bytes']} bytes (Qdrant desechable, borrado al terminar).",
        "",
    ]
    return "\n".join(lines)


def run(
    directory: Path,
    ssh_host: str | None,
    timeout: float = SEARCH_MLDR_TIMEOUT,
) -> dict[str, Any]:
    """Ejecuta la etapa search_mldr y escribe su log, su JSON y los resultados."""
    log_path = directory / "search_mldr.log"
    json_path = directory / "search_mldr.json"
    notes: list[str] = []

    def log(message: str) -> None:
        notes.append(message)
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(message + "\n")

    started = time.time()
    result: dict[str, Any] = {"state": "infra_error", "reason": "sin empezar"}
    try:
        if ssh_host is None:
            raise skynet.SkynetError("sin Skynet no hay GPU para la etapa search_mldr")
        options = read_options()
        queries_note = options.max_queries if options.max_queries else "todas"
        log(f"opciones: distractores={options.n_distractors} consultas={queries_note}")
        _, meta = prepare_mldr(options)
        for key, value in meta.items():
            log(f"preparado: {key}={value}")
        with gzip.open(
            datasets.PREPARED_DIR / MLDR_PREPARED_NAME, mode="rt", encoding="utf-8"
        ) as stream:
            prepared_payload = json.load(stream)
        prepared_meta = {
            "cases": prepared_payload["cases"],
            "n_corpus": len(prepared_payload["passages"]),
            "n_distractors": prepared_payload["meta"]["n_distractors"],
            "n_marked": len(prepared_payload["marked"]),
            "smoke": prepared_payload["meta"]["smoke"],
        }
        payload = search_ext.run_remote(
            ssh_host,
            directory.name,
            directory,
            log,
            log_path,
            time.time() + timeout,
            MLDR_PREPARED_NAME,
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
        result = {
            "state": "hard_failed",
            "reason": f"sellados: {exc}",
            "log": str(log_path),
            "json": str(json_path),
        }
    except ValueError as exc:
        result = {
            "state": "hard_failed",
            "reason": str(exc),
            "log": str(log_path),
            "json": str(json_path),
        }
    except skynet.SkynetError as exc:
        result = {
            "state": "infra_error",
            "reason": f"infraestructura: {exc}",
            "log": str(log_path),
            "json": str(json_path),
        }
    except (OSError, subprocess.SubprocessError) as exc:
        result = {
            "state": "infra_error",
            "reason": f"infraestructura: {exc}",
            "log": str(log_path),
            "json": str(json_path),
        }
    result.setdefault("log", str(log_path))
    result.setdefault("json", str(json_path))
    write_json(json_path, result)
    return result


__all__ = [
    "HIT_AT",
    "MLDR_PREPARED_NAME",
    "N_MLDR_DOCS",
    "SEARCH_MLDR_TIMEOUT",
    "SMOKE_DISTRACTORS",
    "SMOKE_QUERIES_PER_SPLIT",
    "corpus_ids",
    "prepare_mldr",
    "qrels_scores",
    "render_report",
    "result_paths",
    "run",
    "summarize",
    "write_results",
]
