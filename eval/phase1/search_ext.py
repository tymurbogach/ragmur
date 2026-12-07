"""Etapa search_miracl R03: examen de búsqueda sobre MIRACL-es `dev`.

El portátil prepara (cargadores cerrados, subcorpus fijo con semilla, preparado
comprimido que viaja) y el contenedor ``$P-api`` ingiere por el pipeline real
(troceador, bge-m3, BM25, Qdrant) y puntúa cada consulta con el código real de
búsqueda en cuatro etapas (densa, BM25, fusión RRF y reordenador). La salida
resume métricas por etapa y mitad, más latencia con su hardware.

El camino de ingesta es el mismo que validaron las etapas `search` y `pilot`:
`split_document` del servicio, incrustación con los modelos reales y
`store.upsert_points` en un Qdrant desechable. No se escriben filas de
documento en PostgreSQL porque la búsqueda solo lee Qdrant (la API real ya la
cubren las etapas `service`, `pdf_ingest` y `load`); cada pasaje es un
documento propio con UUID determinista (sale del docid).

Sin Skynet no hay GPU y la etapa queda como error de infraestructura. La
calidad se publica sin umbral: solo fallan el instrumento incompleto y las
fugas. R04 (MLDR-es) y R06 (UniDoc-Bench) reutilizarán este motor con otro
`prepare_*`: lo específico de MIRACL-es vive en `prepare_miracl`.
"""

from __future__ import annotations

import base64
import binascii
import gzip
import json
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Final

from eval.phase1 import datasets, search_ext_data, skynet
from eval.phase1.nli import deploy_snapshot, wait_for_gpu
from eval.phase1.runner import REPO_ROOT, code_tar_argv, read_commit, write_json
from eval.phase1.search_ext_data import (
    N_B_PROBES,
    SEARCH_EXT_SEED,
    SEARCH_MIRACL_DATE,
    ExtOptions,
    read_options,
)

API_IMAGE = "ragmur_deploy-api:latest"
MODEL_VOLUME = "ragmur_deploy_model_data"
VRAM_WAIT_SECONDS = 900.0
POLL_EVERY_SECONDS = 60.0
PREPARED_NAME = "search_miracl.json.gz"
COLLECTION = "p1searchext"
SEARCH_MIRACL_TIMEOUT = 14400.0
OWNER_B_PROBE = "o1"


def qrels_scores() -> dict[str, dict[str, int]]:
    """Lee las notas de relevancia de MIRACL-es `dev` por consulta.

    `loaders` solo expone el conjunto (nota > 0); para el nDCG graduado hacen
    falta las notas, así que se relee el mismo fichero del registro.
    """
    from eval.external import loaders
    from eval.external.registry import default_root

    path = default_root() / loaders._MIRACL_QRELS  # mismo fichero que el cargador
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
    """Todos los docids del corpus MIRACL-es (una pasada, solo ids)."""
    import gzip as _gzip
    import json as _json

    from eval.external import loaders
    from eval.external.registry import default_root

    base = default_root()
    found: set[str] = set()
    for index in range(loaders._MIRACL_CORPUS_FILES):
        path = base / loaders._MIRACL_CORPUS_DIR / f"docs-{index}.jsonl.gz"
        with _gzip.open(path, mode="rt", encoding="utf-8") as stream:
            for line in stream:
                if not line.strip():
                    continue
                found.add(str(_json.loads(line)["docid"]))
    return found


