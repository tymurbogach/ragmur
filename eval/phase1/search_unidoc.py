"""Etapa search_unidoc R05b+R06: ingesta robusta y búsqueda sobre PDF de UniDoc-Bench.

UniDoc-Bench trae preguntas reales en inglés sobre PDF reales (8 dominios,
200 preguntas por dominio). El portátil prepara una muestra fija por dominio
(los PDF que piden sus preguntas más relleno hasta 200, semilla `20261204`;
ver `eval/external/unidoc_sample.py`) y la envía al contenedor de cálculo de
Skynet junto con el código. El contenedor ingiere cada PDF por el pipeline
REAL (el mismo extractor `extract_pdf` y el mismo `Indexer.index` del
servicio, con los límites de la configuración sin tocar) y aplica las
comprobaciones R05a adaptadas (veredicto `ready` o `unsupported` con motivo,
localizadores de página válidos, reingesta sin duplicados, texto indexado
frente al suelo declarado, regla de mojibake). Después puntúa cada pregunta
en cuatro etapas (densa, BM25, fusión RRF y reordenador), igual que el motor
`search_ext` de R03/R04.

La medida oficial es a nivel de PÁGINA (un fragmento cuenta como acierto si su
página está en las páginas de evidencia del documento correcto); el nivel de
documento se deriva gratis. Las cifras en inglés van aparte de las de español.
"""

from __future__ import annotations

import gzip
import json
import subprocess
import tarfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from eval.external import loaders, unidoc_sample
from eval.external.registry import ensure
from eval.phase1 import datasets, search_ext, search_ext_data, skynet
from eval.phase1.runner import REPO_ROOT, code_tar_argv, read_commit, write_json
from eval.phase1.search_ext_data import N_B_PROBES, SEARCH_EXT_SEED

# Plazo de la etapa: 3 h (la ingesta completa ronda ~24 min más la búsqueda;
# la reingesta de comprobación la duplica: el plazo es ~3x la medida).
SEARCH_UNIDOC_TIMEOUT: Final[float] = 10800.0
# Fecha de los informes. M04 (2026-12-10) repite el examen con el desglose
# por tipo: fecha nueva para no pisar los informes R05b/R06 del 2026-12-04.
SEARCH_UNIDOC_DATE: Final[str] = "2026-12-10"
UNIDOC_PREPARED_NAME: Final[str] = "search_unidoc.json.gz"
# Cortes del acierto (hit@k: parte de preguntas con evidencia entre los k
# primeros) y MRR@10 (media de 1/posición del primer acierto hasta el 10).
HIT_AT: Final[tuple[int, ...]] = (1, 5, 10, 30)
# Desglose M04: por tipo de respuesta y por tipo de pregunta, solo para la
# fusión (con su techo a 30) y el reordenador, a nivel de página y documento.
BREAKDOWN_FIELDS: Final[tuple[str, ...]] = ("answer_type", "question_type")
BREAKDOWN_STAGES: Final[tuple[str, ...]] = ("fusion", "rerank")

ENV_DOMAINS: Final[str] = "RAGMUR_UNIDOC_DOMAINS"
ENV_PDFS: Final[str] = "RAGMUR_UNIDOC_PDFS"
ENV_QUESTIONS: Final[str] = "RAGMUR_UNIDOC_QUESTIONS"

# Ficheros que viajan al contenedor de cálculo (código + preparado + muestra).
# `eval/external` es obligatorio: el cálculo importa `unidoc_sample` al
# arrancar y sin él muere al importar sin dejar ni log ni marcador (humo
# `20261204T152127-1fcd73` colgado 17 min con solo `sleep` en marcha).
CODE_RELATIVES: Final[tuple[str, ...]] = (
    "src",
    "alembic.ini",
    "eval/__init__.py",
    "eval/phase1",
    "eval/external",
    "eval/.datasets/phase1/prepared",
)

# Gracia de arranque: sin pid, log ni salida en 60 s el cálculo nunca
# arrancó y la etapa falla alto en vez de esperar horas al plazo.
COMPUTE_STARTUP_GRACE_SECONDS: Final[float] = 60.0
# Latido de vigilancia: el proceso muerto se detecta en ≤ 10 s.
COMPUTE_WATCH_POLL_SECONDS: Final[float] = 10.0
# Módulos que el cálculo necesita al arrancar (comprobación en contenedor).
COMPUTE_IMPORT_CHECK: Final[str] = (
    "import eval.phase1.search_unidoc_compute, eval.external.unidoc_sample"
)
# Fichero donde se escribe la sonda (sin espacios: el ssh a Windows no cita).
COMPUTE_IMPORT_PROBE: Final[str] = "/tmp/search-unidoc-importcheck.py"


@dataclass(frozen=True, slots=True)
class UnidocOptions:
    """Qué mide el examen: dominios, PDF por dominio y preguntas por dominio.

    Sin variables de entorno es el examen COMPLETO (8 dominios, 200 PDF y las
    200 preguntas por dominio). Con recorte es un humo (smoke): p. ej.
    `RAGMUR_UNIDOC_DOMAINS=finance RAGMUR_UNIDOC_PDFS=20
    RAGMUR_UNIDOC_QUESTIONS=20` (1 dominio, 20 PDF y sus preguntas).
    """

    domains: tuple[str, ...]
    n_pdfs: int
    max_questions: int  # 0 significa todas las preguntas


