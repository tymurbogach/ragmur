"""Etapa pilot R00c: mide el coste de cada examen largo antes de lanzarlo.

El portátil prepara ficheros pequeños (pasajes y consultas MIRACL-es,
documentos MLDR-es y 50 PDF reales de UniDoc-Bench) y el contenedor
``$P-api`` en Skynet hace el trabajo con los modelos reales (bge-m3,
BM25, reordenador y NLI): el resultado vuelve como JSON. Sigue el patrón
de la etapa `search`: mismo contenedor desechable, misma limpieza siempre.

Limpieza: los contenedores y la red llevan la etiqueta de la ejecución y
se retiran en `finally` (éxito, fallo o plazo agotado); `cancel` usa la
misma etiqueta. `ragmur_deploy*` nunca se toca (se comprueba antes y
después, como en `search`).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from itertools import islice
from pathlib import Path
from typing import Any

from eval.phase1 import datasets, skynet
from eval.phase1.runner import REPO_ROOT, write_json

API_IMAGE = "ragmur_deploy-api:latest"
MODEL_VOLUME = "ragmur_deploy_model_data"
VRAM_WAIT_SECONDS = 900.0
POLL_EVERY_SECONDS = 30.0
PREPARED_NAME = "pilot.json"
COLLECTION = "p1pilot"

N_MIRACL_PREPARED = 20020
N_MIRACL_TIMED = 5000
N_MLDR_DOCS = 300
N_PDFS = 50
PDF_DOMAIN = "finance"
N_QUERIES = 100
PILOT_SEED = 20261204
PILOT_DATE = "2026-12-04"


def select_pdfs(domain: str, n: int, pdf_dir: Path) -> tuple[list[str], dict[str, Any]]:
    """Elige `n` PDF del dominio y extrae solo esos del tar.gz.

    Primero los PDF que piden las preguntas del dominio (en orden del
    parquet, determinista); si no llegan a `n`, rellena con el resto del
    tar en orden alfabético salvo los ya elegidos, con la semilla fija del
    piloto. Los `.tar.gz` son datos no confiables: se listan y se extrae,
    nunca se ejecuta nada de dentro. Los ficheros `._` de AppleDouble se
    ignoran.
    """
    from eval.external import loaders
    from eval.external.subsets import sample_distractors

    cases = [case for case in loaders.iter_unidoc_cases() if case.domain == domain]
    wanted: list[str] = []
    for case in cases:
        for pdf in loaders.unidoc_required_pdfs(case):
            if pdf not in wanted:
                wanted.append(pdf)
    root = loaders._resolve(None)
    tar = root / "unidoc_bench" / f"{domain}_pdfs.tar.gz"
    listed = subprocess.run(
        ["tar", "-tzf", str(tar)],
        check=True,
        capture_output=True,
        text=True,
        timeout=300.0,
    ).stdout.splitlines()
    members = sorted(
        line
        for line in listed
        if line.startswith(f"{domain}/") and line.endswith(".pdf") and "/._" not in line
    )
    missing = [pdf for pdf in wanted if pdf not in members]
    wanted = [pdf for pdf in wanted if pdf in members]
    chosen = list(wanted[:n])
    filler: list[str] = []
    if len(chosen) < n:
        filler = sample_distractors(members, chosen, n - len(chosen), PILOT_SEED)
        chosen.extend(filler)
    pdf_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["tar", "-xzf", str(tar), "-C", str(pdf_dir), *chosen],
        check=True,
        timeout=1200.0,
    )
    meta = {
        "domain": domain,
        "n_questions": len(cases),
        "n_referenced": len(wanted),
        "n_filler": len(filler),
        "n_missing_in_tar": len(missing),
    }
    return chosen, meta


def prepare() -> tuple[Path, Path, dict[str, Any], list[str]]:
    """Prepara pasajes, consultas, documentos y PDF, y escribe el preparado."""
    from eval.external import loaders

    notes: list[str] = []
    sealed = datasets.sealed_precheck()
    if sealed:
        raise datasets.SealedError("; ".join(sealed))
    passages = [
        {"doc_id": entry.doc_id, "title": entry.title, "text": entry.text}
        for entry in islice(loaders.iter_miracl_corpus(), N_MIRACL_PREPARED)
    ]
    notes.append(f"pasajes MIRACL-es: {len(passages)}")
    if len(passages) < N_MIRACL_PREPARED:
        raise ValueError(f"solo {len(passages)} pasajes, se piden {N_MIRACL_PREPARED}")
    queries = [
        {"id": case.case_id, "query": case.query}
        for case in islice(loaders.iter_miracl_cases(), N_QUERIES)
    ]
    if len(queries) < N_QUERIES:
        raise ValueError(f"solo {len(queries)} consultas, se piden {N_QUERIES}")
    mldr_docs = [
        {"doc_id": entry.doc_id, "text": entry.text}
        for entry in islice(loaders.iter_mldr_corpus(), N_MLDR_DOCS)
    ]
    if len(mldr_docs) < N_MLDR_DOCS:
        raise ValueError(f"solo {len(mldr_docs)} docs MLDR-es, se piden {N_MLDR_DOCS}")
    relevant_ids: set[str] = set()
    n_dev_queries = 0
    for case in loaders.iter_miracl_cases():
        n_dev_queries += 1
        relevant_ids.update(case.relevant_ids)
    pdf_dir = datasets.DATASETS_DIR / "external" / "pilot_pdfs"
    pdf_names, pdf_meta = select_pdfs(PDF_DOMAIN, N_PDFS, pdf_dir)
    notes.append(f"PDF {PDF_DOMAIN}: {len(pdf_names)}")
    prepared = datasets.PREPARED_DIR / PREPARED_NAME
    prepared.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "miracl_passages": passages,
        "miracl_queries": queries,
        "mldr_docs": mldr_docs,
        "pdfs": pdf_names,
        "meta": {
            "n_miracl_dev_queries": n_dev_queries,
            "n_miracl_relevant": len(relevant_ids),
            "pdf": pdf_meta,
            "seed": PILOT_SEED,
        },
    }
    tmp_path = prepared.with_name(prepared.name + ".tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp_path.replace(prepared)
    meta = dict(payload["meta"])
    return prepared, pdf_dir, meta, notes


def send_pdfs(host: str, api: str, pdf_dir: Path, log_path: Path) -> None:
    """Envía los 50 PDF al contenedor por tubería (como `copy_code`)."""
    skynet.remote(host, "docker", "exec", api, "mkdir", "-p", "/tmp/pilot-pdfs")
    with log_path.open("ab") as handle:
        tar_proc = subprocess.Popen(
            ["tar", "-czf", "-", "."],
            cwd=pdf_dir,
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
                    "/tmp/pilot-pdfs",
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
            raise skynet.SkynetError(f"envío de PDF fallido: tar={tar_code} ssh={ssh_code}")


def vram_used_mib(host: str) -> int | None:
    """VRAM usada en MiB según `nvidia-smi`; None si no se puede leer."""
    try:
        out = skynet.remote(
            host, "nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"
        )
    except skynet.SkynetError:
        return None
    values = [int(line.strip()) for line in out.splitlines() if line.strip().isdigit()]
    return max(values) if values else None


def disk_skynet_gb(host: str) -> tuple[float | None, str]:
    """GB libres en Skynet (solo lectura); devuelve (GB, método usado)."""
    try:
        out = skynet.remote(host, "df", "-B1", "/")
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 4 and parts[0].startswith("/"):
                return round(int(parts[3]) / 1_000_000_000, 1), "df"
    except (skynet.SkynetError, ValueError, IndexError):
        pass
    try:
        out = skynet.remote(host, "powershell", "-NoProfile", "-Command", "(Get-PSDrive C).Free")
        return round(int(out.strip().splitlines()[-1]) / 1_000_000_000, 1), "Get-PSDrive"
    except (skynet.SkynetError, ValueError, IndexError):
        return None, "no disponible"


def du_qdrant(host: str, qdrant: str) -> int | None:
    """Bytes del volumen de Qdrant (solo lectura con `du`)."""
    for path in ("/qdrant/storage", "/qdrant"):
        try:
            out = skynet.remote(host, "docker", "exec", qdrant, "du", "-sb", path)
            return int(out.split()[0])
        except (skynet.SkynetError, ValueError, IndexError):
            continue
    return None


def compute_done(host: str, api: str) -> bool:
    """Comprueba el marcador que el cálculo escribe al terminar."""
    try:
        skynet.remote(host, "docker", "exec", api, "test", "-f", "/tmp/pilot-done")
    except skynet.SkynetError:
        return False
    return True


def compute_error(host: str, api: str) -> str | None:
    """Lee el marcador de error del cálculo, si existe."""
    from eval.phase1 import search as search_stage

    try:
        return search_stage.collect_text(host, api, "/tmp/pilot-error")
    except skynet.SkynetError:
        return None


def compute_pid(host: str, api: str) -> int | None:
    """Lee el PID que el cálculo escribe al arrancar, si ya existe."""
    from eval.phase1 import search as search_stage

    try:
        raw = search_stage.collect_text(host, api, "/tmp/pilot-pid")
    except skynet.SkynetError:
        return None
    try:
        return int(raw.strip())
    except ValueError:
        return None


def compute_process_dead(host: str, api: str, pid: int) -> bool:
    """Dice si el proceso del cálculo ya no vive (por `/proc`, sin shell)."""
    try:
        skynet.remote(host, "docker", "exec", api, "test", "-d", f"/proc/{pid}")
    except skynet.SkynetError:
        return True
    return False


def compute_output_present(host: str, api: str) -> bool:
    """Dice si el cálculo dejó salida, aunque aún no marcase el final."""
    try:
        skynet.remote(host, "docker", "exec", api, "test", "-f", "/tmp/pilot-out.json")
    except skynet.SkynetError:
        return False
    return True


def wait_compute(
    host: str, api: str, directory: Path, deadline: float, log: Any
) -> tuple[dict[str, Any], int | None]:
    """Espera el marcador del cálculo y registra el pico de VRAM del host.

    Ningún fallo espera al plazo: sale con error si el cálculo deja su
    marcador de error, si su proceso ya no vive sin dejar salida, o si el
    contenedor muere antes de terminar (patrón de la etapa `nli`).
    """
    from eval.phase1 import search as search_stage

    peak: int | None = vram_used_mib(host)
    pid: int | None = None
    while time.time() < deadline:
        if compute_done(host, api):
            payload: dict[str, Any] = json.loads(
                search_stage.collect_text(host, api, "/tmp/pilot-out.json")
            )
            return payload, peak
        error = compute_error(host, api)
        if error is not None:
            raise skynet.SkynetError(f"el cálculo pilot falló: {error[:500]}")
        if pid is None:
            pid = compute_pid(host, api)
        if (
            pid is not None
            and compute_process_dead(host, api, pid)
            and not compute_output_present(host, api)
        ):
            raise skynet.SkynetError("el cálculo pilot murió sin dejar salida")
        if not search_stage.container_alive(host, api):
            raise skynet.SkynetError("el contenedor de cálculo murió antes de terminar")
        used = vram_used_mib(host)
        if used is not None and (peak is None or used > peak):
            peak = used
        log(f"cálculo en curso... VRAM usada: {used} MiB (pico {peak})")
        time.sleep(POLL_EVERY_SECONDS)
    raise skynet.SkynetError("plazo del cálculo agotado")


def run_remote(
    host: str,
    run_id: str,
    directory: Path,
    pdf_dir: Path,
    log: Any,
    log_path: Path,
    deadline: float,
) -> dict[str, Any]:
    """Levanta Qdrant y el contenedor GPU, calcula, recoge y limpia siempre."""
    from eval.phase1 import search as search_stage
    from eval.phase1.nli import deploy_snapshot, wait_for_gpu

    before = deploy_snapshot(host)
    wait_for_gpu(host, min(deadline, time.time() + VRAM_WAIT_SECONDS), log)
    vram_before = vram_used_mib(host)
    disk_laptop_gb = round(shutil.disk_usage(REPO_ROOT).free / 1_000_000_000, 1)
    disk_remote_gb, disk_method = disk_skynet_gb(host)
    network = skynet.create_network(host, run_id)
    qdrant = ""
    api = ""
    try:
        qdrant = skynet.run_qdrant(host, run_id, network)
        qdrant_empty = du_qdrant(host, qdrant)
        api = search_stage.start_api(host, run_id, network, qdrant)
        search_stage.copy_code(host, api, log_path)
        send_pdfs(host, api, pdf_dir, log_path)
        log("PDF enviados al contenedor")
        skynet.remote(
            host,
            "docker",
            "exec",
            "-d",
            api,
            "/app/.venv/bin/python",
            "-m",
            "eval.phase1.pilot_compute",
            "--prepared",
            "/tmp/code/eval/.datasets/phase1/prepared/pilot.json",
            "--pdf-dir",
            "/tmp/pilot-pdfs",
            "--out",
            "/tmp/pilot-out.json",
            "--log",
            "/tmp/pilot-run.log",
            "--collection",
            COLLECTION,
        )
        payload, vram_peak = wait_compute(host, api, directory, deadline, log)
        try:
            container_log = skynet.remote(host, "docker", "exec", api, "cat", "/tmp/pilot-run.log")
            log(f"contenedor: {container_log.strip()[-2000:]}")
        except skynet.SkynetError:
            log("contenedor: sin log interno")
        if not isinstance(payload, dict):
            raise skynet.SkynetError("salida del cálculo ilegible")
        payload["host"] = {
            "vram_before_mib": vram_before,
            "vram_peak_mib": vram_peak,
            "disk_laptop_gb": disk_laptop_gb,
            "disk_skynet_gb": disk_remote_gb,
            "disk_skynet_method": disk_method,
        }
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


def percentile(values: list[float], pct: float) -> float:
    """Percentil lineal sobre una lista no vacía."""
    ordered = sorted(values)
    if not ordered:
        raise ValueError("sin valores para el percentil")
    rank = (len(ordered) - 1) * pct / 100.0
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)


def summarize(meta: dict[str, Any], payload: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    """Valida que la medida esté completa y deriva ritmos y extrapolaciones.

    La calidad se publica sin umbral (como en `search`): solo fallan el
    instrumento incompleto y las fugas de aislamiento.
    """
    try:
        phase_a = payload["phase_a"]
        phase_b = payload["phase_b"]
        phase_c = payload["phase_c"]
        phase_d = payload["phase_d"]
        iso = payload["iso"]
        ms = list(phase_d["ms_per_query"])
    except (KeyError, TypeError) as exc:
        return "hard_failed", f"cálculo incompleto: {exc}", {}
    problems: list[str] = []
    if phase_a.get("n_passages") != N_MIRACL_TIMED:
        problems.append(f"fase A: {phase_a.get('n_passages')} pasajes")
    if phase_b.get("n_docs") != N_MLDR_DOCS:
        problems.append(f"fase B: {phase_b.get('n_docs')} documentos")
    if phase_c.get("n_pdfs") != N_PDFS:
        problems.append(f"fase C: {phase_c.get('n_pdfs')} PDF")
    if phase_d.get("n_queries") != N_QUERIES or len(ms) != N_QUERIES:
        problems.append("fase D: latencia incompleta")
    if phase_d.get("n_nli_pairs") != 100:
        problems.append("fase D: pares NLI incompletos")
    if problems:
        return "hard_failed", "; ".join(problems), {}
    leaks = [key for key in iso if key.endswith("_leaks") and int(iso[key]) != 0]
    if leaks or int(iso.get("control_read", 0)) < 1:
        return "hard_failed", f"aislamiento roto: {leaks or 'control ciego'}", {}

    rate_a = N_MIRACL_TIMED / float(phase_a["seconds"])
    min_per_1k_passages = 1000.0 / rate_a / 60.0
    chunks_b = int(phase_b["n_chunks"])
    rate_b = chunks_b / float(phase_b["seconds"])
    min_per_1k_chunks = 1000.0 / rate_b / 60.0
    ok_pdfs = [row for row in phase_c["pdfs"] if row["status"] == "ok"]
    extract_s = sum(float(row.get("seconds", 0.0)) for row in ok_pdfs)
    total_pdf_s = extract_s + float(phase_c["seconds_index"])
    s_per_pdf = total_pdf_s / N_PDFS
    mean_pages = sum(float(row.get("pages", 0)) for row in ok_pdfs) / max(len(ok_pdfs), 1)
    mean_chunks = sum(float(row.get("chunks", 0)) for row in ok_pdfs) / max(len(ok_pdfs), 1)
    p50 = percentile(ms, 50)
    p95 = percentile(ms, 95)
    seconds_nli = float(phase_d["seconds_nli"])
    host = payload.get("host", {})
    empty = payload.get("qdrant_bytes_empty")
    full = payload.get("qdrant_bytes_full")
    qdrant_delta = (
        int(full) - int(empty) if isinstance(empty, int) and isinstance(full, int) else None
    )
    # El índice guarda 20.000 pasajes MIRACL más 20 de señuelo: el coste por
    # millar se reparte entre esos 20.020.
    bytes_per_1k = qdrant_delta / 20.02 if qdrant_delta is not None else None

    summary = {
        "miracl": {
            "n_passages": N_MIRACL_TIMED,
            "seconds": round(float(phase_a["seconds"]), 1),
            "passages_per_s": round(rate_a, 2),
            "min_per_1k_passages": round(min_per_1k_passages, 2),
            "min_per_100k": round(min_per_1k_passages * 100, 1),
            "min_per_1M": round(min_per_1k_passages * 1000, 1),
        },
        "mldr": {
            "n_docs": N_MLDR_DOCS,
            "n_chunks": chunks_b,
            "seconds": round(float(phase_b["seconds"]), 1),
            "chunks_per_s": round(rate_b, 2),
            "min_per_1k_chunks": round(min_per_1k_chunks, 2),
        },
        "pdf": {
            "domain": meta["pdf"]["domain"],
            "n_pdfs": N_PDFS,
            "n_ok": len(ok_pdfs),
            "seconds_total": round(total_pdf_s, 1),
            "s_per_pdf": round(s_per_pdf, 1),
            "mean_pages": round(mean_pages, 1),
            "mean_chunks": round(mean_chunks, 1),
            "min_per_100_pdfs": round(s_per_pdf * 100 / 60, 1),
        },
        "latency": {
            "n_queries": N_QUERIES,
            "p50_ms": round(p50, 1),
            "p95_ms": round(p95, 1),
            "n_nli_pairs": 100,
            "nli_seconds": round(seconds_nli, 1),
            "nli_ms_per_pair": round(seconds_nli * 1000 / 100, 1),
        },
        "vram": {
            "host_before_mib": host.get("vram_before_mib"),
            "host_peak_mib": host.get("vram_peak_mib"),
            "torch_peak_mb": payload.get("vram", {}).get("torch_peak_mb"),
            "gpu": payload.get("gpu"),
        },
        "disk": {
            "laptop_free_gb": host.get("disk_laptop_gb"),
            "skynet_free_gb": host.get("disk_skynet_gb"),
            "skynet_method": host.get("disk_skynet_method"),
            "qdrant_bytes_delta": qdrant_delta,
            "qdrant_bytes_per_1k_passages": round(bytes_per_1k) if bytes_per_1k else None,
            "qdrant_gb_per_100k": round(bytes_per_1k * 100 / 1e9, 2) if bytes_per_1k else None,
            "qdrant_gb_per_1M": round(bytes_per_1k * 1000 / 1e9, 2) if bytes_per_1k else None,
        },
        "index": payload.get("index"),
        "chunk": payload.get("chunk"),
        "models": payload.get("models"),
        "iso": dict(iso),
        "meta": meta,
    }
    reason = (
        f"{N_MIRACL_TIMED} pasajes a {rate_a:.1f}/s, {N_PDFS} PDF a {s_per_pdf:.0f} s/PDF, "
        f"latencia p50 {p50:.0f} ms, 0 fugas"
    )
    return "passed", reason, summary


def proposal(summary: dict[str, Any]) -> dict[str, Any]:
    """Propone los tamaños fijos de R03, R04 y R05b con los ritmos medidos."""
    miracl = summary["miracl"]
    mldr = summary["mldr"]
    pdf = summary["pdf"]
    latency = summary["latency"]
    n_relevant = int(summary["meta"]["n_miracl_relevant"])
    # R03: todas las consultas dev (648) y distractores hasta 90 min.
    budget_90 = 90.0 / miracl["min_per_1k_passages"] * 1000
    n_distractors = max(int(budget_90) - n_relevant, 0)
    r03_minutes = (n_relevant + n_distractors) / 1000 * miracl["min_per_1k_passages"]
    # R04: los 9.551 documentos si caben en 60 min.
    chunks_per_doc = mldr["n_chunks"] / mldr["n_docs"]
    min_all_mldr = 9551 / mldr["n_docs"] * mldr["seconds"] / 60
    r04_full = bool(min_all_mldr <= 60)
    r04_docs = 9551 if r04_full else int(60 / (mldr["seconds"] / 60 / mldr["n_docs"]))
    # R05b/R06: por dominio, los PDF que piden sus 200 preguntas más relleno
    # con semilla fija hasta 200 PDF por dominio; la ingesta total debe
    # caber en 90 minutos.
    min_per_pdf = pdf["s_per_pdf"] / 60
    pdfs_per_domain = 200
    per_domain = int(pdfs_per_domain * min_per_pdf) + 1
    total_pdf_min = per_domain * 8
    out = {
        "r03": {
            "queries": 648,
            "n_relevant": n_relevant,
            "n_distractors": n_distractors,
            "seed": PILOT_SEED,
            "corpus": n_relevant + n_distractors,
            "ingest_minutes": round(r03_minutes, 1),
        },
        "r04": {
            "docs": r04_docs,
            "full": r04_full,
            "queries_dev": 200,
            "queries_test": 200,
            "ingest_minutes": round(min(r04_docs / 9551 * min_all_mldr, min_all_mldr), 1),
        },
        "r05b_r06": {
            "domains": 8,
            "questions_per_domain": 200,
            "pdfs_per_domain": pdfs_per_domain,
            "ingest_minutes_total": round(total_pdf_min, 1),
            "ingest_minutes_per_domain": round(per_domain, 1),
        },
        "gpu_hours_total": round(
            (r03_minutes + min(r04_docs / 9551 * min_all_mldr, min_all_mldr) + total_pdf_min) / 60,
            1,
        ),
        "chunks_per_mldr_doc": round(chunks_per_doc, 1),
        "ms_per_query_p50": latency["p50_ms"],
    }
    return out


def write_results(summary: dict[str, Any], proposed: dict[str, Any]) -> tuple[Path, Path]:
    """Escribe `eval/results/pilot-<fecha>.md` y `.json` (versionables)."""
    results = REPO_ROOT / "eval" / "results"
    results.mkdir(parents=True, exist_ok=True)
    md_path = results / f"pilot-{PILOT_DATE}.md"
    json_path = results / f"pilot-{PILOT_DATE}.json"
    json_path.write_text(
        json.dumps(
            {"date": PILOT_DATE, "summary": summary, "proposal": proposed},
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    r03, r04, r56 = proposed["r03"], proposed["r04"], proposed["r05b_r06"]
    r04_desc = "los 9.551 documentos enteros" if r04["full"] else f"solo {r04['docs']} documentos"
    md_path.write_text(
        f"""# Piloto de coste R00c ({PILOT_DATE})

