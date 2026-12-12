"""Etapa nli C03: verificador con miles de frases en la RTX 5080.

El portátil prepara (descarga cerrada, selección congelada, preparados que
viajan) y el contenedor ``$P-api`` calcula sobre los preparados, sin importar
cargadores de conjuntos. La salida se resume en matrices por tipo y con 1, 3
y 5 textos, con intervalos de Wilson y referencias de calidad diagnósticas.

Sin Skynet no hay GPU y la etapa queda como error de infraestructura.
"""

from __future__ import annotations

import base64
import binascii
import csv
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any

from eval.phase1 import candidates, datasets, nli_data, skynet, weights
from eval.phase1.nli_data import Pair
from eval.phase1.runner import REPO_ROOT, code_tar_argv, write_json

API_IMAGE = "ragmur_deploy-api:latest"
MODEL_VOLUME = "ragmur_deploy_model_data"
VRAM_REQUIRED_MIB = 8192
VRAM_WAIT_SECONDS = 900.0
POLL_EVERY_SECONDS = 60.0
PREPARED_NAME = "nli.json"
EU_PREPARED_NAME = "eu_dev.json"
EU_DEV_SOURCE = "eval/eu_nli_dev.yaml"

# Lista cerrada de lo que viaja al contenedor de cálculo: código más los dos
# preparados (práctica InferES y desarrollo EU). Ningún sellado viaja jamás:
# la lista nombra ficheros, nunca directorios enteros que pudieran colarlo.
TRAVEL_FILES: tuple[str, ...] = (
    "src",
    "alembic.ini",
    "eval/__init__.py",
    "eval/phase1",
    "eval/.datasets/phase1/prepared/nli.json",
    "eval/.datasets/phase1/prepared/eu_dev.json",
)

# Rutas dentro del contenedor de cálculo (ver `nli_compute.main`).
NLI_OUT_PATH = "/tmp/nli-out.json"
NLI_DONE_PATH = "/tmp/nli-done"
NLI_ERROR_PATH = "/tmp/nli-error"
NLI_PID_PATH = "/tmp/nli-pid"

# Sin estas variables el contenedor usa el modelo por defecto del servicio.
# Con ellas, la etapa mide otro modelo sin cambiar ese valor por defecto:
# ``config.py`` ya lee ``NLI_MODEL`` y ``NLI_REVISION`` del entorno.
NLI_MODEL_ENV = "RAGMUR_NLI_MODEL"
NLI_REVISION_ENV = "RAGMUR_NLI_REVISION"
# Candidato del registro (`eval/phase1/candidates.py`): modelo, revisión,
# tokenizador y su revisión viajan al contenedor; fuera del registro, la etapa
# falla en el portátil antes de tocar Skynet. Tiene prioridad sobre
# ``RAGMUR_NLI_MODEL``, que sigue funcionando igual cuando no se usa.
NLI_CANDIDATE_ENV = "RAGMUR_NLI_CANDIDATE"
NLI_CANDIDATE_CONTAINER_ENV = "NLI_CANDIDATE"


def resolve_stage_candidate() -> candidates.Candidate:
    """Resuelve el candidato de la etapa o falla en el portátil."""
    return candidates.resolve_candidate(os.environ.get(NLI_CANDIDATE_ENV))


def nli_container_env() -> list[str]:
    """Traduce las variables del portátil a ``-e`` de Docker para el contenedor.

    Con candidato del registro viajan modelo, revisión, tokenizador y su
    revisión, más el identificador para el resumen. Sin candidato, la revisión
    solo viaja con un modelo (N02): sin modelo seguiría combinada con el
    modelo por defecto, que no es lo que se quiere medir.
    """
    candidate_raw = os.environ.get(NLI_CANDIDATE_ENV, "").strip()
    if candidate_raw:
        spec = candidates.resolve_candidate(candidate_raw)
        extra = [
            "-e",
            f"NLI_MODEL={spec.model}",
            "-e",
            f"NLI_REVISION={spec.revision}",
            "-e",
            f"{NLI_CANDIDATE_CONTAINER_ENV}={spec.id}",
        ]
        if spec.tokenizer is not None:
            extra += [
                "-e",
                f"NLI_TOKENIZER={spec.tokenizer}",
                "-e",
                f"NLI_TOKENIZER_REVISION={spec.tokenizer_revision}",
            ]
        return extra
    extra = []
    model = os.environ.get(NLI_MODEL_ENV, "").strip()
    revision = os.environ.get(NLI_REVISION_ENV, "").strip()
    if model:
        extra += ["-e", f"NLI_MODEL={model}"]
        if revision:
            extra += ["-e", f"NLI_REVISION={revision}"]
    else:
        # Sin candidato ni modelo, la etapa mide lo desplegado, con su precisión.
        extra += weights.deploy_dtype_env()
    return extra


