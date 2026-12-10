"""Etapas C01: estática (puerta compartida) y suite completa en Skynet.

La etapa estática replica la primera llamada de la puerta compartida y nunca
invoca a Docker. La etapa suite levanta PostgreSQL y Qdrant desechables,
aplica migraciones, ejecuta los 382 tests y limpia siempre, en éxito, fallo
y cancelación.
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from eval.phase1 import skynet
from eval.phase1.runner import REPO_ROOT, STAGE_TIMEOUTS, write_json

NLI_TIMEOUT_FALLBACK = 5400.0
NLI_EXT_TIMEOUT_FALLBACK = 10800.0
LOAD_TIMEOUT_FALLBACK = 5400.0
SEARCH_MIRACL_TIMEOUT_FALLBACK = 14400.0
SEARCH_MLDR_TIMEOUT_FALLBACK = 10800.0
SEARCH_UNIDOC_TIMEOUT_FALLBACK = 10800.0
SEARCH_RAGBENCH_TIMEOUT_FALLBACK = 7000.0
SEARCH_TIMEOUT_FALLBACK = 10800.0
SERVICE_TIMEOUT_FALLBACK = 10800.0
PILOT_TIMEOUT_FALLBACK = 5400.0
PDF_INGEST_TIMEOUT_FALLBACK = 3600.0
VERIFY_E2E_TIMEOUT_FALLBACK = 7200.0
RESILIENCE_TIMEOUT_FALLBACK = 5400.0

EXPECTED_PASSED_MIN = 376
EXPECTED_SKIPPED = 0

# Ningún defecto conocido queda en xfail estricto. D1 salió al filtrar en la
# petición, D7 al aprobar el margen, D5 al ajustar las continuaciones a
# fronteras de palabra, D2, D3 y D4 al arreglar los extractores y D6 al
# arreglar el divisor de frases (U02). Un xfail nuevo debe registrarse aquí.
KNOWN_XFAIL: frozenset[str] = frozenset()
# Los 6 saltos registrados el 2026-11-22: dependen del entorno (modelos reales
# o proveedor vivo ausentes, caché de tokenizer opcional). Un salto fuera de
# esta lista es un cambio de comportamiento y falla; que falte uno porque el
# entorno lo permite (p. ej. la caché presente) no es un fallo.
KNOWN_SKIPPABLE = frozenset(
    {
        "tests.eval.phase1.test_explainer_live::test_explicador_real_con_paquete_pequeno",
        "services.answer.tests.llm.test_provider_live::test_live_completion_returns_text_and_usage",
        "services.core.tests.verification.test_real_nli::test_real_nli_supports_contradicts_and_marks_unknown",
        "services.core.tests.verification.test_real_nli::test_real_nli_coreference_without_mitigation",
        "services.core.tests.verification.test_nli::test_long_hypothesis_with_cached_tokenizer",
        "services.core.tests.retrieval.test_benchmark_cpu::test_search_p95_with_real_cpu_models",
        "services.core.tests.retrieval.test_real_models::"
        "test_real_models_find_semantic_and_rare_terms_with_isolation",
    }
)


def static_command() -> list[str]:
    """Orden de la puerta compartida (llamada 1). Sin Docker por diseño."""
    return [
        "bash",
        "-c",
        "uv run ruff check . && uv run ruff format --check . && uv run mypy"
        " && uv run python -m eval.check_nli_leak"
        " && uv run python -m eval.external.leak_check --fast",
    ]


def static_env() -> dict[str, str]:
    """Entorno de la etapa estática: Docker local prohibido."""
    env = dict(os.environ)
    env["DOCKER_HOST"] = "unix:///nonexistent"
    return env


def run_static(directory: Path, timeout: float = STAGE_TIMEOUTS["static"]) -> dict[str, Any]:
    """Ejecuta ruff, formato, mypy y el control anti-fuga NLI."""
    log_path = directory / "static.log"
    json_path = directory / "static.json"
    started = time.time()
    try:
        with log_path.open("wb") as handle:
            completed = subprocess.run(
                static_command(),
                cwd=REPO_ROOT,
                env=static_env(),
                stdin=subprocess.DEVNULL,
                stdout=handle,
                stderr=subprocess.STDOUT,
                timeout=timeout,
            )
    except subprocess.TimeoutExpired:
        result: dict[str, Any] = {
            "state": "infra_error",
            "reason": f"plazo de etapa agotado ({timeout:g} s)",
            "log": str(log_path),
            "json": str(json_path),
        }
        write_json(json_path, result)
        return result
    except OSError as exc:
        result = {
            "state": "infra_error",
            "reason": f"no se pudo lanzar la etapa: {exc}",
            "log": str(log_path),
            "json": str(json_path),
        }
        write_json(json_path, result)
        return result
    state = "passed" if completed.returncode == 0 else "hard_failed"
    result = {
        "state": state,
        "exit": completed.returncode,
        "elapsed_s": round(time.time() - started, 1),
        "log": str(log_path),
        "json": str(json_path),
    }
    write_json(json_path, result)
    return result


def ingest_command(out: Path) -> list[str]:
    """Orden de la etapa ingest: 100.000 documentos con semilla fija."""
    return [
        "uv",
        "run",
        "python",
        "-m",
        "eval.phase1.ingest",
        "--out",
        str(out),
    ]


def ingest_env() -> dict[str, str]:
    """Entorno de la etapa ingest: solo cómputo local, sin Docker."""
    env = dict(os.environ)
    env["DOCKER_HOST"] = "unix:///nonexistent"
    env["HF_HUB_OFFLINE"] = "1"
    return env


def map_ingest_summary(summary: dict[str, Any]) -> tuple[str, str]:
    """Traduce el resumen de ingest a estado: fallos reales son duros.

    Un fallo real (pérdida de texto, span o dueño erróneo, cuelgue o
    excepción no controlada) sale como ``hard_failed`` con su semilla.
    Medir el fallo no bloquea la etapa: el resumen queda escrito.
    """
    issues = summary.get("issues")
    if not isinstance(issues, list):
        return "infra_error", "resumen de ingest ilegible"
    if issues:
        seed = summary.get("seed")
        return "hard_failed", f"{len(issues)} fallos reales con semilla {seed}"
    return "passed", (
        f"{summary.get('docs', 0)} documentos, {summary.get('chunks', 0)} chunks sin fallos"
    )


def run_ingest(
    directory: Path,
    timeout: float = STAGE_TIMEOUTS["ingest"],
) -> dict[str, Any]:
    """Ejecuta la etapa ingest en el portátil y publica sus fallos reales."""
    log_path = directory / "ingest.log"
    json_path = directory / "ingest.json"
    out_dir = directory / "ingest"
    started = time.time()
    try:
        with log_path.open("wb") as handle:
            completed = subprocess.run(
                ingest_command(out_dir),
                cwd=REPO_ROOT,
                env=ingest_env(),
                stdin=subprocess.DEVNULL,
                stdout=handle,
                stderr=subprocess.STDOUT,
                timeout=timeout,
            )
    except subprocess.TimeoutExpired:
        result: dict[str, Any] = {
            "state": "infra_error",
            "reason": f"plazo de etapa agotado ({timeout:g} s)",
            "log": str(log_path),
            "json": str(json_path),
        }
        write_json(json_path, result)
        return result
    except OSError as exc:
        result = {
            "state": "infra_error",
            "reason": f"no se pudo lanzar la etapa: {exc}",
            "log": str(log_path),
            "json": str(json_path),
        }
        write_json(json_path, result)
        return result
    summary_path = out_dir / "summary.json"
    try:
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        result = {
            "state": "infra_error",
            "reason": f"sin resumen de ingest: {exc}",
            "exit": completed.returncode,
            "log": str(log_path),
            "json": str(json_path),
        }
        write_json(json_path, result)
        return result
    if not isinstance(summary, dict):
        result = {
            "state": "infra_error",
            "reason": "resumen de ingest ilegible",
            "exit": completed.returncode,
            "log": str(log_path),
            "json": str(json_path),
        }
        write_json(json_path, result)
        return result
    state, reason = map_ingest_summary(summary)
    if completed.returncode not in (0, 1):
        state, reason = "infra_error", f"la etapa salió con {completed.returncode}"
    elif completed.returncode == 1 and state == "passed":
        state, reason = "infra_error", "salida 1 sin fallos en el resumen"
    elif completed.returncode == 0 and state != "passed":
        state, reason = "infra_error", "salida 0 con fallos en el resumen"
    result = {
        "state": state,
        "reason": reason,
        "exit": completed.returncode,
        "elapsed_s": round(time.time() - started, 1),
        "summary": summary,
        "log": str(log_path),
        "json": str(json_path),
    }
    write_json(json_path, result)
    return result


def _qdrant_ready(url: str, deadline: float) -> bool:
    """Espera al /healthz de Qdrant a través del túnel."""
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/healthz", timeout=5) as response:
                if response.status == 200:
                    return True
        except OSError:
            time.sleep(1.0)
    return False


def suite_env(pg_url: str, q_url: str, hmac_secret: str, host: str | None) -> dict[str, str]:
    """Entorno de la suite: servicios desechables y Docker local prohibido."""
    env = dict(os.environ)
    env["DOCKER_HOST"] = "unix:///nonexistent"
    env["HF_HUB_OFFLINE"] = "1"
    env["API_KEY_HMAC_SECRET"] = hmac_secret
    env["DATABASE_URL"] = pg_url
    env["QDRANT_URL"] = q_url
    if host:
        env["RAGMUR_TEST_SSH_HOST"] = host
    else:
        env.pop("RAGMUR_TEST_SSH_HOST", None)
    return env


def parse_junit(path: Path) -> dict[str, Any]:
    """Lee el resumen de pytest (pasados, fallos, errores, saltos e ids)."""
    root = ElementTree.parse(str(path)).getroot()
    suites = root.findall("testsuite") or ([root] if root.tag == "testsuite" else [])
    tests = failures = errors = skipped = 0
    skipped_ids: list[str] = []
    for suite in suites:
        tests += int(float(suite.get("tests", 0)))
        failures += int(float(suite.get("failures", 0)))
        errors += int(float(suite.get("errors", 0)))
        skipped += int(float(suite.get("skipped", 0)))
        for case in suite.iter("testcase"):
            if case.find("skipped") is not None:
                name = f"{case.get('classname', '')}::{case.get('name', '')}"
                skipped_ids.append(name)
    failed = failures + errors
    return {
        "tests": tests,
        "passed": tests - failed - skipped,
        "failed": failed,
        "skipped": skipped,
        "skipped_ids": sorted(skipped_ids),
    }


def _unknown_skips(skipped_ids: object) -> list[str]:
    """Saltos fuera de las listas registradas (formato con puntos o con barras)."""
    if not isinstance(skipped_ids, list):
        return ["<lista de saltos ilegible>"]
    known = KNOWN_SKIPPABLE | KNOWN_XFAIL
    unknown: list[str] = []
    for raw in skipped_ids:
        if not isinstance(raw, str):
            unknown.append(str(raw))
            continue
        if raw in known:
            continue
        normalized = raw.replace("/", ".")
        if normalized not in known and not any(
            normalized.endswith(item) or item.endswith(normalized) for item in known
        ):
            unknown.append(raw)
    return unknown


def suite_acceptance(counts: dict[str, Any]) -> tuple[str, str]:
    """Aplica el criterio C01: 0 fallos, al menos 376 pasados y sin saltos nuevos.

    Devuelve (estado, motivo). Es fallo duro, no de calidad: un desvío indica
    que el instrumento cambió, no que la calidad bajó.
    """
    failed = int(counts.get("failed", -1))
    passed = int(counts.get("passed", -1))
    if failed != 0:
        return "hard_failed", f"hay {failed} fallos"
    if passed < EXPECTED_PASSED_MIN:
        return "hard_failed", f"solo {passed} pasados, se esperan {EXPECTED_PASSED_MIN}"
    unknown = _unknown_skips(counts.get("skipped_ids"))
    if unknown:
        return "hard_failed", f"salto nuevo: {', '.join(unknown)}"
    skipped = int(counts.get("skipped", -1))
    return "passed", f"0 fallos, {passed} pasados y {skipped} saltos conocidos"


def run_suite(
    directory: Path,
    ssh_host: str | None,
    note_tunnels: Callable[[list[int]], None] | None = None,
    timeout: float = STAGE_TIMEOUTS["suite"],
) -> dict[str, Any]:
    """Ejecuta la suite completa contra servicios desechables y limpia siempre."""
    log_path = directory / "suite.log"
    json_path = directory / "suite.json"
    junit_path = directory / "suite-junit.xml"
    run_id = directory.name
    deadline = time.time() + timeout
    tunnels: list[Any] = []
    network = ""
    pg_name = ""
    q_name = ""
    password = secrets.token_hex(16)
    hmac_secret = secrets.token_hex(32)
    result: dict[str, Any] = {"state": "infra_error", "reason": "sin empezar"}
    try:
        network = skynet.create_network(ssh_host, run_id)
        pg_name = skynet.run_postgres(ssh_host, run_id, network, password)
        q_name = skynet.run_qdrant(ssh_host, run_id, network)
        pg_remote = skynet.remote_port(ssh_host, pg_name, 5432)
        q_remote = skynet.remote_port(ssh_host, q_name, 6333)
        if ssh_host is None:
            pg_local, q_local = pg_remote, q_remote
        else:
            pg_tunnel, pg_local = skynet.open_tunnel(ssh_host, pg_remote)
            tunnels.append(pg_tunnel)
            q_tunnel, q_local = skynet.open_tunnel(ssh_host, q_remote)
            tunnels.append(q_tunnel)
        if note_tunnels is not None:
            note_tunnels([int(p.pid) for p in tunnels if p.pid is not None])
        pg_url = f"postgresql+asyncpg://ragmur:{password}@127.0.0.1:{pg_local}/ragmur_test"
        q_url = f"http://127.0.0.1:{q_local}"
        skynet.wait_tcp(pg_local, deadline, "PostgreSQL desechable")
        if not _qdrant_ready(q_url, min(deadline, time.time() + 180.0)):
            raise skynet.SkynetError("Qdrant desechable no respondió a /health")
        env = suite_env(pg_url, q_url, hmac_secret, ssh_host)
        remaining = deadline - time.time()
        with log_path.open("ab") as handle:
            handle.write(f"run_id={run_id} ssh_host={ssh_host or 'local'}\n".encode())
            handle.flush()
            migration = subprocess.run(
                ["uv", "run", "alembic", "-c", "services/core/alembic.ini", "upgrade", "head"],
                cwd=REPO_ROOT,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=handle,
                stderr=subprocess.STDOUT,
                timeout=max(1.0, min(600.0, remaining)),
            )
            if migration.returncode != 0:
                raise skynet.SkynetError("la migración falló, ver suite.log")
            remaining = deadline - time.time()
            pytest_proc = subprocess.run(
                ["uv", "run", "pytest", "-q", f"--junitxml={junit_path}"],
                cwd=REPO_ROOT,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=handle,
                stderr=subprocess.STDOUT,
                timeout=max(1.0, remaining),
            )
        if not junit_path.exists():
            raise skynet.SkynetError(f"pytest salió con {pytest_proc.returncode} sin junit")
        counts = parse_junit(junit_path)
        state, reason = suite_acceptance(counts)
        result = {
            "state": state,
            "reason": reason,
            "exit": pytest_proc.returncode,
            "counts": counts,
            "elapsed_s": round(time.time() - (deadline - timeout), 1),
            "log": str(log_path),
            "json": str(json_path),
            "junit": str(junit_path),
        }
    except subprocess.TimeoutExpired:
        result = {
            "state": "infra_error",
            "reason": f"plazo de etapa agotado ({timeout:g} s)",
            "log": str(log_path),
            "json": str(json_path),
        }
    except (skynet.SkynetError, OSError, ElementTree.ParseError) as exc:
        result = {
            "state": "infra_error",
            "reason": f"infraestructura: {exc}",
            "log": str(log_path),
            "json": str(json_path),
        }
    finally:
        for proc in tunnels:
            skynet.close_tunnel(proc)
        if q_name:
            skynet.stop_container(ssh_host, q_name)
        if pg_name:
            skynet.stop_container(ssh_host, pg_name)
        if network:
            skynet.remove_network(ssh_host, network)
    result.setdefault("log", str(log_path))
    result.setdefault("json", str(json_path))
    write_json(json_path, result)
    return result


__all__ = [
    "EXPECTED_PASSED_MIN",
    "EXPECTED_SKIPPED",
    "KNOWN_SKIPPABLE",
    "KNOWN_XFAIL",
    "NLI_EXT_TIMEOUT_FALLBACK",
    "NLI_TIMEOUT_FALLBACK",
    "PDF_INGEST_TIMEOUT_FALLBACK",
    "PILOT_TIMEOUT_FALLBACK",
    "RESILIENCE_TIMEOUT_FALLBACK",
    "ingest_command",
    "ingest_env",
    "map_ingest_summary",
    "parse_junit",
    "run_fuzz",
    "run_ingest",
    "run_load",
    "run_nli",
    "run_nli_ext",
    "run_pdf_ingest",
    "run_pilot",
    "run_resilience",
    "run_search",
    "run_search_miracl",
    "run_search_mldr",
    "run_search_ragbench",
    "run_search_unidoc",
    "run_service",
    "run_static",
    "run_suite",
    "run_verify_e2e",
    "static_command",
    "static_env",
    "suite_acceptance",
    "suite_env",
]


def run_fuzz(
    directory: Path,
    ssh_host: str | None,
    timeout: float = STAGE_TIMEOUTS["fuzz"],
) -> dict[str, Any]:
    """Ejecuta la etapa fuzz R02: Schemathesis contra la API real desechable."""
    from eval.phase1 import fuzz as fuzz_stage

    return fuzz_stage.run(directory, ssh_host, timeout)


def run_search(
    directory: Path,
    ssh_host: str | None,
    timeout: float = SEARCH_TIMEOUT_FALLBACK,
) -> dict[str, Any]:
    """Ejecuta la etapa search C04: busqueda y aislamiento con miles de preguntas en GPU."""
    from eval.phase1 import search as search_stage

    return search_stage.run(directory, ssh_host, timeout)


def run_search_miracl(
    directory: Path,
    ssh_host: str | None,
    timeout: float = SEARCH_MIRACL_TIMEOUT_FALLBACK,
) -> dict[str, Any]:
    """Ejecuta la etapa search_miracl R03: búsqueda sobre MIRACL-es `dev`."""
    from eval.phase1 import search_ext as search_ext_stage

    return search_ext_stage.run(directory, ssh_host, timeout)


def run_search_mldr(
    directory: Path,
    ssh_host: str | None,
    timeout: float = SEARCH_MLDR_TIMEOUT_FALLBACK,
) -> dict[str, Any]:
    """Ejecuta la etapa search_mldr R04: búsqueda por documento sobre MLDR-es."""
    from eval.phase1 import search_mldr as search_mldr_stage

    return search_mldr_stage.run(directory, ssh_host, timeout)


def run_search_ragbench(
    directory: Path,
    ssh_host: str | None,
    timeout: float = SEARCH_RAGBENCH_TIMEOUT_FALLBACK,
) -> dict[str, Any]:
    """Ejecuta la etapa search_ragbench M04: búsqueda de texto en inglés (Open RAGBench)."""
    from eval.phase1 import search_ragbench as search_ragbench_stage

    return search_ragbench_stage.run(directory, ssh_host, timeout)


def run_search_unidoc(
    directory: Path,
    ssh_host: str | None,
    timeout: float = SEARCH_UNIDOC_TIMEOUT_FALLBACK,
) -> dict[str, Any]:
    """Ejecuta la etapa search_unidoc R05b+R06: PDF de UniDoc-Bench."""
    from eval.phase1 import search_unidoc as search_unidoc_stage

    return search_unidoc_stage.run(directory, ssh_host, timeout)


def run_service(
    directory: Path,
    ssh_host: str | None,
    timeout: float = SERVICE_TIMEOUT_FALLBACK,
) -> dict[str, Any]:
    """Ejecuta la etapa service C05: la API real de principio a fin y bajo carga."""
    from eval.phase1 import service as service_stage

    return service_stage.run(directory, ssh_host, timeout)


def run_nli(
    directory: Path,
    ssh_host: str | None,
    timeout: float = NLI_TIMEOUT_FALLBACK,
) -> dict[str, Any]:
    """Ejecuta la etapa nli C03: verificador con miles de frases en GPU."""
    from eval.phase1 import nli as nli_stage

    return nli_stage.run(directory, ssh_host, timeout)


def run_nli_ext(
    directory: Path,
    ssh_host: str | None,
    timeout: float = NLI_EXT_TIMEOUT_FALLBACK,
) -> dict[str, Any]:
    """Ejecuta la etapa nli_ext R07: verificador frente a conjuntos externos."""
    from eval.phase1 import nli_ext as nli_ext_stage

    return nli_ext_stage.run(directory, ssh_host, timeout)


def run_pilot(
    directory: Path,
    ssh_host: str | None,
    timeout: float = PILOT_TIMEOUT_FALLBACK,
) -> dict[str, Any]:
    """Ejecuta la etapa pilot R00c: mide el coste de los exámenes largos."""
    from eval.phase1 import pilot as pilot_stage

    return pilot_stage.run(directory, ssh_host, timeout)


def run_pdf_ingest(
    directory: Path,
    ssh_host: str | None,
    timeout: float = PDF_INGEST_TIMEOUT_FALLBACK,
) -> dict[str, Any]:
    """Ejecuta la etapa pdf_ingest R05a: los 24 PDF por la API desechable."""
    from eval.phase1 import pdf_ingest as pdf_ingest_stage

    return pdf_ingest_stage.run(directory, ssh_host, timeout)


def run_verify_e2e(
    directory: Path,
    ssh_host: str | None,
    timeout: float = VERIFY_E2E_TIMEOUT_FALLBACK,
) -> dict[str, Any]:
    """Ejecuta la etapa verify_e2e R08: el verificador de principio a fin."""
    from eval.phase1 import verify_e2e as verify_e2e_stage

    return verify_e2e_stage.run(directory, ssh_host, timeout)


def run_load(
    directory: Path,
    ssh_host: str | None,
    timeout: float = LOAD_TIMEOUT_FALLBACK,
) -> dict[str, Any]:
    """Ejecuta la etapa load R09b: carga con Locust y concurrencia."""
    from eval.phase1 import load as load_stage

    return load_stage.run(directory, ssh_host, timeout)


def run_resilience(
    directory: Path,
    ssh_host: str | None,
    timeout: float = RESILIENCE_TIMEOUT_FALLBACK,
) -> dict[str, Any]:
    """Ejecuta la etapa resilience R09a: cortes y coherencia."""
    from eval.phase1 import resilience as resilience_stage

    return resilience_stage.run(directory, ssh_host, timeout)
