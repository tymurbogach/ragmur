"""Etapa nli_ext R07: el verificador frente a conjuntos externos en inglés.

El portátil prepara (cargadores cerrados, etiquetas del dataset, mitades por
hash, ficheros compactos que viajan) y el contenedor ``$P-api`` calcula sobre
los preparados con el verificador real del servicio en la RTX 5080: la salida
vuelve como JSON por grupos, en orden de prioridad. Nada se ajusta y ningún
umbral cambia: solo se mide.

Grupos (si el plazo corta, lo primero es lo que más vale): LLM-AggreFact
`test`, AttributionBench `merged_test` y `test_ood`, AttributionBench
`merged_dev` y LLM-AggreFact `dev` (diagnóstico, aparte).

Limpieza: el contenedor y la red llevan la etiqueta de la ejecución y se
retiran en `finally` (éxito, fallo o plazo agotado); `cancel` usa la misma
etiqueta. `ragmur_deploy*` nunca se toca (se comprueba antes y después).
Sin Skynet no hay GPU y la etapa queda como error de infraestructura.
"""

from __future__ import annotations

import base64
import binascii
import json
import subprocess
import time
from pathlib import Path
from typing import Any

from eval.phase1 import datasets, nli, nli_ext_data, skynet
from eval.phase1.nli_ext_data import GROUPS
from eval.phase1.runner import REPO_ROOT, code_tar_argv, write_json

API_IMAGE = nli.API_IMAGE
MODEL_VOLUME = nli.MODEL_VOLUME
VRAM_REQUIRED_MIB = nli.VRAM_REQUIRED_MIB
VRAM_WAIT_SECONDS = nli.VRAM_WAIT_SECONDS
POLL_EVERY_SECONDS = 60.0

NLI_EXT_DATE = "2026-12-04"
PREPARED_PREFIX = "nli_ext"
NLI_EXT_TIMEOUT_FALLBACK = 10800.0

# Lista cerrada de lo que viaja al contenedor de cálculo: código más los cinco
# preparados por grupos. Ningún sellado viaja jamás: la lista nombra ficheros,
# nunca directorios enteros que pudieran colarlo.
TRAVEL_FILES: tuple[str, ...] = (
    "src",
    "alembic.ini",
    "eval/__init__.py",
    "eval/phase1",
    *(f"eval/.datasets/phase1/prepared/{PREPARED_PREFIX}-{spec.group_id}.json" for spec in GROUPS),
)

# Rutas dentro del contenedor de cálculo (ver `nli_ext_compute.main`).
NLI_EXT_OUT_DIR = "/tmp/nli-ext-out"
NLI_EXT_DONE_PATH = "/tmp/nli-ext-out/nli-ext-done"
NLI_EXT_ERROR_PATH = "/tmp/nli-ext-out/nli-ext-error"
NLI_EXT_PID_PATH = "/tmp/nli-ext-out/nli-ext-pid"


def prepared_name(group_id: str) -> str:
    """Nombre del preparado de un grupo."""
    return f"{PREPARED_PREFIX}-{group_id}.json"


def prepare() -> tuple[dict[str, list[dict[str, Any]]], dict[str, int], list[str]]:
    """Prepara los pares por grupos y escribe los ficheros que viajan.

    Devuelve (filas por grupo, saltadas por grupo, notas). Las filas sin
    referencias (AttributionBench) se saltan y se cuentan: sin documento no
    hay nada que verificar.
    """
    notes: list[str] = []
    sealed = datasets.sealed_precheck()
    if sealed:
        raise datasets.SealedError("; ".join(sealed))
    from eval.external.registry import ensure

    ensure()
    notes.append("registro externo verificado")
    payloads: dict[str, list[dict[str, Any]]] = {}
    skipped: dict[str, int] = {}
    for spec in GROUPS:
        rows, missing = nli_ext_data.build_group_payload(spec)
        payloads[spec.group_id] = rows
        skipped[spec.group_id] = missing
        prepared = datasets.PREPARED_DIR / prepared_name(spec.group_id)
        prepared.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = prepared.with_name(prepared.name + ".tmp")
        tmp_path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        tmp_path.replace(prepared)
        notes.append(f"{spec.group_id}: {len(rows)} pares ({missing} filas sin referencias)")
    total = sum(len(rows) for rows in payloads.values())
    notes.append(f"preparados: {len(payloads)} grupos, {total} pares")
    return payloads, skipped, notes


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
            ssh_code = ssh_proc.wait(timeout=900.0)
            tar_code = tar_proc.wait(timeout=60.0)
        finally:
            for proc in (tar_proc, ssh_proc):
                if proc.poll() is None:
                    proc.kill()
        if tar_code != 0 or ssh_code != 0:
            raise skynet.SkynetError(f"copia de código fallida: tar={tar_code} ssh={ssh_code}")