def read_train_rows(path: Path) -> list[dict[str, str]]:
    """Lee las filas de ``train.csv`` en el orden del fichero."""
    with path.open(encoding="utf-8", newline="") as stream:
        return [dict(row) for row in csv.DictReader(stream)]


def ensure_practice(log: Any) -> dict[str, Path]:
    """Descarga la lista cerrada y devuelve las rutas de los tres ficheros."""
    paths = {
        "inferes": datasets.download_allowed(datasets.INFERES_URL),
        "sqac": datasets.download_allowed(datasets.SQAC_URL),
    }
    from eval.reader import xquad

    xquad_path = xquad.download_dataset()
    paths["xquad"] = xquad_path
    log(f"práctica: inferes={paths['inferes'].stat().st_size} sqac={paths['sqac'].stat().st_size}")
    return paths


def check_vectors(pairs: list[Pair]) -> list[str]:
    """Comprueba los vectores de distractores fijados en el plan."""
    errors: list[str] = []
    by_id = {pair.id: pair for pair in pairs}
    for wanted_id, wanted in nli_data.EXPECTED_VECTORS.items():
        pair = by_id.get(wanted_id)
        if pair is None:
            errors.append(f"vector {wanted_id}: par ausente en la selección")
            continue
        got = tuple(extra.id for extra in nli_data.distractors(pairs, pair, 5)[1:])
        if got != wanted:
            errors.append(f"vector {wanted_id}: {','.join(got)} frente a {','.join(wanted)}")
    return errors


def prepare_eu() -> tuple[list[nli_data.EuPair], Path, list[str]]:
    """Prepara los 233 pares EU de desarrollo desde el yaml revisado a mano.

    Falla cerrado si aparece otro `split` o si no hay 233 afirmaciones. El
    sellado de test no se abre nunca: `load_eu_dev` lo rechaza por su nombre
    antes de tocar el disco.
    """
    notes: list[str] = []
    sealed = datasets.sealed_precheck()
    if sealed:
        raise datasets.SealedError("; ".join(sealed))
    source = REPO_ROOT / EU_DEV_SOURCE
    pairs = nli_data.load_eu_dev(source)
    notes.append(f"EU dev: {len(pairs)} pares desde {source.name}")
    payload = [
        {
            "id": pair.id,
            "premise": pair.premise,
            "hypothesis": pair.hypothesis,
            "label": pair.label,
            "document_id": pair.document_id,
        }
        for pair in pairs
    ]
    prepared = datasets.write_eu_dev(payload)
    notes.append(f"preparado: {prepared} ({len(payload)} pares)")
    return pairs, prepared, notes