def read_options(env: dict[str, str] | None = None) -> UnidocOptions:
    """Lee las opciones desde el entorno (inyectable para los tests)."""
    import os as _os

    source = _os.environ if env is None else env
    raw_domains = source.get(ENV_DOMAINS, "").strip()
    raw_pdfs = source.get(ENV_PDFS, "").strip()
    raw_questions = source.get(ENV_QUESTIONS, "").strip()
    try:
        domains = (
            tuple(sorted(part.strip() for part in raw_domains.split(",") if part.strip()))
            if raw_domains
            else unidoc_sample.UNIDOC_DOMAINS
        )
        n_pdfs = int(raw_pdfs) if raw_pdfs else unidoc_sample.PDFS_PER_DOMAIN
        max_questions = int(raw_questions) if raw_questions else 0
    except ValueError as exc:
        raise ValueError(f"opción {ENV_DOMAINS}/{ENV_PDFS}/{ENV_QUESTIONS} ilegible") from exc
    for domain in domains:
        if domain not in unidoc_sample.UNIDOC_DOMAINS:
            raise ValueError(f"dominio UniDoc inválido: {domain!r}")
    if n_pdfs <= 0 or max_questions < 0:
        raise ValueError("las opciones del examen UniDoc deben ser positivas")
    return UnidocOptions(domains=domains, n_pdfs=n_pdfs, max_questions=max_questions)


def is_smoke(options: UnidocOptions) -> bool:
    """Dice si las opciones recortan el examen completo (humo, no final)."""
    return (
        options.domains != unidoc_sample.UNIDOC_DOMAINS
        or options.n_pdfs != unidoc_sample.PDFS_PER_DOMAIN
        or options.max_questions != 0
    )


def sample_tag(options: UnidocOptions) -> str:
    """Carpeta de la muestra (`smoke-<dominio>-<n>` o `<ndom>x<n>`)."""
    if is_smoke(options):
        return f"smoke-{'-'.join(options.domains)}-{options.n_pdfs}"
    return f"{len(options.domains)}x{options.n_pdfs}"


def sample_root(tag: str) -> Path:
    """Raíz de la muestra extraída (fuera de Git, bajo `eval/.datasets`)."""
    return REPO_ROOT / "eval" / ".datasets" / "external" / "unidoc_pdfs" / tag


def tar_pdf_names(tar_path: Path) -> list[str]:
    """PDF reales de un tar (sin gemelos de macOS), ordenados."""
    with tarfile.open(tar_path, "r:gz") as archive:
        return sorted(
            member.name
            for member in archive.getmembers()
            if member.isfile() and unidoc_sample.is_real_pdf_member(member.name)
        )


def prepare_unidoc(options: UnidocOptions) -> tuple[Path, Path, dict[str, Any]]:
    """Prepara casos, muestra de PDF y preparado `.gz` que viaja al contenedor.

    Por dominio: las preguntas (todas o las `max_questions` primeras en orden
    del parquet), sus PDF requeridos más relleno hasta `n_pdfs`, y como
    preguntas del examen todas las del dominio cuyo PDF quedó en la muestra.
    Los PDF se extraen de forma segura a un directorio nuevo y vacío. Falla
    cerrado si un PDF requerido no está en el tar o si un sellado asoma.
    """
    from eval.external.registry import default_root

    sealed = datasets.sealed_precheck()
    if sealed:
        raise datasets.SealedError("; ".join(sealed))
    ensure()
    base = default_root()
    tag = sample_tag(options)
    dest_root = sample_root(tag)
    if dest_root.exists() and any(dest_root.iterdir()):
        raise ValueError(f"la muestra {dest_root} ya existe y no está vacía: borrarla primero")
    dest_root.mkdir(parents=True, exist_ok=True)
    exam_cases: list[loaders.PdfCase] = []
    pdfs_by_domain: dict[str, list[str]] = {}
    n_required_total = 0
    for index, domain in enumerate(options.domains):
        domain_cases = [case for case in loaders.iter_unidoc_cases(base) if case.domain == domain]
        if not domain_cases:
            raise ValueError(f"el dominio {domain} no trae preguntas")
        picked = domain_cases[: options.max_questions] if options.max_questions else domain_cases
        required = unidoc_sample.required_pdfs(picked)
        available = tar_pdf_names(base / "unidoc_bench" / unidoc_sample.tar_name_for_domain(domain))
        sample = unidoc_sample.sample_domain_pdfs(
            required, available, options.n_pdfs, SEARCH_EXT_SEED + index
        )
        in_sample = set(sample)
        for case in domain_cases:
            if f"{case.doc_id}.pdf" in in_sample:
                exam_cases.append(case)
        n_required_total += len(required)
        pdfs_by_domain[domain] = sample
        unidoc_sample.extract_sample(
            base / "unidoc_bench" / unidoc_sample.tar_name_for_domain(domain),
            dest_root / domain,
            sample,
        )
    if not exam_cases:
        raise ValueError("el examen UniDoc no tiene preguntas")
    payload = {
        "kind": "unidoc",
        "cases": [
            {
                "id": case.case_id,
                "domain": case.domain,
                "question": case.question,
                "question_type": _question_type(case),
                "answer_type": case.answer_type,
                "gt_pages": sorted(case.gt_pages),
                "doc_id": case.doc_id,
                "half": case.half,
            }
            for case in exam_cases
        ],
        "pdfs": pdfs_by_domain,
        "meta": {
            "dataset": "unidoc-bench",
            "language": "en",
            "domains": list(options.domains),
            "n_pdfs_per_domain": options.n_pdfs,
            "max_questions": options.max_questions,
            "seed": SEARCH_EXT_SEED,
            "smoke": is_smoke(options),
        },
    }
    prepared = datasets.PREPARED_DIR / UNIDOC_PREPARED_NAME
    prepared.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = prepared.with_name(prepared.name + ".tmp")
    with gzip.open(tmp_path, mode="wt", encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False)
    tmp_path.replace(prepared)
    notes = {
        "n_cases": len(exam_cases),
        "n_pdfs": sum(len(pdfs) for pdfs in pdfs_by_domain.values()),
        "n_required": n_required_total,
        "prepared": str(prepared),
        "pdf_root": str(dest_root),
        "bytes": prepared.stat().st_size,
    }
    return prepared, dest_root, notes


def _question_type(case: loaders.PdfCase) -> str:
    """Tipo de pregunta del caso (lo trae el parquet como `question_type`)."""
    return case.question_type