def prepare_miracl(options: ExtOptions) -> tuple[Path, dict[str, Any]]:
    """Prepara consultas, subcorpus y señuelos, y escribe el preparado `.gz`."""
    from eval.external import loaders
    from eval.external.registry import ensure

    notes_meta: dict[str, Any] = {}
    sealed = datasets.sealed_precheck()
    if sealed:
        raise datasets.SealedError("; ".join(sealed))
    ensure()
    grades = qrels_scores()
    exam_cases: list[search_ext_data.ExamCase] = []
    for case in loaders.iter_miracl_cases():
        topic = case.case_id.split(":")[-1]
        case_grades = grades.get(topic, {})
        if set(case.relevant_ids) != set(case_grades):
            raise ValueError(f"qrels y cargador difieren en {case.case_id}")
        if not case_grades:
            raise ValueError(f"la consulta {case.case_id} no tiene relevantes")
        exam_cases.append(search_ext_data.make_case(case.case_id, case.query, case_grades))
    all_ids = corpus_ids()
    subset = search_ext_data.build_subset(
        exam_cases, all_ids, options.n_distractors, SEARCH_EXT_SEED, options.max_queries
    )
    wanted = set(subset.corpus_ids) | set(subset.noise_ids)
    texts: dict[str, dict[str, str]] = {}
    from eval.external.registry import default_root

    base = default_root()
    import gzip as _gzip
    import json as _json

    from eval.external import loaders as _loaders

    for index in range(_loaders._MIRACL_CORPUS_FILES):
        if len(texts) >= len(wanted):
            break
        path = base / _loaders._MIRACL_CORPUS_DIR / f"docs-{index}.jsonl.gz"
        with _gzip.open(path, mode="rt", encoding="utf-8") as stream:
            for line in stream:
                if not line.strip():
                    continue
                row = _json.loads(line)
                doc_id = str(row["docid"])
                if doc_id in wanted and doc_id not in texts:
                    texts[doc_id] = {"title": str(row.get("title", "")), "text": str(row["text"])}
                    if len(texts) >= len(wanted):
                        break
    missing = wanted - set(texts)
    if missing:
        raise ValueError(f"{len(missing)} pasajes del subcorpus sin texto")
    payload = {
        "kind": "miracl",
        "cases": [
            {
                "id": case.case_id,
                "query": case.query,
                "relevant_ids": list(case.relevant),
                "grades": dict(zip(case.relevant, case.grades, strict=True)),
                "half": case.half,
            }
            for case in subset.cases
        ],
        "passages": [
            {"doc_id": doc_id, "title": texts[doc_id]["title"], "text": texts[doc_id]["text"]}
            for doc_id in subset.corpus_ids
        ],
        "marked": list(subset.marked_ids),
        "noise": list(subset.noise_ids),
        "meta": {
            "dataset": "miracl-es",
            "split": "dev",
            "language": "es",
            "n_distractors": options.n_distractors,
            "seed": SEARCH_EXT_SEED,
            "smoke": search_ext_data.is_smoke(options),
        },
    }
    prepared = datasets.PREPARED_DIR / PREPARED_NAME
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


def start_api(host: str, run_id: str, network: str, qdrant: str) -> str:
    """Levanta el contenedor de cálculo con GPU y modelos de solo lectura."""
    name = f"{skynet.prefix(run_id)}-api"
    skynet.remote(
        host,
        "docker",
        "run",
        "--rm",
        "-d",
        "--init",
        "--name",
        name,
        "--network",
        network,
        "--label",
        skynet.label(run_id),
        "--memory",
        "10g",
        "--tmpfs",
        "/app/storage:mode=1777",
        "--gpus",
        "all",
        "-v",
        f"{MODEL_VOLUME}:/app/models:ro",
        "-w",
        "/tmp",
        "-e",
        "HF_HUB_OFFLINE=1",
        "-e",
        "MODEL_CACHE_DIR=/app/models/huggingface",
        "-e",
        "STORAGE_DIR=/app/storage",
        "-e",
        "EMBEDDING_DEVICE=cuda",
        "-e",
        "DATABASE_URL=postgresql+asyncpg://ragmur:x@127.0.0.1:5432/x",
        "-e",
        "API_KEY_HMAC_SECRET=test-only-hmac-secret",
        "-e",
        f"QDRANT_URL=http://{qdrant}:6333",
        "-e",
        "PYTHONPATH=/tmp/code/src:/tmp/code",
        API_IMAGE,
        "sleep",
        "14400",
        timeout=180.0,
    )
    return name