def compute_done(host: str, api: str) -> bool:
    """Comprueba el marcador que el cálculo escribe al terminar."""
    try:
        skynet.remote(host, "docker", "exec", api, "test", "-f", NLI_EXT_DONE_PATH)
    except skynet.SkynetError:
        return False
    return True


def compute_error(host: str, api: str) -> str | None:
    """Lee el marcador de error del cálculo, si existe."""
    try:
        return skynet.remote(host, "docker", "exec", api, "cat", NLI_EXT_ERROR_PATH)
    except skynet.SkynetError:
        return None


def compute_pid(host: str, api: str) -> int | None:
    """Lee el PID que el cálculo escribe al arrancar, si ya existe."""
    try:
        raw = skynet.remote(host, "docker", "exec", api, "cat", NLI_EXT_PID_PATH)
    except skynet.SkynetError:
        return None
    try:
        return int(raw.strip())
    except ValueError:
        return None


def compute_output_present(host: str, api: str) -> bool:
    """Dice si el cálculo ya dejó algún grupo, aunque no marcase el final."""
    try:
        out = skynet.remote(host, "docker", "exec", api, "ls", NLI_EXT_OUT_DIR)
    except skynet.SkynetError:
        return False
    return bool(out.strip())


def fetch_group(host: str, api: str, group_id: str) -> dict[str, Any] | None:
    """Recoge la salida de un grupo terminado; None si aún no está."""
    try:
        raw = skynet.remote(
            host, "docker", "exec", api, "base64", "-w0", f"{NLI_EXT_OUT_DIR}/{group_id}.json"
        )
    except skynet.SkynetError:
        return None
    try:
        payload = json.loads(base64.b64decode(raw).decode("utf-8"))
    except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
        raise skynet.SkynetError(f"grupo {group_id} ilegible: {exc}") from exc
    return payload if isinstance(payload, dict) else None


def wait_compute(
    host: str,
    api: str,
    directory: Path,
    fetched: dict[str, dict[str, Any]],
    deadline: float,
    log: Any,
) -> None:
    """Espera el marcador recogiendo cada grupo al terminar (punto de control).

    Cada grupo recogido se guarda en el directorio de la ejecución: si la
    etapa se reanuda, los grupos ya recogidos no se vuelven a calcular.
    Ningún fallo espera al plazo.
    """
    groups_dir = directory / "nli-ext-groups"
    groups_dir.mkdir(parents=True, exist_ok=True)
    pid: int | None = None
    while time.time() < deadline:
        if compute_done(host, api):
            for spec in GROUPS:
                if spec.group_id not in fetched:
                    payload = fetch_group(host, api, spec.group_id)
                    if payload is not None:
                        fetched[spec.group_id] = payload
                        write_json(groups_dir / f"{spec.group_id}.json", payload)
            return
        error = compute_error(host, api)
        if error is not None:
            raise skynet.SkynetError(f"el cálculo nli_ext falló: {error[:500]}")
        if pid is None:
            pid = compute_pid(host, api)
        if (
            pid is not None
            and nli.compute_process_dead(host, api, pid)
            and not compute_output_present(host, api)
        ):
            raise skynet.SkynetError("el cálculo nli_ext murió sin dejar salida")
        if not nli.container_alive(host, api):
            raise skynet.SkynetError("el contenedor de cálculo murió antes de terminar")
        for spec in GROUPS:
            if spec.group_id not in fetched:
                payload = fetch_group(host, api, spec.group_id)
                if payload is not None:
                    fetched[spec.group_id] = payload
                    write_json(groups_dir / f"{spec.group_id}.json", payload)
                    log(f"grupo {spec.group_id} recogido ({len(fetched)}/{len(GROUPS)})")
        log("cálculo en curso...")
        time.sleep(POLL_EVERY_SECONDS)
    raise skynet.SkynetError("plazo del cálculo agotado")