def doc_of_page(page_id: str) -> str:
    """Documento (`dominio/doc`) de un id de página de evidencia."""
    parts = page_id.split("/")
    if len(parts) != 3:
        raise ValueError(f"id de página inesperado: {page_id!r}")
    return "/".join(parts[:2])


def page_ranks(points: list[str]) -> list[str]:
    """Agrupa aciertos de fragmentos por página (quita duplicados en orden)."""
    return search_ext_data.dedup(points)


def doc_ranks(page_ids: list[str]) -> list[str]:
    """Agrupa aciertos de páginas por documento (el mejor fragmento manda)."""
    return search_ext_data.group_chunks_to_docs([doc_of_page(page) for page in page_ids])


def summarize_case(
    ranked_pages: list[str], gt_pages: frozenset[str], ats: tuple[int, ...] = HIT_AT
) -> dict[str, Any]:
    """Aciertos de una pregunta a nivel de página y de documento."""
    doc = {doc_of_page(page) for page in gt_pages}
    return {
        "page_hits": {f"@{k}": 1 if set(gt_pages) & set(ranked_pages[:k]) else 0 for k in ats},
        "doc_hits": {f"@{k}": 1 if doc & set(doc_ranks(ranked_pages)[:k]) else 0 for k in ats},
        "page_mrr10": search_ext_data.rr_at(ranked_pages, set(gt_pages), 10),
        "doc_mrr10": search_ext_data.rr_at(doc_ranks(ranked_pages), doc, 10),
    }


def summarize(
    prepared_meta: dict[str, Any], payload: dict[str, Any]
) -> tuple[str, str, dict[str, Any]]:
    """Valida el cálculo, comprueba el aislamiento y calcula las métricas.

    Duro (salida 1): cálculo incompleto, cifras que no cubren el preparado,
    detector ciego o fuga real. La calidad se publica tal cual, sin umbral.
    Métricas por dominio y por tipo de pregunta, con n e intervalo de Wilson;
    cada celda informa por mitad (selección, confirmación y todas).
    """
    cases = prepared_meta.get("cases", [])
    case_ids = [str(case["id"]) for case in cases]
    gt_by_case = {str(case["id"]): frozenset(case["gt_pages"]) for case in cases}
    domain_by_case = {str(case["id"]): str(case["domain"]) for case in cases}
    type_by_case = {str(case["id"]): str(case["question_type"]) for case in cases}
    half_by_case = {str(case["id"]): str(case["half"]) for case in cases}
    meta = payload.get("meta")
    rows = payload.get("rows")
    iso = payload.get("iso")
    pdf_rows = payload.get("pdf_rows")
    if (
        not isinstance(meta, dict)
        or not isinstance(rows, list)
        or not isinstance(iso, dict)
        or not isinstance(pdf_rows, list)
    ):
        return "hard_failed", "salida del cálculo ilegible", {}
    if len(rows) != len(case_ids):
        return "hard_failed", f"{len(rows)} casos puntuados frente a {len(case_ids)}", {}
    if {str(row.get("id")) for row in rows} != set(case_ids):
        return "hard_failed", "las filas no cubren las preguntas preparadas", {}
    if int(meta.get("n_docs", -1)) != int(prepared_meta.get("n_corpus", -1)):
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
    metrics = {
        "page": _summarize_level(
            rows, gt_by_case, domain_by_case, type_by_case, half_by_case, "page"
        ),
        "document": _summarize_level(
            rows, gt_by_case, domain_by_case, type_by_case, half_by_case, "document"
        ),
    }
    fields_by_case = {
        "answer_type": {
            str(case["id"]): str(case.get("answer_type") or "unknown") for case in cases
        },
        "question_type": type_by_case,
    }
    breakdown = {
        level: {
            field: _breakdown(rows, gt_by_case, half_by_case, fields_by_case[field], level)
            for field in BREAKDOWN_FIELDS
        }
        for level in ("page", "document")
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
            "dataset": "unidoc-bench",
            "language": "en",
            "domains": prepared_meta.get("domains"),
            "n_cases": len(case_ids),
            "n_corpus": prepared_meta.get("n_corpus"),
            "n_distractors": prepared_meta.get("n_distractors"),
            "n_marked_decoys": prepared_meta.get("n_marked"),
            "index_s": meta.get("index_s"),
            "search_s": meta.get("search_s"),
            "qdrant_bytes": qdrant_delta,
            "smoke": prepared_meta.get("smoke", False),
        },
        "iso": iso,
        "pdf_table": pdf_rows,
        "metrics": metrics,
        "breakdown": breakdown,
    }
    rerank = metrics["page"]["overall"]["all_types"]["rerank"]["all"]
    reason = (
        f"{len(case_ids)} preguntas, rerank página hit@5 {rerank['hits']['@5']['rate']:.1%}, "
        f"{_verdict_counts(pdf_rows)}, 0 fugas"
    )
    return "passed", reason, summary


def _verdict_counts(pdf_rows: list[dict[str, Any]]) -> str:
    ready = sum(1 for row in pdf_rows if row.get("verdict") == "ready")
    unsupported = sum(1 for row in pdf_rows if row.get("verdict") == "unsupported")
    failed = sum(1 for row in pdf_rows if row.get("verdict") == "fail")
    return f"{ready} listos, {unsupported} no admitidos, {failed} fallos"


