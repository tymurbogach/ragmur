"""S02: búsqueda sobre PDF en español con preguntas escritas por personas.

Reutiliza el motor de `search_unidoc` (ingesta por el camino real, página como
unidad de evidencia, aislamiento entre tenants) con dos fuentes en español:
`ragquas` (PDF generados desde las páginas web de RAGQuAS) y `boe` (PDF reales
de boe.es con las 20 preguntas de oro hechas a mano).

Uso: `uv run python -m eval.phase1.search_es_pdf prepare` y después
`uv run python -m eval.phase1.search_es_pdf run` (ejecuta en Skynet).
Las cifras en español de PDF van aparte de las de UniDoc (inglés).
"""

from __future__ import annotations

import argparse
import gzip
import json
import random
import sys
import time
from pathlib import Path
from typing import Any

from eval.external import es_pdf_sample as sample
from eval.external.registry import default_root
from eval.phase1 import datasets, search_ext_data, search_unidoc, skynet
from eval.phase1.runner import REPO_ROOT, write_json

PREPARED_NAME = "search_es_pdf.json.gz"
TAG = "es-pdf"
S02_DATE = "2026-12-05"
RESULTS = REPO_ROOT / "eval" / "results"
CACHE = Path.home() / ".local/share/ragmur/external-benchmarks/boe_pdfs"
TIMEOUT = 7200.0


def prepare() -> dict[str, Any]:
    """Genera los PDF de ragquas, descarga los de BOE y escribe el preparado."""
    sealed = datasets.sealed_precheck()
    if sealed:
        raise datasets.SealedError("; ".join(sealed))
    base = default_root()
    dest = search_unidoc.sample_root(TAG)
    if dest.exists() and any(dest.iterdir()):
        raise ValueError(f"la muestra {dest} ya existe y no está vacía: borrarla primero")
    dest.mkdir(parents=True, exist_ok=True)
    pdfs: dict[str, list[str]] = {"ragquas": [], "boe": []}
    rows: list[dict[str, Any]] = []
    notes: dict[str, Any] = {}

    # --- RAGQuAS: una página web, un PDF.
    rag_cases, rag_texts = sample.ragquas_cases(base)
    pages: dict[str, list[str]] = {}
    for name, (link, text) in sorted(rag_texts.items()):
        path = dest / "ragquas" / f"{name}.pdf"
        sample.render_pdf(link, text, path)
        texts = sample.pdf_page_texts(path)
        if not any(page.strip() for page in texts):
            path.unlink()
            continue
        pages[name] = texts
        pdfs["ragquas"].append(f"ragquas/{name}.pdf")
    rag_rows, rag_stats = sample.locate_cases(rag_cases, pages, "ragquas")
    rows.extend(rag_rows)
    notes["ragquas"] = {**rag_stats, "pdfs": len(pdfs["ragquas"])}

    # --- BOE: PDF reales; documentos de oro más 81 de relleno al azar.
    boe_cases, _, doc_ids = sample.boe_cases(base)
    gold = {doc.name for case in boe_cases for doc in case.docs}
    pool = sorted(set(doc_ids) - gold)
    rng = random.Random(sample.BOE_SEED)
    chosen = sorted(gold) + sorted(rng.sample(pool, sample.BOE_DISTRACTORS))
    boe_pages: dict[str, list[str]] = {}
    failed: list[str] = []
    for doc_id in chosen:
        pdf = sample.boe_pdf(doc_id, CACHE)
        if pdf is None:
            failed.append(doc_id)
            continue
        target = dest / "boe" / f"{doc_id}.pdf"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(pdf.read_bytes())
        boe_pages[doc_id] = sample.pdf_page_texts(target)
        pdfs["boe"].append(f"boe/{doc_id}.pdf")
    boe_rows, boe_stats = sample.locate_cases(boe_cases, boe_pages, "boe")
    rows.extend(boe_rows)
    notes["boe"] = {**boe_stats, "pdfs": len(pdfs["boe"]), "descarga_fallida": failed}
    if not rows:
        raise ValueError("el examen S02 no tiene preguntas")
    payload = {
        "kind": "unidoc",
        "cases": rows,
        "pdfs": pdfs,
        "meta": {
            "dataset": "ragquas+boe-seed",
            "language": "es",
            "domains": ["boe", "ragquas"],
            "smoke": False,
            "seed": sample.BOE_SEED,
        },
    }
    prepared = datasets.PREPARED_DIR / PREPARED_NAME
    prepared.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(
        prepared.with_name(prepared.name + ".tmp"), mode="wt", encoding="utf-8"
    ) as stream:
        json.dump(payload, stream, ensure_ascii=False)
    prepared.with_name(prepared.name + ".tmp").replace(prepared)
    notes["n_cases"] = len(rows)
    notes["n_pdfs"] = sum(len(items) for items in pdfs.values())
    return notes


def run_remote(directory: Path) -> dict[str, Any]:
    """Ejecuta el cálculo en Skynet y devuelve el resumen del examen."""
    directory.mkdir(parents=True, exist_ok=True)
    log_path = directory / "search_es_pdf.log"

    def log(message: str) -> None:
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(message + "\n")

    with gzip.open(datasets.PREPARED_DIR / PREPARED_NAME, mode="rt", encoding="utf-8") as stream:
        prepared = json.load(stream)
    meta = {
        "cases": prepared["cases"],
        "domains": prepared["meta"]["domains"],
        "n_corpus": sum(len(items) for items in prepared["pdfs"].values()),
        "n_distractors": sum(len(items) for items in prepared["pdfs"].values())
        - len({doc for case in prepared["cases"] for doc in [case["doc_id"]]}),
        "n_marked": search_ext_data.N_MARKED_DECOYS,
        "smoke": False,
    }
    payload = search_unidoc.run_remote(
        "skynet-ts",
        directory.name,
        directory,
        log,
        log_path,
        time.time() + TIMEOUT,
        prepared_name=PREPARED_NAME,
        pdf_root=search_unidoc.sample_root(TAG),
    )
    state, reason, summary = search_unidoc.summarize(meta, payload)
    if state != "passed":
        raise skynet.SkynetError(f"{state}: {reason}")
    summary["corpus"]["dataset"] = prepared["meta"]["dataset"]
    summary["corpus"]["language"] = "es"
    return summary