def run_remote(
    host: str,
    run_id: str,
    log: Any,
    log_path: Path,
    directory: Path,
    deadline: float,
) -> dict[str, Any]:
    """Levanta el contenedor GPU, calcula por grupos, recoge y limpia siempre."""
    before = nli.deploy_snapshot(host)
    network = skynet.create_network(host, run_id)
    api = ""
    try:
        nli.wait_for_gpu(host, time.time() + VRAM_WAIT_SECONDS, log)
        api = nli.start_api(host, run_id, network)
        copy_code(host, api, log_path)
        groups_dir = directory / "nli-ext-groups"
        fetched: dict[str, dict[str, Any]] = {}
        if groups_dir.is_dir():
            for path in sorted(groups_dir.glob("*.json")):
                try:
                    payload = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if isinstance(payload, dict) and payload.get("group") == path.stem:
                    fetched[path.stem] = payload
        pending = [spec.group_id for spec in GROUPS if spec.group_id not in fetched]
        log(f"grupos pendientes: {pending if pending else ['ninguno']}")
        if pending:
            skynet.remote(host, "docker", "exec", api, "mkdir", "-p", NLI_EXT_OUT_DIR)
            command: list[str] = [
                "docker",
                "exec",
                "-d",
                api,
                "/app/.venv/bin/python",
                "-m",
                "eval.phase1.nli_ext_compute",
                "--prepared-dir",
                "/tmp/code/eval/.datasets/phase1/prepared",
                "--groups",
                *pending,
                "--out-dir",
                NLI_EXT_OUT_DIR,
                "--log",
                "/tmp/nli-ext-run.log",
            ]
            skynet.remote(host, *command)
            wait_compute(host, api, directory, fetched, deadline, log)
            try:
                container_log = skynet.remote(
                    host, "docker", "exec", api, "cat", "/tmp/nli-ext-run.log"
                )
                log(f"contenedor: {container_log.strip()[-2000:]}")
            except skynet.SkynetError:
                log("contenedor: sin log interno")
        compute_summary: dict[str, Any] = {}
        try:
            raw = skynet.remote(
                host,
                "docker",
                "exec",
                api,
                "base64",
                "-w0",
                f"{NLI_EXT_OUT_DIR}/nli-ext-summary.json",
            )
            compute_summary = json.loads(base64.b64decode(raw).decode("utf-8"))
        except skynet.SkynetError:
            log("contenedor: sin resumen global (se usa lo recogido por grupos)")
        return {"groups": fetched, "compute": compute_summary}
    finally:
        if api:
            skynet.stop_container(host, api)
        skynet.remove_network(host, network)
        after = nli.deploy_snapshot(host)
        if after != before:
            raise skynet.SkynetError(
                f"el despliegue cambió: antes {sorted(before)} ahora {sorted(after)}"
            )