def _summarize_level(
    rows: list[dict[str, Any]],
    gt_by_case: dict[str, frozenset[str]],
    domain_by_case: dict[str, str],
    type_by_case: dict[str, str],
    half_by_case: dict[str, str],
    level: str,
) -> dict[str, Any]:
    """Agrega un nivel (página o documento) por dominio, tipo, etapa y mitad."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        case_id = str(row["id"])
        key = (domain_by_case.get(case_id, "?"), type_by_case.get(case_id, "?"))
        groups.setdefault(key, []).append(row)
    domains = sorted({domain for domain, _ in groups})
    out: dict[str, Any] = {
        "overall": {"all_types": _aggregate(rows, gt_by_case, half_by_case, level)}
    }
    for domain in domains:
        domain_rows = [row for row in rows if domain_by_case.get(str(row["id"])) == domain]
        out[domain] = {"all_types": _aggregate(domain_rows, gt_by_case, half_by_case, level)}
        for qtype in sorted({type_by_case.get(str(row["id"]), "?") for row in domain_rows}):
            subset = [row for row in domain_rows if type_by_case.get(str(row["id"])) == qtype]
            out[domain][qtype] = _aggregate(subset, gt_by_case, half_by_case, level)
    return out


def _breakdown(
    rows: list[dict[str, Any]],
    gt_by_case: dict[str, frozenset[str]],
    half_by_case: dict[str, str],
    field_by_case: dict[str, str],
    level: str,
) -> dict[str, Any]:
    """Métricas por valor de un campo (todos los dominios juntos).

    Solo fusión y reordenador (`BREAKDOWN_STAGES`), con hit@k, Wilson y
    MRR@10 por mitad. Es un bloque aparte de `metrics` para no cambiar las
    claves ni las cifras del informe R06.
    """
    out: dict[str, Any] = {}
    for value in sorted(set(field_by_case.values())):
        subset = [row for row in rows if field_by_case.get(str(row["id"])) == value]
        aggregate = _aggregate(subset, gt_by_case, half_by_case, level)
        out[value] = {
            "n": len(subset),
            "stages": {stage: aggregate[stage] for stage in BREAKDOWN_STAGES},
        }
    return out


def _aggregate(
    rows: list[dict[str, Any]],
    gt_by_case: dict[str, frozenset[str]],
    half_by_case: dict[str, str],
    level: str,
) -> dict[str, Any]:
    """Métricas de un grupo por etapa y por mitad (hit@k con Wilson, MRR@10)."""
    out: dict[str, Any] = {}
    for stage in search_ext_data.STAGES_4:
        per_half: dict[str, Any] = {}
        for half in (*search_ext_data.HALVES, "all"):
            subset = [
                row for row in rows if half == "all" or half_by_case.get(str(row["id"])) == half
            ]
            scored = [
                summarize_case(list(row.get(stage, [])), gt_by_case[str(row["id"])])
                for row in subset
            ]
            key = "page_hits" if level == "page" else "doc_hits"
            mrr_key = "page_mrr10" if level == "page" else "doc_mrr10"
            hits = {
                f"@{k}": search_ext_data.rate_with_wilson(
                    sum(item[key][f"@{k}"] for item in scored), len(subset)
                )
                for k in HIT_AT
            }
            mrr = round(sum(item[mrr_key] for item in scored) / len(scored), 4) if scored else 0.0
            per_half[half] = {"n": len(subset), "hits": hits, "mrr10": mrr}
        out[stage] = per_half
    return out


def result_paths(smoke: bool) -> tuple[tuple[Path, Path], tuple[Path, Path]]:
    """Rutas versionables de los dos informes (el humo lleva `smoke`, no es final)."""
    results = REPO_ROOT / "eval" / "results"
    tag = f"smoke-{SEARCH_UNIDOC_DATE}" if smoke else SEARCH_UNIDOC_DATE
    return (
        (results / f"pdf-ingest-unidoc-{tag}.md", results / f"pdf-ingest-unidoc-{tag}.json"),
        (results / f"search-unidoc-{tag}.md", results / f"search-unidoc-{tag}.json"),
    )


def write_results(summary: dict[str, Any]) -> tuple[Path, Path, Path, Path]:
    """Escribe los informes R05b (ingesta) y R06 (búsqueda), `.md` y `.json`."""
    smoke = bool(summary["corpus"]["smoke"])
    (pdf_md, pdf_json), (search_md, search_json) = result_paths(smoke)
    pdf_md.parent.mkdir(parents=True, exist_ok=True)
    for path, payload in (
        (pdf_json, {"date": SEARCH_UNIDOC_DATE, "kind": "pdf-ingest-unidoc", "summary": summary}),
        (search_json, {"date": SEARCH_UNIDOC_DATE, "kind": "search-unidoc", "summary": summary}),
    ):
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    pdf_md.write_text(render_pdf_report(summary), encoding="utf-8")
    search_md.write_text(render_report(summary), encoding="utf-8")
    return pdf_md, pdf_json, search_md, search_json


def render_pdf_report(summary: dict[str, Any]) -> str:
    """Informe R05b en español sencillo: tabla por dominio con veredictos."""
    corpus = summary["corpus"]
    rows = summary.get("pdf_table", [])
    by_domain: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if isinstance(row, dict):
            by_domain.setdefault(str(row.get("domain", "?")), []).append(row)
    lines = [
        f"# Ingesta robusta de PDF de UniDoc-Bench ({SEARCH_UNIDOC_DATE})",
        "",
        "HUMO (smoke): subconjunto recortado, no es el resultado final."
        if corpus["smoke"]
        else "Examen completo: 200 PDF por dominio (los de sus preguntas más relleno).",
        "",
        "Cada PDF real entra por el pipeline real (el mismo extractor y el mismo",
        "indexador del servicio) y se comprueba: veredicto `ready` (listo) o",
        "`unsupported` (no admitido con motivo: sin texto extraíble o PDF",
        "inválido/protegido); localizadores de página válidos (1 hasta el número",
        "de páginas); reingesta sin duplicados; texto indexado de al menos el",
        "80 % del extraído; y texto sin mojibake (decodificación rota) ni",
        "caracteres de control por encima del 1 % por fragmento. Datos en inglés:",
        "las cifras van aparte de las de español.",
        "",
        "## Tabla por dominio",
        "",
        "| dominio | PDF | páginas | chunks | s/PDF | listos | no admitidos | fallos |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for domain in sorted(by_domain):
        group = by_domain[domain]
        pages = sum(int(row.get("pages", 0) or 0) for row in group)
        chunks = sum(int(row.get("chunks", 0) or 0) for row in group)
        seconds = [float(row.get("seconds", 0) or 0) for row in group]
        mean_s = round(sum(seconds) / len(seconds), 1) if seconds else 0.0
        ready = sum(1 for row in group if row.get("verdict") == "ready")
        unsupported = sum(1 for row in group if row.get("verdict") == "unsupported")
        failed = sum(1 for row in group if row.get("verdict") == "fail")
        lines.append(
            f"| {domain} | {len(group)} | {pages} | {chunks} | {mean_s} | "
            f"{ready} | {unsupported} | {failed} |"
        )
    rejected = [
        row
        for row in rows
        if isinstance(row, dict) and row.get("verdict") in ("unsupported", "fail")
    ]
    lines += ["", "## Rechazados con motivo", ""]
    if not rejected:
        lines.append("Ninguno: todos los PDF quedaron listos.")
    else:
        lines += ["| PDF | veredicto | motivo |", "|---|---|---|"]
        for row in rejected[:50]:
            lines.append(f"| {row.get('pdf')} | {row.get('verdict')} | {row.get('reason')} |")
        if len(rejected) > 50:
            lines.append(f"| … | | {len(rejected) - 50} más en el JSON |")
    lines += [
        "",
        "## Aislamiento y contaminación",
        "",
        "El examen vive en el tenant A con el dueño o1; las copias marcadas de",
        "páginas de evidencia viven en el tenant B y en A con el dueño o2 (0",
        "fugas exigibles). UniDoc-Bench es de 2025, posterior a bge-m3 (2024-02)",
        "y al reordenador: no consta que los vieran (sin evidencia de",
        "contaminación).",
        "",
        "## Coste",
        "",
        f"Ingesta: {corpus.get('index_s')} s; índice en disco: {corpus.get('qdrant_bytes')} "
        f"bytes (Qdrant desechable, borrado al terminar). Dispositivo: {summary.get('device')} "
        f"({summary.get('gpu')}); commit {summary.get('commit')}.",
        "",
    ]
    return "\n".join(lines)


def render_report(summary: dict[str, Any]) -> str:
    """Informe R06 en español sencillo: búsqueda por página y por documento."""
    corpus = summary["corpus"]
    metrics = summary["metrics"]
    iso = summary["iso"]

    def cell(block: dict[str, Any], k: int) -> str:
        hit = block[f"@{k}"]
        return f"@{k} {hit['rate']:.4f} [{hit['wilson_lo']:.4f}, {hit['wilson_hi']:.4f}]"

    def stage_row(level: str, domain: str, qtype: str, stage: str, half: str) -> str:
        entry = metrics[level][domain][qtype][stage][half]
        recalls = " ".join(cell(entry["hits"], k) for k in HIT_AT)
        row = f"| {domain} | {qtype} | {stage} | {half} | n={entry['n']} | {recalls} |"
        return f"{row} {entry['mrr10']:.4f} |"

    lines = [
        f"# Examen de búsqueda UniDoc-Bench ({SEARCH_UNIDOC_DATE})",
        "",
        "HUMO (smoke): subconjunto recortado para probar el instrumento, no es el"
        " resultado final. El examen completo mide las 200 preguntas de cada uno"
        " de los 8 dominios sobre 200 PDF por dominio."
        if corpus["smoke"]
        else "Examen completo: las 200 preguntas de cada uno de los 8 dominios sobre"
        " 200 PDF por dominio (los de sus preguntas más relleno).",
        "",
        "El examen pregunta al buscador con preguntas reales en inglés sobre PDF",
        "reales y comprueba si la PÁGINA de evidencia (juzgada por personas) sale",
        "entre los primeros fragmentos. Cada fragmento cuenta como acierto si su",
        "página está en las páginas de evidencia del documento correcto. El nivel",
        "de documento se deriva gratis (el documento del mejor fragmento). Ningún",
        "LLM crea etiquetas ni decide nada: la respuesta correcta sale del",
        "conjunto y la nota la calcula un programa.",
        "",
        "Términos: `hit@k` es la parte de preguntas con evidencia entre los k",
        "primeros; `MRR@10` premia que el acierto salga arriba (media de",
        "1/posición hasta el puesto 10). El intervalo de Wilson (95 %) dice entre",
        "qué valores puede estar el acierto real con las preguntas medidas. Cada",
        "pregunta cae en selección o en confirmación por el hash de su id. Datos",
        "en inglés: las cifras van aparte de las de español.",
        "",
        "## Alcance",
        "",
        "Conjunto: UniDoc-Bench (partición oficial de test: sin barridos ni ajustes",
        f"sobre ella). Dominios: {', '.join(corpus['domains'])}. Preguntas:",
        f"{corpus['n_cases']}; PDF: {corpus['n_corpus']}.",
        f"Señuelos: {corpus['n_marked_decoys']} copias marcadas de páginas de",
        "evidencia en otro tenant y otro dueño.",
        f"Dispositivo: {summary['device']} ({summary['gpu']}); commit {summary['commit']}.",
        f"Modelos: {summary['models']}.",
        "",
        "## Métricas a nivel de página por dominio (todas las preguntas)",
        "",
        "| dominio | tipo | etapa | mitad | n | hit@1 @5 @10 @30 [Wilson 95 %] | MRR@10 |",
        "|---|---|---|---|---|---|---|",
    ]
    for domain in sorted(metrics["page"]):
        if domain == "overall":
            continue
        for stage in search_ext_data.STAGES_4:
            for half in ("all", "selection", "confirmation"):
                lines.append(stage_row("page", domain, "all_types", stage, half))
    lines += [
        "",
        "## Métricas a nivel de documento por dominio (todas las preguntas)",
        "",
        "| dominio | tipo | etapa | mitad | n | hit@1 @5 @10 @30 [Wilson 95 %] | MRR@10 |",
        "|---|---|---|---|---|---|---|",
    ]
    for domain in sorted(metrics["document"]):
        if domain == "overall":
            continue
        for stage in search_ext_data.STAGES_4:
            for half in ("all", "selection", "confirmation"):
                lines.append(stage_row("document", domain, "all_types", stage, half))
    lines += [
        "",
        "Etapas: `dense` es solo vectores (bge-m3); `bm25` solo palabras (BM25);",
        "`fusion` mezcla ambas con RRF; `rerank` reordena las 30 de la fusión con",
        "el reordenador y se queda con 10.",
        "",
        *_render_breakdown(summary.get("breakdown")),
        "## Aislamiento",
        "",
        "El examen vive en el tenant A con el dueño o1; las copias marcadas viven",
        "en el tenant B y en el tenant A con el dueño o2. Todas las preguntas",
        "corren como A/o1 y ningún resultado puede traer puntos ajenos",
        "(0 fugas, comprobado por tenant, dueño y marcador). Además se repiten "
        f"{iso.get('b_queries')} preguntas como B: B ve {iso.get('b_results')} "
        f"señuelos y 0 páginas de A (fugas de B: {iso.get('b_leaks')}).",
        "",
        "## Contaminación",
        "",
        "Aviso: UniDoc-Bench es de 2025, posterior a bge-m3 (2024-02); no consta",
        "que el modelo ni el reordenador vieran sus datos (sin evidencia de",
        "contaminación en las fuentes revisadas). Aun así la cifra puede estar",
        "influida por memoria del modelo, no solo por búsqueda.",
        "",
        "## Coste",
        "",
        f"Ingesta: {corpus['index_s']} s; búsqueda: {corpus['search_s']} s; índice en "
        f"disco: {corpus['qdrant_bytes']} bytes (Qdrant desechable, borrado al terminar).",
        "",
    ]
    return "\n".join(lines)


def _render_breakdown(breakdown: Any) -> list[str]:
    """Tablas del desglose M04 por tipo de respuesta y de pregunta."""
    if not isinstance(breakdown, dict):
        return []

    def cell(block: dict[str, Any], k: int) -> str:
        hit = block["hits"][f"@{k}"]
        return f"@{k} {hit['rate']:.4f} [{hit['wilson_lo']:.4f}, {hit['wilson_hi']:.4f}]"

    lines = [
        "## Desglose por tipo de respuesta y por tipo de pregunta",
        "",
        "Todos los dominios juntos. `answer_type` dice dónde está la respuesta",
        "en el PDF: `text_only` (solo en el texto), `table_required` (hace falta",
        "una tabla), `image_only` (solo en una imagen: un buscador de texto sin",
        "OCR no la puede leer) e `image_plus_text_as_answer` (imagen más texto).",
        "`question_type` es el tipo de pregunta del conjunto (dato literal,",
        "comparación, causa, resumen...).",
        "",
        "La fusión da 30 candidatos y su @30 es el TECHO: lo que la fusión no",
        "trae entre sus 30, el reordenador ya no lo puede subir. El reordenador",
        "solo devuelve 10, así que su @30 es igual a su @10 y no se repite aquí",
        "(está en el JSON). Cada celda: tasa y [Wilson 95 %]; las mitades de",
        "selección y confirmación están en el JSON.",
        "",
    ]
    for level, title in (("page", "página"), ("document", "documento")):
        for field in BREAKDOWN_FIELDS:
            block = breakdown.get(level, {}).get(field, {})
            lines += [
                f"### Nivel de {title}, por `{field}`",
                "",
                "| valor | n | fusion @1 @5 @10 @30 | rerank @1 @5 @10 |",
                "|---|---|---|---|",
            ]
            for value, entry in block.items():
                fusion = entry["stages"]["fusion"]["all"]
                rerank = entry["stages"]["rerank"]["all"]
                fusion_cells = " ".join(cell(fusion, k) for k in (1, 5, 10, 30))
                rerank_cells = " ".join(cell(rerank, k) for k in (1, 5, 10))
                lines.append(f"| {value} | n={entry['n']} | {fusion_cells} | {rerank_cells} |")
            lines.append("")
    return lines


def copy_code_with_pdfs(host: str, api: str, log_path: Path, pdf_root: Path) -> None:
    """Copia el código, los preparados y la muestra de PDF al contenedor."""
    import subprocess as _subprocess

    relatives = [
        *CODE_RELATIVES,
        str(pdf_root.relative_to(REPO_ROOT)),
    ]
    skynet.remote(host, "docker", "exec", api, "mkdir", "-p", "/tmp/code")
    with log_path.open("ab") as handle:
        tar_proc = _subprocess.Popen(
            code_tar_argv(relatives),
            cwd=REPO_ROOT,
            stdout=_subprocess.PIPE,
            stderr=_subprocess.STDOUT,
        )
        try:
            ssh_proc = _subprocess.Popen(
                [
                    "ssh",
                    *skynet.SSH_OPTIONS,
                    host,
                    "docker",
                    "exec",
                    "-i",
                    api,
                    "tar",
                    "--no-same-owner",
                    "--no-overwrite-dir",
                    "-xzf",
                    "-",
                    "-C",
                    "/tmp/code",
                ],
                stdin=tar_proc.stdout,
                stdout=handle,
                stderr=_subprocess.STDOUT,
            )
            if tar_proc.stdout is not None:
                tar_proc.stdout.close()
            ssh_code = ssh_proc.wait(timeout=1800.0)
            tar_code = tar_proc.wait(timeout=60.0)
        finally:
            for proc in (tar_proc, ssh_proc):
                if proc.poll() is None:
                    proc.kill()
        if tar_code != 0 or ssh_code != 0:
            raise skynet.SkynetError(f"copia de código fallida: tar={tar_code} ssh={ssh_code}")


def ensure_compute_imports(host: str, api: str) -> None:
    """Comprueba en el contenedor que el cálculo y sus módulos importan.

    Caza en segundos (no en horas) un envío incompleto: si falta algo como
    `eval/external`, el cálculo moriría al importar sin dejar ni log ni
    marcador de error y la espera colgaría hasta el plazo. La sonda viaja
    por la entrada estándar (como la reanudación de `search_ext`): el ssh a
    Windows no cita los espacios y un `python -c` con espacios no llega
    intacto al contenedor.
    """
    import subprocess as _subprocess

    try:
        sent = _subprocess.run(
            [
                "ssh",
                *skynet.SSH_OPTIONS,
                host,
                "docker",
                "exec",
                "-i",
                api,
                "tee",
                COMPUTE_IMPORT_PROBE,
            ],
            input=(COMPUTE_IMPORT_CHECK + "\n").encode("utf-8"),
            capture_output=True,
            timeout=180.0,
        )
    except OSError as exc:
        raise skynet.SkynetError(f"no se pudo enviar la sonda de importaciones: {exc}") from exc
    except _subprocess.TimeoutExpired as exc:
        raise skynet.SkynetError("envío de la sonda de importaciones agotado") from exc
    if sent.returncode != 0:
        raise skynet.SkynetError("el contenedor no aceptó la sonda de importaciones")
    try:
        skynet.remote(host, "docker", "exec", api, "/app/.venv/bin/python", COMPUTE_IMPORT_PROBE)
    except skynet.SkynetError as exc:
        raise skynet.SkynetError(
            f"el contenedor no importa el cálculo search_unidoc: {exc}"
        ) from exc


def compute_pid(host: str, api: str) -> int | None:
    """PID del cálculo según su marcador; None si aún no arrancó."""
    try:
        out = skynet.remote(host, "docker", "exec", api, "cat", "/tmp/search-ext-pid")
    except skynet.SkynetError:
        return None
    try:
        return int(out.strip().split()[0])
    except (ValueError, IndexError):
        return None


def compute_process_dead(host: str, api: str, pid: int) -> bool:
    """Dice si el proceso del cálculo ya no vive en el contenedor."""
    try:
        skynet.remote(host, "docker", "exec", api, "test", "-d", f"/proc/{pid}")
    except skynet.SkynetError:
        return True
    return False


def compute_output_present(host: str, api: str) -> bool:
    """Dice si el cálculo dejó salida parcial o final."""
    try:
        skynet.remote(host, "docker", "exec", api, "test", "-f", "/tmp/search-ext-out.json")
    except skynet.SkynetError:
        return False
    return True


def wait_compute(
    host: str,
    api: str,
    directory: Path,
    deadline: float,
    log: Any,
) -> dict[str, Any]:
    """Espera el marcador final del cálculo search_unidoc con vigilancia.

    Falla alto y pronto, sin esperar al plazo: con el marcador de error, si
    el proceso muere sin marcador final, si el contenedor muere, o si no hay
    ninguna señal de vida (pid, log ni salida) tras la gracia de arranque
    (el cálculo nunca arrancó). Guarda avances en el parcial para reanudar
    con el mismo `run_id`.
    """
    launched = time.time()
    pid: int | None = None
    fetched = 0
    partial_path = directory / search_ext.PARTIAL_NAME
    while time.time() < deadline:
        if search_ext.compute_done(host, api):
            payload: dict[str, Any] = json.loads(
                search_ext.collect_text(host, api, "/tmp/search-ext-out.json")
            )
            if not isinstance(payload, dict):
                raise skynet.SkynetError("salida del cálculo ilegible")
            return payload
        error = search_ext.compute_error(host, api)
        if error is not None:
            raise skynet.SkynetError(f"el cálculo search_unidoc falló: {error[:500]}")
        if pid is None:
            pid = compute_pid(host, api)
        if pid is not None and compute_process_dead(host, api, pid):
            raise skynet.SkynetError(
                "el cálculo search_unidoc murió sin dejar marcador final "
                "(el parcial guarda el avance: reanuda con el mismo run_id)"
            )
        if not search_ext.container_alive(host, api):
            raise skynet.SkynetError("el contenedor de cálculo murió antes de terminar")
        if (
            pid is None
            and time.time() - launched > COMPUTE_STARTUP_GRACE_SECONDS
            and not compute_output_present(host, api)
            and search_ext.read_progress(host, api) == 0
        ):
            raise skynet.SkynetError(
                "el cálculo search_unidoc no arrancó en "
                f"{COMPUTE_STARTUP_GRACE_SECONDS:.0f} s: sin pid, log ni salida "
                "(¿código sin copiar o entrada errónea?)"
            )
        done = search_ext.read_progress(host, api)
        if done - fetched >= search_ext_data.PROGRESS_EVERY:
            try:
                partial = json.loads(search_ext.collect_text(host, api, "/tmp/search-ext-out.json"))
                if isinstance(partial, dict) and isinstance(partial.get("rows"), list):
                    snapshot = {
                        "rows": partial["rows"],
                        "iso": partial.get("iso", {}),
                        "ingested": partial.get("ingested", []),
                        "b_done": partial.get("b_done", 0),
                    }
                    partial_path.write_text(
                        json.dumps(snapshot, ensure_ascii=False), encoding="utf-8"
                    )
                    fetched = len(partial["rows"])
                    log(f"avance guardado: {fetched} preguntas")
            except skynet.SkynetError as exc:
                log(f"avance no disponible aún: {exc}")
        log("cálculo en curso...")
        time.sleep(COMPUTE_WATCH_POLL_SECONDS)
    raise skynet.SkynetError("plazo del cálculo agotado")


def run_remote(
    host: str,
    run_id: str,
    directory: Path,
    log: Any,
    log_path: Path,
    deadline: float,
    prepared_name: str = UNIDOC_PREPARED_NAME,
    pdf_root: Path | None = None,
) -> dict[str, Any]:
    """Levanta Qdrant y el contenedor GPU, calcula, recoge y limpia siempre."""
    from eval.phase1.pilot import du_qdrant

    if pdf_root is None:
        raise skynet.SkynetError("falta la raíz de PDF de la muestra")
    from eval.phase1.nli import deploy_snapshot, wait_for_gpu

    snapshot_before = deploy_snapshot(host)
    network = skynet.create_network(host, run_id)
    qdrant = ""
    api = ""
    try:
        wait_for_gpu(host, min(deadline, time.time() + search_ext.VRAM_WAIT_SECONDS), log)
        qdrant = skynet.run_qdrant(host, run_id, network)
        qdrant_empty = du_qdrant(host, qdrant)
        api = search_ext.start_api(host, run_id, network, qdrant)
        copy_code_with_pdfs(host, api, log_path, pdf_root)
        ensure_compute_imports(host, api)
        partial_path = directory / search_ext.PARTIAL_NAME
        resume_args: list[str] = []
        if partial_path.is_file():
            snapshot = json.loads(partial_path.read_text(encoding="utf-8"))
            search_ext.send_resume(host, api, snapshot)
            resume_args = ["--resume", "/tmp/search-ext-resume.json"]
            log(f"reanudación: {len(snapshot.get('rows', []))} preguntas ya puntuadas")
        tag = pdf_root.name
        skynet.remote(
            host,
            "docker",
            "exec",
            "-d",
            api,
            "/app/.venv/bin/python",
            "-m",
            "eval.phase1.search_unidoc_compute",
            "--prepared",
            f"/tmp/code/eval/.datasets/phase1/prepared/{prepared_name}",
            "--pdf-root",
            f"/tmp/code/eval/.datasets/external/unidoc_pdfs/{tag}",
            "--out",
            "/tmp/search-ext-out.json",
            "--log",
            "/tmp/search-ext-run.log",
            *resume_args,
        )
        payload = wait_compute(host, api, directory, deadline, log)
        # El parcial es de esta etapa: si queda, la etapa siguiente de la misma
        # ejecución lo reanudaría con filas ajenas.
        (directory / search_ext.PARTIAL_NAME).unlink(missing_ok=True)
        try:
            container_log = skynet.remote(
                host, "docker", "exec", api, "cat", "/tmp/search-ext-run.log"
            )
            log(f"contenedor: {container_log.strip()[-2000:]}")
        except skynet.SkynetError:
            log("contenedor: sin log interno")
        if not isinstance(payload, dict):
            raise skynet.SkynetError("salida del cálculo ilegible")
        payload["qdrant_bytes_empty"] = qdrant_empty
        payload["qdrant_bytes_full"] = du_qdrant(host, qdrant)
        return payload
    finally:
        if api:
            skynet.stop_container(host, api)
        if qdrant:
            skynet.stop_container(host, qdrant)
        skynet.remove_network(host, network)
        after = deploy_snapshot(host)
        if after != snapshot_before:
            raise skynet.SkynetError(
                f"el despliegue cambió: antes {sorted(snapshot_before)} ahora {sorted(after)}"
            )


def run(
    directory: Path,
    ssh_host: str | None,
    timeout: float = SEARCH_UNIDOC_TIMEOUT,
) -> dict[str, Any]:
    """Ejecuta la etapa search_unidoc y escribe su log, su JSON y los resultados."""
    log_path = directory / "search_unidoc.log"
    json_path = directory / "search_unidoc.json"
    notes: list[str] = []

    def log(message: str) -> None:
        notes.append(message)
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(message + "\n")

    started = time.time()
    result: dict[str, Any] = {"state": "infra_error", "reason": "sin empezar"}
    try:
        if ssh_host is None:
            raise skynet.SkynetError("sin Skynet no hay GPU para la etapa search_unidoc")
        options = read_options()
        queries_note = options.max_questions if options.max_questions else "todas"
        dominios = ",".join(options.domains)
        log(f"opciones: dominios={dominios} pdfs={options.n_pdfs} preguntas={queries_note}")
        _, pdf_root, meta = prepare_unidoc(options)
        for key, value in meta.items():
            log(f"preparado: {key}={value}")
        with gzip.open(
            datasets.PREPARED_DIR / UNIDOC_PREPARED_NAME, mode="rt", encoding="utf-8"
        ) as stream:
            prepared_payload = json.load(stream)
        prepared_meta = {
            "cases": prepared_payload["cases"],
            "domains": prepared_payload["meta"]["domains"],
            "n_corpus": sum(len(pdfs) for pdfs in prepared_payload["pdfs"].values()),
            "n_distractors": sum(len(pdfs) for pdfs in prepared_payload["pdfs"].values())
            - len({case["doc_id"] for case in prepared_payload["cases"]}),
            "n_marked": search_ext_data.N_MARKED_DECOYS,
            "smoke": prepared_payload["meta"]["smoke"],
        }
        payload = run_remote(
            ssh_host,
            directory.name,
            directory,
            log,
            log_path,
            time.time() + timeout,
            pdf_root=pdf_root,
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
            md_paths = write_results(summary)
            result["report"] = str(md_paths[2])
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
    "BREAKDOWN_FIELDS",
    "BREAKDOWN_STAGES",
    "CODE_RELATIVES",
    "COMPUTE_IMPORT_CHECK",
    "COMPUTE_IMPORT_PROBE",
    "COMPUTE_STARTUP_GRACE_SECONDS",
    "COMPUTE_WATCH_POLL_SECONDS",
    "ENV_DOMAINS",
    "ENV_PDFS",
    "ENV_QUESTIONS",
    "HIT_AT",
    "SEARCH_UNIDOC_DATE",
    "SEARCH_UNIDOC_TIMEOUT",
    "UNIDOC_PREPARED_NAME",
    "UnidocOptions",
    "compute_output_present",
    "compute_pid",
    "compute_process_dead",
    "copy_code_with_pdfs",
    "doc_of_page",
    "doc_ranks",
    "ensure_compute_imports",
    "is_smoke",
    "page_ranks",
    "prepare_unidoc",
    "read_options",
    "render_pdf_report",
    "render_report",
    "result_paths",
    "run",
    "run_remote",
    "sample_root",
    "sample_tag",
    "summarize",
    "summarize_case",
    "tar_pdf_names",
    "wait_compute",
    "write_results",
]