def prepare() -> tuple[list[Pair], Path, list[str]]:
    """Prepara los pares de práctica y escribe el fichero que viaja al contenedor."""
    notes: list[str] = []
    sealed = datasets.sealed_precheck()
    if sealed:
        raise datasets.SealedError("; ".join(sealed))
    paths = ensure_practice(notes.append)
    rows = read_train_rows(paths["inferes"])
    pairs = nli_data.select_pairs(rows)
    notes.append(f"selección: {len(pairs)} pares, principal {len(nli_data.principal_only(pairs))}")
    errors: list[str] = []
    if len(pairs) != nli_data.EXPECTED_TOTAL:
        errors.append(f"{len(pairs)} pares frente a {nli_data.EXPECTED_TOTAL}")
    if len(nli_data.principal_only(pairs)) != nli_data.EXPECTED_PRINCIPAL:
        errors.append("cifra principal distinta de 3124")
    errors.extend(check_vectors(pairs))
    if errors:
        raise ValueError("; ".join(errors))
    prepared = datasets.PREPARED_DIR / PREPARED_NAME
    prepared.parent.mkdir(parents=True, exist_ok=True)
    payload = [
        {
            "id": pair.id,
            "premise": pair.premise,
            "hypothesis": pair.hypothesis,
            "label": pair.label,
            "topic": pair.topic,
            "anno": pair.anno,
        }
        for pair in pairs
    ]
    tmp_path = prepared.with_name(prepared.name + ".tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp_path.replace(prepared)
    notes.append(f"preparado: {prepared} ({len(payload)} pares)")
    _eu_pairs, _eu_prepared, eu_notes = prepare_eu()
    notes.extend(eu_notes)
    return pairs, prepared, notes


def gpu_free_mib(host: str) -> int:
    """Lee la VRAM libre de la GPU vía ``nvidia-smi`` (una sola llamada)."""
    out = skynet.remote(
        host, "nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"
    )
    values = [int(line.strip()) for line in out.splitlines() if line.strip().isdigit()]
    if not values:
        raise skynet.SkynetError(f"nvidia-smi sin cifras: {out[:200]!r}")
    return min(values)


def wait_for_gpu(host: str, deadline: float, log: Any) -> None:
    """Espera hasta 15 min a 8 GiB libres; si no, falla como infraestructura."""
    while True:
        free = gpu_free_mib(host)
        log(f"VRAM libre: {free} MiB")
        if free >= VRAM_REQUIRED_MIB:
            return
        if time.time() >= deadline:
            raise skynet.SkynetError(f"solo {free} MiB libres tras la espera")
        time.sleep(POLL_EVERY_SECONDS)


def deploy_snapshot(host: str | None) -> set[str]:
    """Registra los contenedores del despliegue que nunca se deben tocar."""
    out = skynet.remote(host, "docker", "ps", "--format", "{{.ID}},{{.Names}}")
    return {line.strip() for line in out.splitlines() if "ragmur_deploy" in line and line.strip()}


def start_api(host: str, run_id: str, network: str) -> str:
    """Levanta el contenedor de cálculo con GPU y modelos de solo lectura.

    La base sale de la caché del volumen (`HF_HUB_OFFLINE=1`). Un candidato
    distinto de `base` se descarga dentro del contenedor desechable
    (`HF_HUB_OFFLINE=0` con caché en `/tmp/candidates`, que muere con él);
    el volumen de modelos sigue montado de solo lectura en ambos casos.
    """
    name = f"{skynet.prefix(run_id)}-api"
    candidate = resolve_stage_candidate()
    offline = "1"
    cache = "/app/models/huggingface"
    if candidate.id != "base":
        offline = "0"
        cache = "/tmp/candidates"
    weights.ensure(host, run_id, API_IMAGE)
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
        *weights.mount_args(run_id),
        "-w",
        "/tmp",
        "-e",
        f"HF_HUB_OFFLINE={offline}",
        "-e",
        f"MODEL_CACHE_DIR={cache}",
        "-e",
        "STORAGE_DIR=/app/storage",
        "-e",
        "EMBEDDING_DEVICE=cuda",
        "-e",
        "DATABASE_URL=postgresql+asyncpg://ragmur:x@127.0.0.1:5432/x",
        "-e",
        "API_KEY_HMAC_SECRET=test-only-hmac-secret",
        "-e",
        "QDRANT_URL=http://127.0.0.1:6333",
        "-e",
        "PYTHONPATH=/tmp/code/src:/tmp/code",
        *nli_container_env(),
        API_IMAGE,
        "sleep",
        "7200",
        timeout=180.0,
    )
    return name