def _fmt(cell: dict[str, Any], k: int) -> str:
    hit = cell["hits"][f"@{k}"]
    return f"{hit['rate']:.3f} [{hit['wilson_lo']:.3f}, {hit['wilson_hi']:.3f}]"


def render(summary: dict[str, Any], notes: dict[str, Any]) -> str:
    """Informe en español sencillo con hit@k por fuente y mitad."""
    lines = [
        f"# S02: búsqueda sobre PDF en español ({S02_DATE})",
        "",
        "Preguntas escritas por personas sobre PDF en español. La respuesta correcta sale del",
        "conjunto de datos (el pasaje se localiza en las páginas del PDF) y la nota la calcula",
        "un programa. Ningún LLM crea ni juzga nada. Las cifras van aparte de UniDoc (inglés).",
        "",
        "Fuentes:",
        "- `ragquas`: 201 preguntas humanas de RAGQuAS. Los PDF se generan desde el texto de las",
        "  páginas web citadas, así que no son PDF de la vida real: miden ingesta y búsqueda en",
        "  español, no maquetas difíciles. No consta cómo se eligieron los contextos de oro.",
        "- `boe`: las 20 preguntas de oro (hechas a mano) sobre PDF reales de boe.es, con 81",
        "  documentos de relleno al azar. La parte `generated` la hizo un LLM y no se usa.",
        "",
        f"Preparación: {json.dumps(notes, ensure_ascii=False)}",
        "",
        "`hit@k`: parte de preguntas con una página de evidencia entre los k primeros resultados.",
        "Entre corchetes, el intervalo de Wilson al 95 %.",
        "",
    ]
    for level, title in (("page", "Por página"), ("document", "Por documento")):
        lines += [
            f"## {title}",
            "",
            "| Fuente | Mitad | n | hit@1 | hit@5 | hit@10 | MRR@10 |",
            "|---|---|---|---|---|---|---|",
        ]
        for domain in ("overall", "ragquas", "boe"):
            block = summary["metrics"][level].get(domain)
            if not block:
                continue
            cell_all = block["all_types"]["rerank"]
            for half in ("all", "selection", "confirmation"):
                cell = cell_all[half]
                cells = [domain, half, str(cell["n"]), _fmt(cell, 1), _fmt(cell, 5), _fmt(cell, 10)]
                lines.append("| " + " | ".join([*cells, f"{cell['mrr10']:.3f}"]) + " |")
        lines.append("")
    verdicts: dict[str, int] = {}
    for row in summary["pdf_table"]:
        verdicts[str(row.get("verdict"))] = verdicts.get(str(row.get("verdict")), 0) + 1
    lines += [
        "## Ingesta de los PDF",
        "",
        f"Veredictos: {json.dumps(verdicts, ensure_ascii=False)}.",
        f"Aislamiento: {json.dumps(summary['iso'], ensure_ascii=False)[:300]}.",
        "",
        "Límite: el corpus es pequeño (233 PDF), así que el examen es más fácil que MIRACL o MLDR;",
        "`boe` tiene solo 20 preguntas y su intervalo es ancho. Sirve para detectar roturas, no para",  # noqa: E501
        "comparar con otros exámenes.",
        "",
        "Etapa medida: tras el reordenador (`rerank`), 30 candidatos. Hardware: RTX 5080 (Skynet).",
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    """Punto de entrada: `prepare` o `run`."""
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.search_es_pdf")
    parser.add_argument("action", choices=("prepare", "run", "render"))
    args = parser.parse_args()
    if args.action == "render":
        stored = json.loads(
            (RESULTS / f"search-es-pdf-{S02_DATE}.json").read_text(encoding="utf-8")
        )
        notes = json.loads(
            (datasets.PREPARED_DIR / "search_es_pdf.notes.json").read_text(encoding="utf-8")
        )
        (RESULTS / f"search-es-pdf-{S02_DATE}.md").write_text(
            render(stored["summary"], notes), encoding="utf-8"
        )
        return 0
    if args.action == "prepare":
        notes = prepare()
        (datasets.PREPARED_DIR / "search_es_pdf.notes.json").write_text(
            json.dumps(notes, ensure_ascii=False), encoding="utf-8"
        )
        sys.stdout.write(json.dumps(notes, ensure_ascii=False, indent=2) + "\n")
        return 0
    directory = REPO_ROOT / "eval" / "results" / "phase1" / "per_query" / f"s02-{int(time.time())}"
    summary = run_remote(directory)
    notes_path = datasets.PREPARED_DIR / "search_es_pdf.notes.json"
    notes = json.loads(notes_path.read_text(encoding="utf-8")) if notes_path.is_file() else {}
    RESULTS.mkdir(parents=True, exist_ok=True)
    write_json(RESULTS / f"search-es-pdf-{S02_DATE}.json", {"date": S02_DATE, "summary": summary})
    (RESULTS / f"search-es-pdf-{S02_DATE}.md").write_text(render(summary, notes), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