def copy_code(host: str, api: str, log_path: Path) -> None:
    """Copia el código y los preparados al contenedor (tubería local, sin shell remota)."""
    skynet.remote(host, "docker", "exec", api, "mkdir", "-p", "/tmp/code")
    with log_path.open("ab") as handle:
        tar_proc = subprocess.Popen(
            code_tar_argv(
                [
                    "src",
                    "alembic.ini",
                    "eval/__init__.py",
                    "eval/phase1",
                    "eval/.datasets/phase1/prepared",
                ]
            ),
            cwd=REPO_ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        try:
            ssh_proc = subprocess.Popen(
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
                stderr=subprocess.STDOUT,
            )
            if tar_proc.stdout is not None:
                tar_proc.stdout.close()
            ssh_code = ssh_proc.wait(timeout=900.0)
            tar_code = tar_proc.wait(timeout=60.0)
        finally:
            for proc in (tar_proc, ssh_proc):
                if proc.poll() is None:
                    proc.kill()
        if tar_code != 0 or ssh_code != 0:
            raise skynet.SkynetError(f"copia de código fallida: tar={tar_code} ssh={ssh_code}")


def send_resume(host: str, api: str, snapshot: dict[str, Any]) -> None:
    """Envía filas, aislamiento e ingeridos ya conseguidos al contenedor."""
    payload = json.dumps(snapshot, ensure_ascii=False).encode("utf-8")
    try:
        completed = subprocess.run(
            [
                "ssh",
                *skynet.SSH_OPTIONS,
                host,
                "docker",
                "exec",
                "-i",
                api,
                "tee",
                "/tmp/search-ext-resume.json",
            ],
            input=payload,
            capture_output=True,
            timeout=600.0,
        )
    except OSError as exc:
        raise skynet.SkynetError(f"no se pudo enviar la reanudación: {exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise skynet.SkynetError("envío de la reanudación agotado") from exc
    if completed.returncode != 0:
        raise skynet.SkynetError("el contenedor no aceptó la reanudación")


def collect_text(host: str, api: str, path: str) -> str:
    """Recoge un fichero del contenedor en base64 (una sola llamada)."""
    out = skynet.remote(host, "docker", "exec", api, "base64", "-w0", path, timeout=300.0)
    try:
        return base64.b64decode(out).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError) as exc:
        raise skynet.SkynetError(f"no se pudo decodificar {path}: {exc}") from exc


def compute_done(host: str, api: str) -> bool:
    """Comprueba el marcador que el cálculo escribe al terminar."""
    try:
        skynet.remote(host, "docker", "exec", api, "test", "-f", "/tmp/search-ext-done")
    except skynet.SkynetError:
        return False
    return True


def compute_error(host: str, api: str) -> str | None:
    """Lee el marcador de error del cálculo, si existe."""
    try:
        return collect_text(host, api, "/tmp/search-ext-error")
    except skynet.SkynetError:
        return None


def container_alive(host: str, api: str) -> bool:
    """Comprueba que el contenedor de cálculo siga en marcha."""
    out = skynet.remote(host, "docker", "ps", "-q", "--filter", f"name={api}")
    return bool(out.strip())


PARTIAL_NAME: Final[str] = "search-ext-partial.json"


def read_progress(host: str, api: str) -> int:
    """Lee cuántas preguntas lleva puntuadas el contenedor, 0 si aún no informa."""
    try:
        out = skynet.remote(host, "docker", "exec", api, "cat", "/tmp/search-ext-run.log")
    except skynet.SkynetError:
        return 0
    done = 0
    for line in out.splitlines():
        match = re.search(r"puntuadas (\d+)", line)
        if match:
            done = max(done, int(match.group(1)))
    return done


def wait_compute(host: str, api: str, directory: Path, deadline: float, log: Any) -> dict[str, Any]:
    """Espera el marcador y guarda avances con filas e ingeridos.

    El parcial vive en el portátil: si la ejecución muere, la reanudación con
    el mismo ``run_id`` lo envía al contenedor nuevo y conserva puntuadas.
    Ningún fallo espera al plazo: el marcador de error y el proceso muerto
    salen antes, como en la etapa `pilot`.
    """
    fetched = 0
    partial_path = directory / PARTIAL_NAME
    while time.time() < deadline:
        if compute_done(host, api):
            payload: dict[str, Any] = json.loads(
                collect_text(host, api, "/tmp/search-ext-out.json")
            )
            return payload
        error = compute_error(host, api)
        if error is not None:
            raise skynet.SkynetError(f"el cálculo search_miracl falló: {error[:500]}")
        if not container_alive(host, api):
            raise skynet.SkynetError("el contenedor de cálculo murió antes de terminar")
        done = read_progress(host, api)
        if done - fetched >= search_ext_data.PROGRESS_EVERY:
            try:
                partial = json.loads(collect_text(host, api, "/tmp/search-ext-out.json"))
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
        time.sleep(POLL_EVERY_SECONDS)
    raise skynet.SkynetError("plazo del cálculo agotado")


def sweep_env_args() -> list[str]:
    """Pasa `RAGMUR_SEARCH_SWEEP` (candidatos extra de C01) al cálculo, si está puesta."""
    value = os.environ.get("RAGMUR_SEARCH_SWEEP", "").strip()
    return ["-e", f"RAGMUR_SEARCH_SWEEP={value}"] if value else []


def run_remote(
    host: str,
    run_id: str,
    directory: Path,
    log: Any,
    log_path: Path,
    deadline: float,
    prepared_name: str = PREPARED_NAME,
) -> dict[str, Any]:
    """Levanta Qdrant y el contenedor GPU, calcula, recoge y limpia siempre."""
    from eval.phase1.pilot import du_qdrant

    before = deploy_snapshot(host)
    network = skynet.create_network(host, run_id)
    qdrant = ""
    api = ""
    try:
        wait_for_gpu(host, min(deadline, time.time() + VRAM_WAIT_SECONDS), log)
        qdrant = skynet.run_qdrant(host, run_id, network)
        qdrant_empty = du_qdrant(host, qdrant)
        api = start_api(host, run_id, network, qdrant)
        copy_code(host, api, log_path)
        partial_path = directory / PARTIAL_NAME
        resume_args: list[str] = []
        if partial_path.is_file():
            snapshot = json.loads(partial_path.read_text(encoding="utf-8"))
            send_resume(host, api, snapshot)
            resume_args = ["--resume", "/tmp/search-ext-resume.json"]
            log(f"reanudación: {len(snapshot.get('rows', []))} preguntas ya puntuadas")
        skynet.remote(
            host,
            "docker",
            "exec",
            "-d",
            *sweep_env_args(),
            api,
            "/app/.venv/bin/python",
            "-m",
            "eval.phase1.search_ext_compute",
            "--prepared",
            f"/tmp/code/eval/.datasets/phase1/prepared/{prepared_name}",
            "--out",
            "/tmp/search-ext-out.json",
            "--log",
            "/tmp/search-ext-run.log",
            *resume_args,
        )
        payload = wait_compute(host, api, directory, deadline, log)
        # El parcial es de esta etapa: si queda, la etapa siguiente de la misma
        # ejecución lo reanudaría con filas ajenas.
        (directory / PARTIAL_NAME).unlink(missing_ok=True)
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
        if after != before:
            raise skynet.SkynetError(
                f"el despliegue cambió: antes {sorted(before)} ahora {sorted(after)}"
            )


def summarize(
    prepared_meta: dict[str, Any], payload: dict[str, Any]
) -> tuple[str, str, dict[str, Any]]:
    """Valida el cálculo, comprueba el aislamiento y calcula las métricas.

    Duro (salida 1): cálculo incompleto, cifras que no cubren el preparado,
    detector ciego o fuga real. La calidad se publica tal cual, sin umbral.
    """
    cases = prepared_meta.get("cases", [])
    case_ids = [str(case["id"]) for case in cases]
    grades_by_case = {str(case["id"]): dict(case["grades"]) for case in cases}
    halves_by_case = {str(case["id"]): str(case["half"]) for case in cases}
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
    metrics = search_ext_data.summarize_rows(rows, grades_by_case, halves_by_case)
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
            "dataset": "miracl-es",
            "split": "dev",
            "language": "es",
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
        "metrics": metrics,
    }
    rerank_all = metrics["stages"]["rerank"]["all"]
    reason = (
        f"{len(case_ids)} consultas, rerank recall@5 {rerank_all['recall']['@5']['rate']:.1%}, "
        f"0 fugas"
    )
    return "passed", reason, summary