def join_rows(
    payloads: dict[str, list[dict[str, Any]]],
    fetched: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Une preparados con puntuaciones por id; devuelve filas y problemas."""
    rows: list[dict[str, Any]] = []
    problems: list[str] = []
    for spec in GROUPS:
        prepared = {str(item["id"]): item for item in payloads.get(spec.group_id, [])}
        output = fetched.get(spec.group_id)
        if output is None:
            problems.append(f"grupo {spec.group_id} sin salida")
            continue
        scored = output.get("rows")
        if not isinstance(scored, list):
            problems.append(f"grupo {spec.group_id} con filas ilegibles")
            continue
        by_id = {str(item.get("id")): item for item in scored if isinstance(item, dict)}
        missing = [key for key in prepared if key not in by_id]
        extra = [key for key in by_id if key not in prepared]
        if missing:
            problems.append(f"grupo {spec.group_id}: {len(missing)} pares sin puntuar")
        if extra:
            problems.append(f"grupo {spec.group_id}: {len(extra)} filas desconocidas")
        for key, meta in prepared.items():
            scored_row = by_id.get(key)
            if not isinstance(scored_row, dict):
                continue
            rows.append(
                {
                    "id": key,
                    "group": spec.group_id,
                    "source": str(meta["source"]),
                    "split": str(meta["split"]),
                    "half": str(meta["half"]),
                    "official_test": bool(meta["official_test"]),
                    "gold": bool(meta["supported"]),
                    "doc_chars": len(str(meta["document"])),
                    "e": scored_row.get("e"),
                    "c": scored_row.get("c"),
                    "n_windows": scored_row.get("n_windows", 0),
                    "rejected": bool(scored_row.get("rejected", False)),
                }
            )
    return rows, problems


def explain_high_fs(
    rows: list[dict[str, Any]],
    metrics: dict[str, Any],
    threshold: float = 0.05,
    limits: tuple[float, float, float, float] = (0.9, 0.5, 0.75, 0.15),
) -> list[dict[str, Any]]:
    """Fuentes con FS alto y su causa probable, solo con evidencia medida.

    Compara, dentro de cada fuente, el FS por cajones de ventanas y la parte
    que excede la ventana con la media global. Si nada medido lo sostiene,
    la causa es "no consta": no se inventa ninguna explicación.
    """
    global_over = float(metrics.get("over_window_share", 0.0))
    global_docs = sum(int(row["doc_chars"]) for row in rows) / max(len(rows), 1)
    findings: list[dict[str, Any]] = []
    for source, entry in metrics["by_source"].items():
        if not isinstance(entry, dict) or float(entry.get("fs", 0.0)) <= threshold:
            continue
        own = [row for row in rows if row["source"] == source and not row.get("rejected")]
        over = sum(1 for row in own if int(row["n_windows"]) > 1) / max(len(own), 1)
        mean_docs = sum(int(row["doc_chars"]) for row in own) / max(len(own), 1)
        buckets: dict[str, list[bool]] = {}
        for row in own:
            buckets.setdefault(nli_ext_data.bucket_of(int(row["n_windows"])), []).append(
                bool(row["gold"])
            )
        fs_by_bucket: dict[str, float] = {}
        for bucket, flags in buckets.items():
            neg = sum(1 for gold in flags if not gold)
            if neg >= 20:
                idx = [i for i, gold in enumerate(flags) if not gold]
                accepted = sum(
                    1
                    for i in idx
                    if nli_ext_data.is_supported(
                        float(own[i]["e"] or 0.0), float(own[i]["c"] or 0.0), *limits
                    )
                )
                fs_by_bucket[bucket] = round(accepted / neg, 4)
        ordered = [fs_by_bucket.get(key) for key in nli_ext_data.WINDOW_BUCKETS]
        present = [value for value in ordered if value is not None]
        grows = len(present) >= 2 and present[-1] > present[0]
        if grows and over > global_over:
            cause = (
                "muchas ventanas: el FS crece con las ventanas y la fuente "
                "excede la ventana más que la media"
            )
        elif mean_docs > 2 * global_docs:
            cause = "documentos largos: media de caracteres muy superior a la global"
        else:
            cause = "no consta"
        findings.append(
            {
                "source": source,
                "fs": entry["fs"],
                "n": entry["n"],
                "over_window_share": round(over, 4),
                "mean_doc_chars": round(mean_docs, 1),
                "fs_by_windows": fs_by_bucket,
                "cause": cause,
            }
        )
    return findings


def service_supported_threshold() -> float:
    """Umbral de apoyo medido y adoptado: el valor por defecto del servicio (§3.64)."""
    from ragmur.core.config import Settings

    return float(Settings.model_fields["verify_supported_threshold"].default)


def summarize(
    payloads: dict[str, list[dict[str, Any]]],
    skipped: dict[str, int],
    collected: dict[str, Any],
) -> tuple[str, str, dict[str, Any]]:
    """Une, comprueba que la medida está completa y calcula las métricas."""
    fetched = collected.get("groups")
    compute = collected.get("compute")
    if not isinstance(fetched, dict) or not isinstance(compute, dict):
        return "hard_failed", "recogida ilegible", {}
    thresholds = compute.get("thresholds") or [0.9, 0.5, 0.75, 0.15]
    try:
        supported, weak, contradiction, margin = (float(value) for value in thresholds)
    except (TypeError, ValueError):
        return "hard_failed", "umbrales ilegibles", {}
    if abs(supported - service_supported_threshold()) > 1e-9:
        return "hard_failed", f"el umbral de apoyo cambió a {supported}: sin medir", {}
    rows, problems = join_rows(payloads, fetched)
    if problems:
        return "hard_failed", "; ".join(problems), {"problems": problems}
    metrics = nli_ext_data.summarize_scored(rows, supported, weak, contradiction, margin)
    high_fs = explain_high_fs(rows, metrics, limits=(supported, weak, contradiction, margin))
    summary: dict[str, Any] = {
        "device": compute.get("device"),
        "model": compute.get("model", "unknown"),
        "revision": compute.get("revision", "unknown"),
        "thresholds": {
            "supported": supported,
            "weak": weak,
            "contradiction": contradiction,
            "conflict_margin": margin,
        },
        "groups": {
            spec.group_id: {
                "n_pairs": len(payloads.get(spec.group_id, [])),
                "n_skipped": skipped.get(spec.group_id, 0),
            }
            for spec in GROUPS
        },
        "metrics": metrics,
        "high_fs_sources": high_fs,
        "isolation": "no aplica: la etapa no usa tenants (solo pares medidos)",
    }
    total = sum(len(items) for items in payloads.values())
    reason = (
        f"{metrics['n_scored']} pares puntuados de {total}, "
        f"respaldo falso global {metrics['global']['fs']:.4f}, "
        f"recall de apoyo {metrics['global']['recall']:.4f}, "
        f"{metrics['n_rejected']} rechazados por longitud"
    )
    return "passed", reason, summary


def write_results(summary: dict[str, Any]) -> tuple[Path, Path]:
    """Escribe `eval/results/nli-ext-<fecha>.md` y `.json` (versionables)."""
    results = REPO_ROOT / "eval" / "results"
    results.mkdir(parents=True, exist_ok=True)
    md_path = results / f"nli-ext-{NLI_EXT_DATE}.md"
    json_path = results / f"nli-ext-{NLI_EXT_DATE}.json"
    json_path.write_text(
        json.dumps({"date": NLI_EXT_DATE, "summary": summary}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    md_path.write_text(render_report(summary), encoding="utf-8")
    return md_path, json_path


def render_report(summary: dict[str, Any]) -> str:
    """Informe en español sencillo sobre la medida en inglés."""
    metrics = summary["metrics"]
    lines = [
        f"# Verificador frente a conjuntos externos en inglés ({NLI_EXT_DATE})",
        "",
        "El verificador NLI es el modelo que dice si un texto apoya una",
        "afirmación: compara un documento (premisa) con una frase (hipótesis)",
        "y devuelve una probabilidad de apoyo. El servicio acepta la frase",
        "como apoyada cuando esa probabilidad llega a 0,90. Esta medida usa",
        "el verificador actual sin cambiar nada: mismo modelo y mismo umbral.",
        "",
        "Los datos están en inglés y sus cifras van aparte de las de español.",
        "Ningún LLM crea etiquetas ni decide nada: la respuesta correcta sale",
        "de cada conjunto y la nota la calcula un programa.",
        "",
        "## Alcance",
        "",
        f"Modelo: {summary['model']} @ {summary['revision']}.",
        f"Dispositivo donde se midió: {summary['device']}.",
        "Umbral de apoyo: 0,90 (sin cambios).",
        "",
        "Grupos medidos, en orden de prioridad:",
        "",
    ]
    for spec in GROUPS:
        entry = summary["groups"][spec.group_id]
        lines.append(
            f"- {spec.family} `{spec.split}`: {entry['n_pairs']} pares "
            f"({entry['n_skipped']} filas sin referencias saltadas)."
        )
    lines += [
        "",
        "Mitades: cada par cae en selección o en confirmación por el hash de",
        "su id (la misma regla que el resto del ciclo). `test` oficial no",
        "sirve para ajustar nada: solo para la medida final.",
        "",
        "## Resultado global",
        "",
        f"Pares puntuados: {metrics['n_scored']}.",
        f"Rechazados por longitud (la frase no cabe ni sola): {metrics['n_rejected']}.",
        "En el servicio serían un error 422 y se cuentan aparte.",
        f"Pares que exceden la ventana del modelo: {metrics['n_over_window']} "
        f"({metrics['over_window_share'] * 100:.1f} %; se recorren por ventanas "
        "y se guarda el máximo).",
        "",
        "Respaldo falso (FS) significa: de las afirmaciones que el dataset",
        "marca como no apoyadas, cuántas acepta el servicio como apoyadas.",
        "Recall de apoyo significa: de las apoyadas, cuántas acepta. El",
        "intervalo de Wilson (95 %) dice entre qué valores puede estar el FS",
        "real con los pares medidos.",
        "",
        f"FS global: {metrics['global']['fs']:.4f} "
        f"(Wilson [{metrics['global']['wilson_lo']:.4f}, {metrics['global']['wilson_hi']:.4f}], "
        f"n={metrics['global']['n']}).",
        f"Recall de apoyo global: {metrics['global']['recall']:.4f} "
        f"(n apoyadas={metrics['global']['n_supported']}).",
        "",
        "## Por fuente",
        "",
        "| Fuente | Pares | FS | Wilson 95 % | Recall |",
        "|---|---|---|---|---|",
    ]
    for source, entry in metrics["by_source"].items():
        lines.append(
            f"| {source} | {entry['n']} | {entry['fs']:.4f} | "
            f"[{entry['wilson_lo']:.4f}, {entry['wilson_hi']:.4f}] | {entry['recall']:.4f} |"
        )
    lines += [
        "",
        "## Por mitad",
        "",
    ]
    for half in ("selection", "confirmation"):
        entry = metrics["by_half"][half]
        lines.append(
            f"- {half}: FS {entry['fs']:.4f} "
            f"(Wilson [{entry['wilson_lo']:.4f}, {entry['wilson_hi']:.4f}]), "
            f"recall {entry['recall']:.4f}, n={entry['n']}."
        )
    lines += [
        "",
        "## Por ventanas",
        "",
        "Cada cajón agrupa pares por cuántas ventanas abrió su documento.",
        "",
    ]
    for bucket in nli_ext_data.WINDOW_BUCKETS:
        entry = metrics["by_windows"][bucket]
        etiqueta = "ventana" if bucket == "1" else "ventanas"
        lines.append(
            f"- {bucket} {etiqueta}: FS {entry['fs']:.4f}, recall {entry['recall']:.4f}, "
            f"n={entry['n']}."
        )
    lines += [
        "",
        "## Fuentes con FS por encima del 5 %",
        "",
    ]
    if summary["high_fs_sources"]:
        for finding in summary["high_fs_sources"]:
            lines.append(
                f"- {finding['source']}: FS {finding['fs']:.4f} (n={finding['n']}). "
                f"Causa probable: {finding['cause']}."
            )
    else:
        lines.append("Ninguna fuente supera el 5 % de respaldo falso.")
    lines += [
        "",
        "## Aislamiento y contaminación",
        "",
        "Aislamiento: no aplica a esta etapa, que no usa tenants (solo mide",
        "pares documento-afirmación, sin Qdrant ni claves).",
        "",
        "Contaminación (si el modelo vio estos datos al entrenarse): la ficha",
        "pública del NLI mDeBERTa dice que se entrenó con MultiNLI, Fever-NLI,",
        "ANLI, LingNLI y WANLI traducidos, más el `dev` de XNLI. Para",
        "AttributionBench y LLM-AggreFact no consta que los viera (no están",
        "en su lista de datos). Aun así son datos en inglés de otros dominios",
        "y sus cifras se publican aparte de las de español.",
        "",
    ]
    return "\n".join(lines)


def run(
    directory: Path,
    ssh_host: str | None,
    timeout: float = NLI_EXT_TIMEOUT_FALLBACK,
) -> dict[str, Any]:
    """Ejecuta la etapa nli_ext y escribe su log, su JSON y los resultados."""
    log_path = directory / "nli_ext.log"
    json_path = directory / "nli_ext.json"
    rows_path = directory / "nli-ext-rows.json"
    notes: list[str] = []

    def log(message: str) -> None:
        notes.append(message)
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(message + "\n")

    started = time.time()
    result: dict[str, Any] = {"state": "infra_error", "reason": "sin empezar"}
    try:
        if ssh_host is None:
            raise skynet.SkynetError("sin Skynet no hay GPU para la etapa nli_ext")
        payloads, skipped, prepare_notes = prepare()
        for note in prepare_notes:
            log(note)
        collected = run_remote(
            ssh_host, directory.name, log, log_path, directory, time.time() + timeout
        )
        write_json(rows_path, collected)
        groups = collected.get("groups")
        count = len(groups) if isinstance(groups, dict) else 0
        log(f"grupos recogidos: {count}/{len(GROUPS)}")
        state, reason, summary = summarize(payloads, skipped, collected)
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
    "MODEL_VOLUME",
    "NLI_EXT_DATE",
    "NLI_EXT_DONE_PATH",
    "NLI_EXT_ERROR_PATH",
    "NLI_EXT_OUT_DIR",
    "NLI_EXT_PID_PATH",
    "NLI_EXT_TIMEOUT_FALLBACK",
    "POLL_EVERY_SECONDS",
    "PREPARED_PREFIX",
    "TRAVEL_FILES",
    "VRAM_REQUIRED_MIB",
    "VRAM_WAIT_SECONDS",
    "compute_done",
    "compute_error",
    "compute_output_present",
    "compute_pid",
    "copy_code",
    "explain_high_fs",
    "fetch_group",
    "join_rows",
    "prepare",
    "prepared_name",
    "render_report",
    "run",
    "run_remote",
    "summarize",
    "wait_compute",
    "write_results",
]