Medido en Skynet con los modelos reales (bge-m3, reordenador
bge-reranker-v2-m3 y NLI mDeBERTa). Sin LLM en ninguna medida. Tiempos
de ingesta con el pipeline real (extraer, trocear, incrustar, guardar).

## Medidas

| Medida | Valor |
|---|---|
| Ingesta MIRACL-es | {summary["miracl"]["passages_per_s"]} pasajes/s → """
        f"""{summary["miracl"]["min_per_1k_passages"]} min por 1.000 pasajes """
        f"""({summary["miracl"]["min_per_100k"]} min por 100k, """
        f"""{summary["miracl"]["min_per_1M"]} min por 1M) |
| Ingesta MLDR-es | {summary["mldr"]["chunks_per_s"]} chunks/s → """
        f"""{summary["mldr"]["min_per_1k_chunks"]} min por 1.000 chunks """
        f"""({summary["mldr"]["n_chunks"]} chunks de {summary["mldr"]["n_docs"]} docs) |
| PDF ({summary["pdf"]["domain"]}) | {summary["pdf"]["s_per_pdf"]} s por PDF, """
        f"""{summary["pdf"]["mean_pages"]} páginas y {summary["pdf"]["mean_chunks"]} chunks """
        f"""de media → {summary["pdf"]["min_per_100_pdfs"]} min por 100 PDF """
        f"""({summary["pdf"]["n_ok"]}/{summary["pdf"]["n_pdfs"]} legibles) |