def result_paths(smoke: bool) -> tuple[Path, Path]:
    """Rutas versionables del informe (el humo lleva `smoke` e ignorado)."""
    results = REPO_ROOT / "eval" / "results"
    tag = f"smoke-{SEARCH_MIRACL_DATE}" if smoke else SEARCH_MIRACL_DATE
    return results / f"search-miracl-{tag}.md", results / f"search-miracl-{tag}.json"


def write_results(summary: dict[str, Any]) -> tuple[Path, Path]:
    """Escribe `eval/results/search-miracl-<fecha>.md` y `.json` (versionables)."""
    smoke = bool(summary["corpus"]["smoke"])
    md_path, json_path = result_paths(smoke)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps({"date": SEARCH_MIRACL_DATE, "summary": summary}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    md_path.write_text(render_report(summary), encoding="utf-8")
    return md_path, json_path


def render_report(summary: dict[str, Any]) -> str:
    """Informe en español sencillo sobre el examen MIRACL-es."""
    corpus = summary["corpus"]
    metrics = summary["metrics"]
    iso = summary["iso"]
    smoke_note = (
        "HUMO (smoke): subconjunto recortado para probar el instrumento, no es el "
        "resultado final. El examen completo mide las 648 consultas sobre 333.333 pasajes."
        if corpus["smoke"]
        else "Examen completo: las 648 consultas de `dev` sobre 333.333 pasajes."
    )

    def stage_row(stage: str, half: str) -> str:
        entry = metrics["stages"][stage][half]

        def cell(k: int) -> str:
            block = entry["recall"][f"@{k}"]
            return f"@{k} {block['rate']:.4f} [{block['wilson_lo']:.4f}, {block['wilson_hi']:.4f}]"

        recalls = " ".join(cell(k) for k in (5, 10, 30))
        return (
            f"| {stage} | {half} | n={entry['n']} | {recalls} | "
            f"{entry['mrr10']:.4f} | {entry['ndcg10']:.4f} |"
        )

    lines = [
        f"# Examen de búsqueda MIRACL-es ({SEARCH_MIRACL_DATE})",
        "",
        smoke_note,
        "",
        "El examen pregunta al buscador con preguntas reales en español y comprueba",
        "si el pasaje que las responde (juzgado por personas) sale entre los primeros",
        "resultados. Ningún LLM crea etiquetas ni decide nada: la respuesta correcta",
        "sale de los juicios del conjunto y la nota la calcula un programa.",
        "",
        "Términos: `recall@k` es la parte de preguntas con algún relevante entre los",
        "k primeros; `MRR@10` premia que el primer acierto salga arriba (media de",
        "1/posición hasta el puesto 10); `nDCG@10` pesa además la nota de relevancia",
        "y la posición (1 es perfecto). El intervalo de Wilson (95 %) dice entre qué",
        "valores puede estar el recall real con las preguntas medidas. Cada consulta",
        "cae en selección o en confirmación por el hash de su id.",
        "",
        "## Alcance",
        "",
        "Conjunto: MIRACL-es `dev` (solo `dev`: el `train` lo vio bge-m3 al entrenarse).",
        "Idioma: español (las cifras van con las de español).",
        f"Consultas: {corpus['n_cases']}; corpus: {corpus['n_corpus']} pasajes "
        f"({corpus['n_distractors']} distractores con semilla {SEARCH_EXT_SEED}).",
        f"Señuelos: {corpus['n_marked_decoys']} copias marcadas en otro tenant y otro dueño.",
        f"Dispositivo: {summary['device']} ({summary['gpu']}); commit {summary['commit']}.",
        f"Modelos: {summary['models']}.",
        "",
        "## Métricas por etapa y mitad",
        "",
        "| etapa | mitad | n | recall@5 [Wilson] @10 [Wilson] @30 [Wilson] | MRR@10 | nDCG@10 |",
        "|---|---|---|---|---|---|",
    ]
    for stage in ("dense", "bm25", "fusion", "rerank"):
        for half in ("all", "selection", "confirmation"):
            lines.append(stage_row(stage, half))
    lines += [
        "",
        "Etapas: `dense` es solo vectores (bge-m3); `bm25` solo palabras (BM25);",
        "`fusion` mezcla ambas con RRF; `rerank` reordena las 30 de la fusión con",
        "el reordenador y se queda con 10.",
        "",
        "## Comparación con XQuAD y SQAC",
        "",
        "La fase 1 medía 91,0 % de acierto (documento entre los 5 primeros tras el",
        "reordenador) sobre 15.944 preguntas y 5.226 documentos, con latencia p50 de",
        "232 ms en la misma tarjeta (RTX 5080). Tres diferencias explican por qué",
        "esta cifra no se puede comparar uno a uno con aquel 91,0 %:",
        "",
        "1. Etiquetas humanas: MIRACL-es trae juicios de relevancia hechos por",
        "   personas sobre pasajes de Wikipedia; XQuAD y SQAC derivan la respuesta",
        "   del propio texto de noticias (pregunta generada del pasaje).",
        "2. Muchos más distractores: 333.333 pasajes frente a 5.226 documentos.",
        "3. Otro dominio: Wikipedia frente a noticias.",
        "",
        "## Aislamiento",
        "",
        "El examen vive en el tenant A con el dueño o1; 200 copias marcadas más",
        "ruido viven en el tenant B y en el tenant A con el dueño o2. Todas las",
        "consultas corren como A/o1 y ningún resultado puede traer puntos ajenos",
        "(0 fugas, comprobado por tenant, dueño y marcador). Además se repiten "
        f"{iso.get('b_queries')} consultas como B: B ve {iso.get('b_results')} "
        f"señuelos y 0 pasajes de A (fugas de B: {iso.get('b_leaks')}).",
        "",
        "## Contaminación",
        "",
        "Aviso: bge-m3 vio el `train` de MIRACL al entrenarse (está en sus datos de",
        "ajuste) y del reordenador se asume lo mismo (parte de bge-m3 sin mezcla",
        "publicada). Por eso el examen usa solo `dev`, nunca `train`; `test-b` no",
        "trae etiquetas públicas. Aun así la cifra puede estar hinchada por memoria",
        "del modelo, no solo por búsqueda.",
        "",
        "## Coste",
        "",
        f"Ingesta: {corpus['index_s']} s; búsqueda: {corpus['search_s']} s; "
        f"latencia por consulta p50 {metrics['latency_ms']['p50']} ms y p95 "
        f"{metrics['latency_ms']['p95']} ms sobre este tamaño de índice; índice en "
        f"disco: {corpus['qdrant_bytes']} bytes (Qdrant desechable, borrado al terminar).",
        "",
    ]
    return "\n".join(lines)


def run(
    directory: Path,
    ssh_host: str | None,
    timeout: float = SEARCH_MIRACL_TIMEOUT,
) -> dict[str, Any]:
    """Ejecuta la etapa search_miracl y escribe su log, su JSON y los resultados."""
    log_path = directory / "search_miracl.log"
    json_path = directory / "search_miracl.json"
    notes: list[str] = []

    def log(message: str) -> None:
        notes.append(message)
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(message + "\n")

    started = time.time()
    result: dict[str, Any] = {"state": "infra_error", "reason": "sin empezar"}
    try:
        if ssh_host is None:
            raise skynet.SkynetError("sin Skynet no hay GPU para la etapa search_miracl")
        options = read_options()
        queries_note = options.max_queries if options.max_queries else "todas"
        log(f"opciones: distractores={options.n_distractors} consultas={queries_note}")
        _, meta = prepare_miracl(options)
        for key, value in meta.items():
            log(f"preparado: {key}={value}")
        with gzip.open(
            datasets.PREPARED_DIR / PREPARED_NAME, mode="rt", encoding="utf-8"
        ) as stream:
            prepared_payload = json.load(stream)
        prepared_meta = {
            "cases": prepared_payload["cases"],
            "n_corpus": len(prepared_payload["passages"]),
            "n_distractors": prepared_payload["meta"]["n_distractors"],
            "n_marked": len(prepared_payload["marked"]),
            "smoke": prepared_payload["meta"]["smoke"],
        }
        payload = run_remote(
            ssh_host, directory.name, directory, log, log_path, time.time() + timeout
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
    "API_IMAGE",
    "COLLECTION",
    "MODEL_VOLUME",
    "OWNER_B_PROBE",
    "POLL_EVERY_SECONDS",
    "PREPARED_NAME",
    "SEARCH_MIRACL_TIMEOUT",
    "VRAM_WAIT_SECONDS",
    "collect_text",
    "compute_done",
    "compute_error",
    "container_alive",
    "copy_code",
    "corpus_ids",
    "prepare_miracl",
    "qrels_scores",
    "read_options",
    "read_progress",
    "render_report",
    "result_paths",
    "run",
    "run_remote",
    "send_resume",
    "start_api",
    "summarize",
    "wait_compute",
    "write_results",
]