def copy_code(host: str, api: str, log_path: Path) -> None:
    """Copia el código y los preparados al contenedor (tubería local, sin shell remota)."""
    skynet.remote(host, "docker", "exec", api, "mkdir", "-p", "/tmp/code")
    with log_path.open("ab") as handle:
        tar_proc = subprocess.Popen(
            code_tar_argv(TRAVEL_FILES),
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
            ssh_code = ssh_proc.wait(timeout=600.0)
            tar_code = tar_proc.wait(timeout=60.0)
        finally:
            for proc in (tar_proc, ssh_proc):
                if proc.poll() is None:
                    proc.kill()
        if tar_code != 0 or ssh_code != 0:
            raise skynet.SkynetError(f"copia de código fallida: tar={tar_code} ssh={ssh_code}")


def container_alive(host: str, api: str) -> bool:
    """Comprueba que el contenedor de cálculo siga en marcha."""
    out = skynet.remote(host, "docker", "ps", "-q", "--filter", f"name={api}")
    return bool(out.strip())


def compute_done(host: str, api: str) -> bool:
    """Comprueba el marcador que el cálculo escribe al terminar."""
    try:
        skynet.remote(host, "docker", "exec", api, "test", "-f", NLI_DONE_PATH)
    except skynet.SkynetError:
        return False
    return True


def compute_error(host: str, api: str) -> str | None:
    """Lee el marcador de error del cálculo, si existe."""
    try:
        return skynet.remote(host, "docker", "exec", api, "cat", NLI_ERROR_PATH)
    except skynet.SkynetError:
        return None


def compute_pid(host: str, api: str) -> int | None:
    """Lee el PID que el cálculo escribe al arrancar, si ya existe."""
    try:
        raw = skynet.remote(host, "docker", "exec", api, "cat", NLI_PID_PATH)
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
        skynet.remote(host, "docker", "exec", api, "test", "-f", NLI_OUT_PATH)
    except skynet.SkynetError:
        return False
    return True


def wait_compute(host: str, api: str, deadline: float, log: Any) -> None:
    """Espera el marcador del cálculo; ningún fallo espera al plazo.

    Sale con error si el cálculo escribe su marcador de error, si su proceso
    ya no vive sin dejar salida, o si el contenedor muere antes de terminar.
    """
    pid: int | None = None
    while time.time() < deadline:
        if compute_done(host, api):
            return
        error = compute_error(host, api)
        if error is not None:
            raise skynet.SkynetError(f"el cálculo NLI falló: {error[:500]}")
        if pid is None:
            pid = compute_pid(host, api)
        if (
            pid is not None
            and compute_process_dead(host, api, pid)
            and not compute_output_present(host, api)
        ):
            raise skynet.SkynetError("el cálculo NLI murió sin dejar salida")
        if not container_alive(host, api):
            raise skynet.SkynetError("el contenedor de cálculo murió antes de terminar")
        log("cálculo en curso...")
        time.sleep(POLL_EVERY_SECONDS)
    raise skynet.SkynetError("plazo del cálculo agotado")


def collect_text(host: str, api: str, path: str) -> str:
    """Recoge un fichero del contenedor en base64 (una sola llamada)."""
    out = skynet.remote(host, "docker", "exec", api, "base64", "-w0", path, timeout=300.0)
    try:
        return base64.b64decode(out).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError) as exc:
        raise skynet.SkynetError(f"no se pudo decodificar {path}: {exc}") from exc


def deploy_api_on(snapshot: set[str]) -> bool:
    """Dice si el despliegue propio sigue encendido (VRAM ocupada por él)."""
    return any("ragmur_deploy-api-1" in line for line in snapshot)


def ollama_loaded_models(host: str) -> list[str] | None:
    """Lista los modelos cargados en Ollama, o None si no se pudo mirar.

    Antes de medir el coste, la sonda exige que no haya ningún modelo
    cargado: un Ollama ocupado robaría VRAM y falsearía el pico. Vacío
    significa descargado; None, que la comprobación falló.
    """
    try:
        out = skynet.remote(host, "docker", "exec", "ollama-general", "ollama", "ps")
    except skynet.SkynetError:
        return None
    return [line.strip() for line in out.splitlines() if line.strip()]