| Búsqueda (índice de ~20.000 pasajes) | p50 {summary["latency"]["p50_ms"]} ms, """
        f"""p95 {summary["latency"]["p95_ms"]} ms por consulta híbrida con reordenador """
        f"""({summary["latency"]["n_queries"]} consultas) |
| Verificación NLI | {summary["latency"]["nli_seconds"]} s para """
        f"""{summary["latency"]["n_nli_pairs"]} pares """
        f"""({summary["latency"]["nli_ms_per_pair"]} ms por par) |
| VRAM (GPU {summary["vram"]["gpu"]}) | pico del proceso """
        f"""{summary["vram"]["torch_peak_mb"]} MB; host """
        f"""{summary["vram"]["host_before_mib"]} → {summary["vram"]["host_peak_mib"]} MiB usados |
| Disco | portátil libre {summary["disk"]["laptop_free_gb"]} GB; """
        f"""Skynet libre {summary["disk"]["skynet_free_gb"]} GB """
        f"""(vía {summary["disk"]["skynet_method"]}) |
| Qdrant | {summary["disk"]["qdrant_bytes_per_1k_passages"]} bytes por 1.000 pasajes → """
        f"""{summary["disk"]["qdrant_gb_per_100k"]} GB por 100k, """
        f"""{summary["disk"]["qdrant_gb_per_1M"]} GB por 1M |

Aislamiento: 0 fugas entre tenants y entre `owner_id` (sondas por consulta
más lectura de control positiva).

Regla de borrado: cada ejecución del runner crea solo recursos
`ragmur-p1-<run_id>-*` con su etiqueta y los retira siempre al terminar
(éxito, fallo o plazo) y al cancelar; `ragmur_deploy*` no se toca.

## Tamaños fijos propuestos

- R03 MIRACL-es: las 648 consultas de `dev`; corpus = {r03["n_relevant"]}
  pasajes juzgados relevantes más {r03["n_distractors"]} distractores
  (semilla {r03["seed"]}) = {r03["corpus"]} pasajes, """
        f"""ingesta ≈ {r03["ingest_minutes"]} min (≤ 90 min).
- R04 MLDR-es: {r04_desc} (ingesta ≈ {r04["ingest_minutes"]} min); """
        f"""consultas `dev` (200) y `test` (200).
- R05b/R06 UniDoc-Bench: por dominio, los PDF que piden sus 200 preguntas más
  relleno con semilla fija hasta 200 PDF por dominio (semilla {PILOT_SEED}).
  200 preguntas por dominio. Ingesta total ≈ {r56["ingest_minutes_total"]} min """
        f"""(≈ {r56["ingest_minutes_per_domain"]} min por dominio).