def run_remote(host: str, run_id: str, log: Any, log_path: Path, deadline: float) -> dict[str, Any]:
    """Levanta el contenedor GPU, calcula, recoge y limpia siempre."""
    before = deploy_snapshot(host)
    network = skynet.create_network(host, run_id)
    api = ""
    try:
        wait_for_gpu(host, time.time() + VRAM_WAIT_SECONDS, log)
        host_probe: dict[str, Any] = {
            "ollama_models": ollama_loaded_models(host),
            "deploy_api_on": deploy_api_on(before),
        }
        api = start_api(host, run_id, network)
        copy_code(host, api, log_path)
        skynet.remote(
            host,
            "docker",
            "exec",
            "-d",
            api,
            "/app/.venv/bin/python",
            "-m",
            "eval.phase1.nli_compute",
            "--prepared",
            "/tmp/code/eval/.datasets/phase1/prepared/nli.json",
            "--eu-prepared",
            "/tmp/code/eval/.datasets/phase1/prepared/eu_dev.json",
            "--out",
            NLI_OUT_PATH,
            "--log",
            "/tmp/nli-run.log",
        )
        wait_compute(host, api, deadline, log)
        try:
            container_log = skynet.remote(host, "docker", "exec", api, "cat", "/tmp/nli-run.log")
            log(f"contenedor: {container_log.strip()[-2000:]}")
        except skynet.SkynetError:
            log("contenedor: sin log interno")
        payload = json.loads(collect_text(host, api, NLI_OUT_PATH))
        if not isinstance(payload, dict):
            raise skynet.SkynetError("salida del cálculo ilegible")
        payload["host_probe"] = host_probe
        return payload
    finally:
        if api:
            skynet.stop_container(host, api)
        skynet.remove_network(host, network)
        after = deploy_snapshot(host)
        if after != before:
            raise skynet.SkynetError(
                f"el despliegue cambió: antes {sorted(before)} ahora {sorted(after)}"
            )