- GPU total estimada R03+R04+R05b+R06: ≈ {proposed["gpu_hours_total"]} h.

Advertencia de contaminación: bge-m3 y el reordenador vieron el `train` de
MIRACL y de MLDR; por eso R03 usa solo `dev` y R04 no ajusta con `test`.
Las cifras de UniDoc-Bench (inglés) van aparte de las de español.
""",
        encoding="utf-8",
    )
    return md_path, json_path


def run(
    directory: Path,
    ssh_host: str | None,
    timeout: float = 5400.0,
) -> dict[str, Any]:
    """Ejecuta la etapa pilot y escribe su log, su JSON y los resultados."""
    log_path = directory / "pilot.log"
    json_path = directory / "pilot.json"
    notes: list[str] = []

    def log(message: str) -> None:
        notes.append(message)
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(message + "\n")

    started = time.time()
    result: dict[str, Any] = {"state": "infra_error", "reason": "sin empezar"}
    try:
        if ssh_host is None:
            raise skynet.SkynetError("sin Skynet no hay GPU para la etapa pilot")
        _, pdf_dir, meta, prepare_notes = prepare()
        for note in prepare_notes:
            log(note)
        payload = run_remote(
            ssh_host, directory.name, directory, pdf_dir, log, log_path, time.time() + timeout
        )
        state, reason, summary = summarize(meta, payload)
        result = {
            "state": state,
            "reason": reason,
            "elapsed_s": round(time.time() - started, 1),
            "summary": summary,
            "log": str(log_path),
            "json": str(json_path),
        }
        if state == "passed":
            proposed = proposal(summary)
            result["proposal"] = proposed
            md_path, _ = write_results(summary, proposed)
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
    "COLLECTION",
    "N_MIRACL_TIMED",
    "N_MLDR_DOCS",
    "N_PDFS",
    "PDF_DOMAIN",
    "PILOT_DATE",
    "PILOT_SEED",
    "PREPARED_NAME",
    "compute_error",
    "compute_output_present",
    "compute_pid",
    "compute_process_dead",
    "disk_skynet_gb",
    "du_qdrant",
    "percentile",
    "prepare",
    "proposal",
    "run",
    "run_remote",
    "select_pdfs",
    "send_pdfs",
    "summarize",
    "vram_used_mib",
    "wait_compute",
    "write_results",
]