def summarize(pairs: list[Pair], payload: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    """Compara celdas (±5, solo la base), aplica referencias y devuelve estado.

    Las celdas esperadas son las de la base: un candidato distinto da celdas
    distintas por construcción y no falla por ellas. Sin filas completas o
    con identificadores mal, cualquier candidato sigue siendo hard_failed.
    """
    candidate = str(payload.get("candidate", "base"))
    rows = payload.get("rows")
    if not isinstance(rows, list) or len(rows) != nli_data.EXPECTED_TOTAL:
        got = len(rows) if isinstance(rows, list) else type(rows).__name__
        return "hard_failed", f"cálculo incompleto: {got} pares", {}
    by_id = {str(row.get("id")): row for row in rows if isinstance(row, dict)}
    if len(by_id) != nli_data.EXPECTED_TOTAL:
        return "hard_failed", "identificadores duplicados o ausentes en la salida", {}
    kinds = {pair.id for pair in pairs if pair.anno != "Automated"}
    principal = [by_id[pair_id] for pair_id in kinds if pair_id in by_id]
    if len(principal) != nli_data.EXPECTED_PRINCIPAL:
        return "hard_failed", f"principal {len(principal)} frente a 3124", {}
    for row in principal:
        row["y"] = str(row.get("y"))
    matrices = {key: nli_data.confusion(principal, key) for key in ("v", "v3", "v5")}
    if candidate == "base":
        mismatches: list[str] = []
        for key, count in ((1, "v"), (3, "v3"), (5, "v5")):
            mismatches.extend(nli_data.cell_mismatches(matrices[count], key))
        if mismatches:
            return "hard_failed", "; ".join(mismatches[:6]), {"mismatches": mismatches}
    refs = nli_data.quality_refs(matrices["v"])
    baseline_hits = sum(
        1
        for pair in pairs
        if pair.anno != "Automated" and nli_data.baseline_shape(pair.hypothesis) == pair.label
    )
    halves: dict[str, Any] = {}
    for half_name in nli_data.HALVES:
        half_rows = [row for row in principal if nli_data.half_of(str(row.get("id"))) == half_name]
        half_matrix = nli_data.confusion(half_rows, "v")
        half_refs = nli_data.quality_refs(half_matrix)
        halves[half_name] = {
            "counts": {"principal": len(half_rows)},
            "refs": half_refs,
        }
    summary: dict[str, Any] = {
        "device": payload.get("device"),
        "candidate": payload.get("candidate", "base"),
        "model": payload.get("model", "unknown"),
        "revision": payload.get("revision", "unknown"),
        "tokenizer": payload.get("tokenizer", payload.get("model", "unknown")),
        "tokenizer_revision": payload.get("tokenizer_revision", payload.get("revision", "unknown")),
        "label_kind": payload.get("label_kind", "three-way"),
        "download_s": payload.get("download_s", 0.0),
        "load_s": payload.get("load_s", 0.0),
        "thresholds": payload.get("thresholds"),
        "elapsed_s": payload.get("elapsed_s"),
        "counts": {"total": len(rows), "principal": len(principal)},
        "halves": halves,
        "matrices": {
            key: {human: dict(counter) for human, counter in matrix.items()}
            for key, matrix in matrices.items()
        },
        "refs": refs,
        "baseline_shape_accuracy": baseline_hits / len(principal) if principal else 0.0,
    }
    # Segunda prueba (V03): FS y recall EU con Wilson. Solo informa: la nota
    # de la etapa sale de la práctica InferES, nunca de estas filas.
    eu_rows = payload.get("eu_rows", [])
    if isinstance(eu_rows, list) and eu_rows:
        thresholds = payload.get("thresholds") or [0.9, 0.5, 0.75, 0.15]
        summary["eu"] = nli_data.summarize_eu(
            [
                {"y": str(row.get("y")), "e": str(row.get("e")), "c": str(row.get("c"))}
                for row in eu_rows
                if isinstance(row, dict)
            ],
            float(thresholds[0]),
            float(thresholds[1]),
            float(thresholds[2]),
            float(thresholds[3]),
        )
    else:
        summary["eu"] = None
    # Sonda de coste del contenedor más contexto del anfitrión. También
    # informa: ningún umbral, `top_k` ni defecto cambia por ella.
    summary["probe"] = payload.get("probe")
    summary["host_probe"] = payload.get("host_probe")
    quality = nli_data.quality_errors(refs)
    if quality:
        return "quality_failed", "; ".join(quality), summary
    return "passed", f"3124 pares, respaldo falso {refs['false_support']:.3f}", summary


def run(
    directory: Path,
    ssh_host: str | None,
    timeout: float = 5400.0,
) -> dict[str, Any]:
    """Ejecuta la etapa nli y escribe su log y su JSON."""
    log_path = directory / "nli.log"
    json_path = directory / "nli.json"
    rows_path = directory / "nli-rows.json"
    notes: list[str] = []

    def log(message: str) -> None:
        notes.append(message)
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(message + "\n")

    started = time.time()
    result: dict[str, Any] = {"state": "infra_error", "reason": "sin empezar"}
    try:
        candidate = resolve_stage_candidate()
        log(f"candidato: {candidate.id} ({candidate.model} @ {candidate.revision})")
        if ssh_host is None:
            raise skynet.SkynetError("sin Skynet no hay GPU para la etapa nli")
        pairs, _, prepare_notes = prepare()
        for note in prepare_notes:
            log(note)
        payload = run_remote(ssh_host, directory.name, log, log_path, time.time() + timeout)
        write_json(rows_path, payload)
        eu_rows = payload.get("eu_rows", [])
        eu_count = len(eu_rows) if isinstance(eu_rows, list) else 0
        log(f"filas: {rows_path} ({len(payload.get('rows', []))} pares, {eu_count} EU)")
        state, reason, summary = summarize(pairs, payload)
        result = {
            "state": state,
            "reason": reason,
            "elapsed_s": round(time.time() - started, 1),
            "summary": summary,
            "log": str(log_path),
            "json": str(json_path),
        }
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
    "EU_DEV_SOURCE",
    "EU_PREPARED_NAME",
    "MODEL_VOLUME",
    "NLI_CANDIDATE_CONTAINER_ENV",
    "NLI_CANDIDATE_ENV",
    "NLI_DONE_PATH",
    "NLI_ERROR_PATH",
    "NLI_MODEL_ENV",
    "NLI_OUT_PATH",
    "NLI_PID_PATH",
    "NLI_REVISION_ENV",
    "POLL_EVERY_SECONDS",
    "PREPARED_NAME",
    "TRAVEL_FILES",
    "VRAM_REQUIRED_MIB",
    "VRAM_WAIT_SECONDS",
    "check_vectors",
    "collect_text",
    "compute_done",
    "compute_error",
    "compute_output_present",
    "compute_pid",
    "compute_process_dead",
    "container_alive",
    "copy_code",
    "deploy_api_on",
    "deploy_snapshot",
    "ensure_practice",
    "gpu_free_mib",
    "nli_container_env",
    "ollama_loaded_models",
    "prepare",
    "prepare_eu",
    "read_train_rows",
    "resolve_stage_candidate",
    "run",
    "run_remote",
    "start_api",
    "summarize",
    "wait_compute",
    "wait_for_gpu",
]
