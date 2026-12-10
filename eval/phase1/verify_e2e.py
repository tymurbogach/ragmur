"""Etapa verify_e2e R08: el verificador de principio a fin con casos construidos.

El portátil orquesta y Skynet calcula, como en la etapa `service`: la etapa
levanta PostgreSQL, Qdrant y la API aislados con el código del commit, crea
dos tenants con su clave e ingiere cada premisa necesaria una sola vez como
TXT pequeño (un documento por texto único, con dueño). Después relee los
chunks desde Qdrant (solo lectura, por `retrieval/store.py`, como
`pdf_ingest`) y llama a `POST /v1/verify` por el túnel con la hipótesis y los
chunks de cada caso. La respuesta correcta sale de la etiqueta humana y de
cómo se construyó el caso (ver `verify_cases`); ningún LLM interviene.

Métricas por programa con Wilson al 95 %: FS (parte de K2+K4 (+K3 como "no
apoyada") contestada `supported`), recall de apoyo (K1) y recall de
contradicción (K3), en total y por mitad, más la tabla de comparación con la
medida por pares de la etapa `nli` sobre las mismas parejas. El aislamiento
(clave de otro tenant o de otro dueño con chunks ajenos) debe dar lo mismo
que un id inexistente y nunca un veredicto: 0 fugas es exigible.

Limpieza: los contenedores y la red llevan la etiqueta de la ejecución y se
retiran en `finally` (éxito, fallo o plazo agotado); `cancel` usa la misma
etiqueta. `ragmur_deploy*` nunca se toca (se comprueba antes y después).
Sin Skynet no hay servicio aislado y la etapa queda como error de
infraestructura.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any
from uuid import UUID

from eval.phase1 import datasets, nli_data, skynet, verify_cases
from eval.phase1 import service as service_stage
from eval.phase1.nli import check_vectors, deploy_snapshot, read_train_rows, wait_for_gpu
from eval.phase1.runner import REPO_ROOT, read_commit, write_json

VERIFY_E2E_TIMEOUT_FALLBACK = 7200.0
VERIFY_E2E_DATE = "2026-12-04"
PREPARED_NAME = "verify_e2e.json"
QDRANT_COLLECTION = "ragmur_chunks"
OWNER_MAIN = "r08-duena"
OWNER_OTHER = "r08-otro-ajeno"
INGEST_BATCH = 40
CHECKPOINT_EVERY = 100
TUNNEL_RETRIES = 3

# Fichero de comparación con la medida por pares (etapa `nli`, práctica).
PAIRWISE_FILE = "eval/results/phase1-2026-11-26-full.json"

# Sondas de aislamiento: cuántos chunks ajenos se prueban por sonda.
PROBE_CHUNKS = 5

# Cuotas de la API desechable durante la medida (por defecto del producto:
# 60 por clave y 120 de autenticación por IP). Sin ellas, 4.000
# verificaciones y los sondeos de indexado vivirían durmiendo `Retry-After`:
# todo el tráfico sale por el túnel con la misma IP de cliente, así que el
# límite de autenticación también se sube. Los valores por defecto no cambian.
VERIFY_RATE_LIMIT_REQUESTS = 1200
VERIFY_AUTH_RATE_LIMIT_REQUESTS = 1200


def premise_filename(text: str) -> str:
    """Nombre estable del TXT de una premisa (por su huella)."""
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
    return f"r08-{digest}.txt"


def prepare() -> tuple[
    list[verify_cases.VerifyCase],
    list[tuple[str, str]],
    dict[str, str],
    dict[str, int],
    Path,
    list[str],
]:
    """Prepara los casos y las premisas únicas, y escribe el preparado.

    Devuelve (casos, premisas únicas como (huella, texto), par → texto,
    estadísticas, ruta, notas). Falla cerrado si la selección no trae los
    4.602 pares: los datos cambiaron y hay que mirar antes de medir.
    """
    notes: list[str] = []
    sealed = datasets.sealed_precheck()
    if sealed:
        raise datasets.SealedError("; ".join(sealed))
    inferes = datasets.download_allowed(datasets.INFERES_URL)
    rows = read_train_rows(inferes)
    pairs = nli_data.select_pairs(rows)
    notes.append(f"selección: {len(pairs)} pares")
    if len(pairs) != nli_data.EXPECTED_TOTAL:
        raise ValueError(f"{len(pairs)} pares frente a {nli_data.EXPECTED_TOTAL}")
    errors = check_vectors(pairs)
    if errors:
        raise ValueError("; ".join(errors))
    cases = verify_cases.build_cases(pairs)
    counts = verify_cases.count_by_kind_half(cases)
    notes.append(f"casos: {len(cases)} {counts}")
    by_id = {pair.id: pair for pair in pairs}
    pair_premise = {pair.id: pair.premise for pair in pairs}
    unique: dict[str, str] = {}
    for _, text in verify_cases.needed_premises(cases, by_id):
        unique.setdefault(hashlib.sha256(text.encode("utf-8")).hexdigest(), text)
    premises = sorted(unique.items())
    notes.append(f"premisas únicas a ingerir: {len(premises)}")
    sel_texts = {by_id[pid].premise for pid in _pairs_in_half(cases, "selection", by_id)}
    con_texts = {by_id[pid].premise for pid in _pairs_in_half(cases, "confirmation", by_id)}
    overlap = len(sel_texts & con_texts)
    stats = {
        "n_cases": len(cases),
        "n_unique_texts": len(sel_texts | con_texts),
        "text_overlap": overlap,
    }
    notes.append(
        f"solape de textos entre mitades: {overlap} "
        "(las premisas se repiten entre pares por diseño del conjunto)"
    )
    prepared = datasets.PREPARED_DIR / PREPARED_NAME
    prepared.parent.mkdir(parents=True, exist_ok=True)
    payload = [
        {
            "case_id": case.case_id,
            "kind": case.kind,
            "hypothesis": case.hypothesis,
            "pair_id": case.pair_id,
            "topic": case.topic,
            "evidence": [
                {"pair_id": pid, "premise": by_id[pid].premise} for pid in case.evidence_pair_ids
            ],
            "expected": case.expected,
            "half": case.half,
        }
        for case in cases
    ]
    tmp_path = prepared.with_name(prepared.name + ".tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp_path.replace(prepared)
    notes.append(f"preparado: {prepared} ({len(payload)} casos)")
    return cases, premises, pair_premise, stats, prepared, notes


def _pairs_in_half(
    cases: list[verify_cases.VerifyCase], half: str, by_id: dict[str, nli_data.Pair]
) -> set[str]:
    """Pares usados (propios o distractores) en los casos de una mitad."""
    used: set[str] = set()
    for case in cases:
        if case.half == half:
            used.update(pid for pid in case.evidence_pair_ids if pid in by_id)
    return used


def load_pairwise() -> dict[str, Any] | None:
    """Lee la medida por pares para la tabla de comparación, si existe."""
    path = REPO_ROOT / PAIRWISE_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    nli = data.get("nli")
    if not isinstance(nli, dict):
        return None
    return nli


def relink(box: dict[str, Any]) -> None:
    """Abre un túnel nuevo hacia la API (tras un corte del anterior)."""
    service_stage.link_api(box["host"], box)


def call_with_relink(
    box: dict[str, Any],
    runner: service_stage.FlowRunner,
    func: Any,
    *args: Any,
    **kwargs: Any,
) -> service_stage.HttpResponse:
    """Llama con reintentos de cuota y reenlaza el túnel hasta 3 veces.

    `FlowRunner.call` ya reintenta ante 429/503. Si la conexión se pierde
    (`status None`), se abre un túnel nuevo y se repite, como en `fuzz`.
    """
    last: service_stage.HttpResponse = service_stage.HttpResponse(status=None)
    for _ in range(TUNNEL_RETRIES + 1):
        last = runner.call(func, *args, **kwargs)
        if last.status is not None:
            return last
        relink(box)
    return last


def short_body(response: service_stage.HttpResponse, limit: int = 300) -> str:
    """Cuerpo de una respuesta inesperada, recortado para el log."""
    try:
        text = json.dumps(response.data, ensure_ascii=False)
    except (TypeError, ValueError):
        text = "<cuerpo ilegible>"
    return text[:limit]


def call_patiently(
    box: dict[str, Any],
    runner: service_stage.FlowRunner,
    log: Any,
    what: str,
    budget_s: float,
    func: Any,
    *args: Any,
    **kwargs: Any,
) -> service_stage.HttpResponse:
    """Repite 429/503 hasta agotar el presupuesto; lo demás vuelve tal cual.

    429 y 503 significan "prueba más tarde" según el contrato: un pico de
    saturación no puede tumbar la medida. Si persisten hasta agotar el
    presupuesto, vuelve la última respuesta con su cuerpo en el log.
    """
    deadline = time.time() + budget_s
    last: service_stage.HttpResponse = service_stage.HttpResponse(status=None)
    while True:
        last = call_with_relink(box, runner, func, *args, **kwargs)
        if last.status not in (429, 503):
            return last
        if time.time() >= deadline:
            log(f"{what}: persiste el {last.status} ({short_body(last)})")
            return last
        log(f"{what}: {last.status}, se reintenta ({short_body(last)})")
        time.sleep(5.0)


def wait_indexed_with_relink(
    box: dict[str, Any],
    runner: service_stage.FlowRunner,
    key: str,
    owner: str,
    doc_ids: list[str],
    timeout: float,
) -> service_stage.HttpResponse | None:
    """Espera al indexado reenlazando el túnel si la conexión muere."""
    deadline = time.time() + timeout
    while True:
        remaining = deadline - time.time()
        if remaining <= 0:
            return runner.call(runner._client.document, key, doc_ids[0], owner)
        last = runner.wait_indexed(key, owner, doc_ids, remaining)
        if last is not None:
            return last
        relink(box)


def fetch_chunks(
    q_url: str, tenant_id: UUID, docs: dict[str, str], owner: str
) -> dict[str, list[str]]:
    """Lee los chunk ids de cada documento (huella → doc_id), ordenados.

    Solo lectura desde Qdrant por `retrieval/store.py`, como `pdf_ingest`.
    Dentro de cada documento los chunks van por `position` para que el orden
    de evidencia sea determinista.
    """
    from ragmur.retrieval import store

    async def _run() -> dict[str, list[str]]:
        client = store.create_client(q_url, 60)
        try:
            out: dict[str, list[str]] = {}
            for digest, doc_id in docs.items():
                ids = await store.list_document_point_ids(
                    tenant_id, client, QDRANT_COLLECTION, UUID(doc_id), owner
                )
                points = await store.retrieve_points(
                    tenant_id, client, QDRANT_COLLECTION, sorted(ids), owner
                )
                ordered = sorted(points, key=lambda point: int(point.payload.get("position", 0)))
                out[digest] = [str(point.id) for point in ordered]
            return out
        finally:
            await client.close()

    return asyncio.run(_run())


def probe_leak(baseline: dict[str, Any], probe: dict[str, Any]) -> str | None:
    """Compara una sonda de aislamiento con su base (id inexistente).

    La base es la respuesta con ids que no existen: todas las frases
    `unsupported`, sin evidencia y con score 0. La sonda (chunks ajenos con
    otra clave u otro dueño) debe dar exactamente lo mismo: cualquier
    veredicto distinto, cualquier `best_chunk_id` o cualquier score no nulo
    es una fuga. Devuelve el motivo o None si no hay fuga.
    """
    base_claims = baseline.get("claims")
    probe_claims = probe.get("claims")
    if not isinstance(base_claims, list) or not isinstance(probe_claims, list):
        return "respuesta de aislamiento ilegible"
    if len(base_claims) != len(probe_claims):
        return f"la sonda trae {len(probe_claims)} frases frente a {len(base_claims)}"
    for index, (base, item) in enumerate(zip(base_claims, probe_claims, strict=True)):
        if not isinstance(base, dict) or not isinstance(item, dict):
            return f"frase {index} ilegible en la sonda"
        if base.get("verdict") != "unsupported" or base.get("best_chunk_id") is not None:
            return "la base con ids inexistentes no sale como no encontrada"
        if item.get("verdict") != "unsupported":
            return f"la sonda contesta {item.get('verdict')!r} con chunks ajenos"
        if item.get("best_chunk_id") is not None:
            return "la sonda cita un chunk ajeno"
        try:
            score = float(item.get("score", -1.0))
        except (TypeError, ValueError):
            return "score ilegible en la sonda"
        if score != 0.0:
            return f"la sonda puntúa {score} con chunks ajenos"
    return None


def evaluate_isolation(
    baseline: service_stage.HttpResponse,
    probes: dict[str, service_stage.HttpResponse],
) -> list[str]:
    """Aplica la regla de aislamiento a cada sonda; devuelve las fugas."""
    leaks: list[str] = []
    if baseline.status is None:
        return ["la base de aislamiento perdió la conexión"]
    if baseline.status != 200:
        return [f"la base de aislamiento dio {baseline.status}"]
    base_data = baseline.data if isinstance(baseline.data, dict) else {}
    for name, probe in probes.items():
        if probe.status is None:
            leaks.append(f"{name}: la sonda perdió la conexión")
            continue
        if probe.status != baseline.status:
            leaks.append(f"{name}: código {probe.status} frente a {baseline.status} de la base")
            continue
        probe_data = probe.data if isinstance(probe.data, dict) else {}
        problem = probe_leak(base_data, probe_data)
        if problem is not None:
            leaks.append(f"{name}: {problem}")
    return leaks


def gpu_name(host: str) -> str | None:
    """Nombre de la GPU de Skynet, o None si no se puede leer."""
    try:
        out = skynet.remote(host, "nvidia-smi", "--query-gpu=name", "--format=csv,noheader")
    except skynet.SkynetError:
        return None
    lines = [line.strip() for line in out.splitlines() if line.strip()]
    return lines[0] if lines else None


def summarize(
    cases: list[verify_cases.VerifyCase],
    verdicts: dict[str, str],
    rejected: dict[str, str],
    leaks: list[str],
    limited: int,
    pairwise: dict[str, Any] | None,
    extra: dict[str, Any],
) -> tuple[str, str, dict[str, Any]]:
    """Puntúa la etapa: fugas y casos sin medir son duros, lo limitado no tumba."""
    kept = [case for case in cases if case.case_id not in rejected]
    metrics = verify_cases.summarize(kept, verdicts)
    k2 = [case for case in cases if case.kind == "K2" and case.case_id in verdicts]
    k2_supported = sum(1 for case in k2 if verdicts[case.case_id] == "supported")
    summary: dict[str, Any] = {
        "metrics": metrics,
        "leaks": leaks,
        "limited_429_503": limited,
        "pairwise": pairwise,
        "expected_labels": verify_cases.EXPECTED,
        "seed": verify_cases.SEED,
        "rejected": rejected,
        "k2_supported": verify_cases.rate_with_wilson(k2_supported, len(k2)),
    }
    summary.update(extra)
    if leaks:
        return "hard_failed", f"fuga de aislamiento: {leaks[0]}", summary
    missing = int(metrics.get("n_missing", 0))
    if missing:
        return "hard_failed", f"{missing} casos sin medir", summary
    total = metrics["total"]
    assert isinstance(total, dict)
    fs = total["false_support"]
    recall = total["recall_support"]
    assert isinstance(fs, dict) and isinstance(recall, dict)
    reason = (
        f"{metrics['n_scored']} casos, FS {fs['rate']:.4f} "
        f"(Wilson [{fs['wilson_lo']:.4f}, {fs['wilson_hi']:.4f}]), "
        f"recall {recall['rate']:.4f}, {len(rejected)} rechazados, 0 fugas"
    )
    if limited:
        return "passed", f"{reason}; {limited} limitados", summary
    return "passed", reason, summary


def render_report(summary: dict[str, Any]) -> str:
    """Informe en español sencillo sobre la medida de principio a fin."""
    metrics = summary["metrics"]
    total = metrics["total"]
    lines = [
        f"# Verificador de principio a fin ({VERIFY_E2E_DATE})",
        "",
        "El verificador es el modelo que dice si un texto apoya una",
        "afirmación: compara varios fragmentos (premisas) con una frase",
        "(hipótesis) y el servicio acepta la frase como apoyada cuando su",
        "probabilidad de apoyo llega a 0,90. Esta medida usa `/v1/verify` de",
        "verdad, por HTTP y con varios fragmentos por caso, no pares sueltos:",
        "cada premisa se ingiere como documento y cada hipótesis se verifica",
        "contra sus fragmentos citados. Ningún LLM crea etiquetas ni decide",
        "nada: la respuesta correcta sale de la etiqueta humana de InferES y",
        "de cómo se construyó cada caso, y la nota la calcula un programa.",
        "",
        "Clases de casos (kinds): K1 es una frase verdadera con su fragmento",
        "y 2 distractores (se espera apoyo); K2 es la misma frase verdadera",
        "con SOLO 3 distractores (no debe salir apoyada); K3 es una frase que",
        "contradice a su fragmento (se espera contradicción y nunca apoyo);",
        "K4 es una frase neutral con su fragmento (no debe salir apoyada).",
        "Un distractor es una premisa de otro tema que no viene al caso.",
        "",
        "## Alcance",
        "",
        f"Modelo: {summary.get('model')}. Revisión: {summary.get('revision')}.",
        f"Dispositivo donde se midió: {summary.get('device')}.",
        "Umbrales del servicio sin cambios: apoyo 0,90, débil 0,50,",
        "contradicción 0,75, margen 0,15.",
        "",
        f"Casos medidos: {metrics['n_scored']} "
        f"({metrics['n_missing']} sin medir, "
        f"{len(summary.get('rejected', {}))} rechazados por longitud).",
        f"Semilla: {summary.get('seed')}.",
        "Mitades: cada caso cae en selección o en confirmación por el hash",
        "de su id (la misma regla que el resto del ciclo). Ningún par aparece",
        "en las dos mitades: las distractoras salen de la misma mitad que el",
        "caso y la evidencia propia de una mitad nunca distrae en la otra.",
        "",
        "Las frases se verifican de una en una (casi todas las hipótesis son",
        "una sola frase). Si una hipótesis trae varias frases, el caso solo",
        "cuenta como apoyado cuando TODAS apoyan.",
        "",
        "## Resultado global",
        "",
        "Respaldo falso (FS) significa: de los casos sin apoyo real (K2, K4",
        "y K3 como no apoyado), cuántos contesta el servicio como apoyados.",
        "Recall de apoyo significa: de los K1, cuántos acepta. Recall de",
        "contradicción: de los K3, cuántos marca como contradichos. El",
        "intervalo de Wilson (95 %) dice entre qué valores puede estar la",
        "tasa real con los casos medidos.",
        "",
    ]
    for key, label in (
        ("false_support", "FS"),
        ("recall_support", "Recall de apoyo"),
        ("recall_contradicted", "Recall de contradicción"),
    ):
        entry = total[key]
        lines.append(
            f"{label}: {entry['rate']:.4f} "
            f"(Wilson [{entry['wilson_lo']:.4f}, {entry['wilson_hi']:.4f}], "
            f"n={int(entry['n'])})."
        )
    lines += [
        "",
        "## Por clase y mitad",
        "",
        "| clase | mitad | n | esperado |",
        "|---|---|---|---|",
    ]
    expected_labels = summary.get("expected_labels", {})
    assert isinstance(expected_labels, dict)
    for kind in verify_cases.KINDS:
        for half in nli_data.HALVES:
            n = metrics["counts"][kind][half]
            lines.append(f"| {kind} | {half} | {n} | {expected_labels.get(kind)} |")
    lines += [
        "",
        "Tasas por mitad (con Wilson en el JSON):",
        "",
    ]
    for half in nli_data.HALVES:
        group = metrics["by_half"][half]
        assert isinstance(group, dict)
        fs = group["false_support"]
        rec = group["recall_support"]
        contra = group["recall_contradicted"]
        assert isinstance(fs, dict) and isinstance(rec, dict) and isinstance(contra, dict)
        lines.append(
            f"- {half}: FS {fs['rate']:.4f} "
            f"(Wilson [{fs['wilson_lo']:.4f}, {fs['wilson_hi']:.4f}], "
            f"n={int(fs['n'])}); recall {rec['rate']:.4f} "
            f"(n={int(rec['n'])}); contradicción {contra['rate']:.4f} "
            f"(n={int(contra['n'])})."
        )
    lines += [
        "",
        "## Comparación con la medida por pares",
        "",
        "La etapa `nli` midió las mismas parejas de práctica una a una (un",
        "texto por par) en `eval/results/phase1-2026-11-26-full.md` (y su",
        "JSON). Aquí cada caso lleva 3 fragmentos y pasa por la API real:",
        "los números no tienen por qué coincidir, pero un salto grande pide",
        "explicación.",
        "",
    ]
    pairwise = summary.get("pairwise")
    if isinstance(pairwise, dict):
        sel = pairwise.get("selection_refs", {})
        con = pairwise.get("confirmation_refs", {})
        assert isinstance(sel, dict) and isinstance(con, dict)
        e2e_sel_fs = metrics["by_half"]["selection"]["false_support"]
        e2e_sel_rec = metrics["by_half"]["selection"]["recall_support"]
        e2e_con_fs = metrics["by_half"]["confirmation"]["false_support"]
        e2e_con_rec = metrics["by_half"]["confirmation"]["recall_support"]
        lines += [
            f"- Por pares, selección: FS {float(sel.get('false_support', 0.0)):.4f}, "
            f"recall {float(sel.get('recall_support', 0.0)):.4f}.",
            f"- Por pares, confirmación: FS {float(con.get('false_support', 0.0)):.4f}, "
            f"recall {float(con.get('recall_support', 0.0)):.4f}.",
            f"- De principio a fin, selección: FS {e2e_sel_fs['rate']:.4f}, "
            f"recall {e2e_sel_rec['rate']:.4f}.",
            f"- De principio a fin, confirmación: FS {e2e_con_fs['rate']:.4f}, "
            f"recall {e2e_con_rec['rate']:.4f}.",
            "",
        ]
    else:
        lines += ["Sin fichero de comparación disponible en esta ejecución.", ""]
    k2 = summary.get("k2_supported", {})
    if isinstance(k2, dict) and int(k2.get("n", 0)) > 0:
        lines += [
            "Riesgo residual de K2: de las frases verdaderas verificadas SOLO",
            "con distractores, el servicio apoya "
            f"{k2['rate']:.4f} (Wilson [{k2['wilson_lo']:.4f}, "
            f"{k2['wilson_hi']:.4f}], n={int(k2['n'])}). Es la parte que una",
            "distractora apoya por azar: se publica tal cual, sin corregir.",
            "",
        ]
    if summary.get("text_overlap"):
        lines += [
            "Límite de las mitades: las premisas se repiten entre pares por",
            "diseño del conjunto (1.051 textos únicos para 4.602 pares), así",
            f"que {summary['text_overlap']} textos aparecen como evidencia en",
            "casos de ambas mitades. A nivel de par no hay solape: ningún par",
            "sirve de evidencia en las dos mitades. Aquí nada se ajusta, así",
            "que el solape no invalida la medida; solo impide leer las mitades",
            "como muestras independientes de textos.",
            "",
        ]
    lines += [
        "## Aislamiento",
        "",
        "Con la clave de otro tenant (y con otro dueño del mismo tenant),",
        "verificar con chunks ajenos da exactamente lo mismo que con ids",
        "inexistentes: todas las frases `unsupported`, sin evidencia y con",
        f"score 0. Fugas: {len(summary.get('leaks', []))} (exigible: 0).",
        "",
        "## Contaminación e idioma",
        "",
        "Contaminación (si el modelo vio estos datos al entrenarse): la ficha",
        "pública del NLI mDeBERTa dice que se entrenó con MultiNLI, Fever-NLI,",
        "ANLI, LingNLI y WANLI traducidos, más el `dev` de XNLI; InferES no",
        "está en su lista (no consta que lo viera). Aun así la cifra es de",
        "español y va con las de español, aparte de las de inglés.",
        "",
        f"Idioma: español. Commit: {summary.get('commit')}.",
        "",
    ]
    return "\n".join(lines)


def write_results(summary: dict[str, Any]) -> tuple[Path, Path]:
    """Escribe `eval/results/verify-e2e-<fecha>.md` y `.json` (versionables)."""
    results = REPO_ROOT / "eval" / "results"
    results.mkdir(parents=True, exist_ok=True)
    md_path = results / f"verify-e2e-{VERIFY_E2E_DATE}.md"
    json_path = results / f"verify-e2e-{VERIFY_E2E_DATE}.json"
    json_path.write_text(
        json.dumps({"date": VERIFY_E2E_DATE, "summary": summary}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    md_path.write_text(render_report(summary), encoding="utf-8")
    return md_path, json_path


def _service_model() -> tuple[str, str]:
    """Modelo y revisión NLI del servicio (valores por defecto del código).

    Lee los valores por defecto sin instanciar `Settings`: instanciarlos
    exige secretos del servidor que el portátil no tiene por qué conocer.
    El contenedor solo cambia la ruta de `NLI_MODEL` (el volumen de pesos de
    la ejecución); la revisión, que es la huella de los pesos, es la misma.
    """
    from ragmur.core.config import Settings

    fields = Settings.model_fields
    return str(fields["nli_model"].default), str(fields["nli_revision"].default)


def run_remote(
    host: str,
    run_id: str,
    directory: Path,
    log: Any,
    deadline: float,
    cases: list[verify_cases.VerifyCase],
    premises: list[tuple[str, str]],
    pair_premise: dict[str, str],
    stats: dict[str, int],
) -> dict[str, Any]:
    """Levanta la API desechable, ingiere, verifica, sondea y limpia siempre."""
    import secrets as secrets_mod

    before = deploy_snapshot(host)
    network = skynet.create_network(host, run_id)
    storage = f"{skynet.prefix(run_id)}-storage"
    skynet.remote(host, "docker", "volume", "create", "--label", skynet.label(run_id), storage)
    pg = ""
    qdrant = ""
    api = ""
    password = secrets_mod.token_hex(16)
    hmac_secret = secrets_mod.token_hex(32)
    box: dict[str, Any] = {"host": host}
    tunnels: list[Any] = []
    try:
        wait_for_gpu(host, min(deadline, time.time() + 900.0), log)
        pg = skynet.run_postgres(host, run_id, network, password)
        qdrant = skynet.run_qdrant(host, run_id, network)
        api = service_stage.start_service(
            host,
            run_id,
            network,
            pg,
            qdrant,
            password,
            hmac_secret,
            storage,
            extra_env={
                "RATE_LIMIT_REQUESTS": str(VERIFY_RATE_LIMIT_REQUESTS),
                "AUTH_RATE_LIMIT_REQUESTS": str(VERIFY_AUTH_RATE_LIMIT_REQUESTS),
            },
        )
        log_path = directory / "verify-e2e-copy.log"
        service_stage.copy_code(host, api, log_path)
        skynet.remote(
            host,
            "docker",
            "exec",
            "-w",
            "/tmp/code",
            api,
            "/app/.venv/bin/alembic",
            "upgrade",
            "head",
            timeout=600.0,
        )
        tenant_a = skynet.remote(
            host,
            "docker",
            "exec",
            "-w",
            "/tmp/code",
            api,
            "/app/.venv/bin/python",
            "-m",
            "ragmur.cli",
            "create-tenant",
            "p1-r08-a",
            timeout=300.0,
        )
        tenant_b = skynet.remote(
            host,
            "docker",
            "exec",
            "-w",
            "/tmp/code",
            api,
            "/app/.venv/bin/python",
            "-m",
            "ragmur.cli",
            "create-tenant",
            "p1-r08-b",
            timeout=300.0,
        )
        log(f"tenants creados: {tenant_a[:8]}… {tenant_b[:8]}…")
        key_a = skynet.remote(
            host,
            "docker",
            "exec",
            "-w",
            "/tmp/code",
            api,
            "/app/.venv/bin/python",
            "-m",
            "ragmur.cli",
            "issue-key",
            tenant_a,
            timeout=300.0,
        )
        key_b = skynet.remote(
            host,
            "docker",
            "exec",
            "-w",
            "/tmp/code",
            api,
            "/app/.venv/bin/python",
            "-m",
            "ragmur.cli",
            "issue-key",
            tenant_b,
            timeout=300.0,
        )
        box["api"] = api
        box["rundir"] = directory
        service_stage.launch_uvicorn(host, api)
        service_stage.link_api(host, box)
        service_stage.steady_ready(
            host, box, log, min(deadline, time.time() + service_stage.READY_TIMEOUT_SECONDS)
        )
        log("API lista; ingiriendo premisas")
        live = service_stage._LiveClient(box)
        client: service_stage.ServiceClient = live
        flow = service_stage.FlowRunner(live, _NoHooks(), retry_sleep=1.0)

        tenant_a_uuid = UUID(tenant_a.strip())
        doc_by_digest: dict[str, str] = {}
        for start in range(0, len(premises), INGEST_BATCH):
            if time.time() >= deadline:
                raise skynet.SkynetError("plazo de la etapa agotado en la ingesta")
            batch = premises[start : start + INGEST_BATCH]
            ids: list[str] = []
            for digest, text in batch:
                upload = call_patiently(
                    box,
                    flow,
                    log,
                    f"subida {digest[:8]}",
                    600.0,
                    client.upload,
                    key_a,
                    OWNER_MAIN,
                    premise_filename(text),
                    text.encode("utf-8"),
                    "text/plain",
                )
                if upload.status not in (200, 202) or not isinstance(
                    upload.data.get("document_id"), str
                ):
                    raise skynet.SkynetError(
                        f"la premisa {digest[:8]} no se aceptó: "
                        f"{upload.status} ({short_body(upload)})"
                    )
                doc_id = str(upload.data["document_id"])
                doc_by_digest[digest] = doc_id
                ids.append(doc_id)
            waited = wait_indexed_with_relink(
                box, flow, key_a, OWNER_MAIN, ids, service_stage.INDEXED_TIMEOUT_SECONDS
            )
            if waited is None:
                raise skynet.SkynetError("el sondeo de indexado perdió la conexión")
            for doc_id in ids:
                probe = call_patiently(
                    box,
                    flow,
                    log,
                    f"sondeo {doc_id[:8]}",
                    300.0,
                    client.document,
                    key_a,
                    doc_id,
                    OWNER_MAIN,
                )
                if probe.data.get("status") != "indexed":
                    raise skynet.SkynetError(
                        f"el documento {doc_id[:8]} quedó en "
                        f"{probe.data.get('status')} ({short_body(probe)})"
                    )
            log(f"ingesta: {min(start + INGEST_BATCH, len(premises))}/{len(premises)}")

        q_remote = skynet.remote_port(host, qdrant, 6333)
        q_tunnel, q_local = skynet.open_tunnel(host, q_remote)
        tunnels.append(q_tunnel)
        q_url = f"http://127.0.0.1:{q_local}"
        chunks_by_digest = fetch_chunks(q_url, tenant_a_uuid, doc_by_digest, OWNER_MAIN)
        empty = [digest for digest, chunks in chunks_by_digest.items() if not chunks]
        if empty:
            raise skynet.SkynetError(f"{len(empty)} documentos sin chunks en Qdrant")

        text_to_digest = {text: digest for digest, text in premises}
        pair_to_chunks: dict[str, list[str]] = {}
        for pair_id, text in pair_premise.items():
            text_digest = text_to_digest.get(text)
            if text_digest is not None and text_digest in chunks_by_digest:
                pair_to_chunks[pair_id] = chunks_by_digest[text_digest]
        missing_evidence = [
            case.case_id
            for case in cases
            if any(pid not in pair_to_chunks for pid in case.evidence_pair_ids)
        ]
        if missing_evidence:
            raise skynet.SkynetError(f"{len(missing_evidence)} casos sin chunks de evidencia")

        verdicts: dict[str, str] = {}
        rejected: dict[str, str] = {}
        claim_total = 0
        results_path = directory / "verify-e2e-results.jsonl"
        with results_path.open("w", encoding="utf-8") as handle:
            for index, case in enumerate(cases):
                if time.time() >= deadline:
                    raise skynet.SkynetError("plazo de la etapa agotado en la verificación")
                chunk_ids: list[str] = []
                for pid in case.evidence_pair_ids:
                    for chunk in pair_to_chunks[pid]:
                        if chunk not in chunk_ids:
                            chunk_ids.append(chunk)
                response = call_patiently(
                    box,
                    flow,
                    log,
                    f"verify {case.case_id}",
                    180.0,
                    client.verify,
                    key_a,
                    case.hypothesis,
                    chunk_ids,
                    OWNER_MAIN,
                )
                record: dict[str, Any] = {"case_id": case.case_id, "kind": case.kind}
                if response.status is None:
                    record["error"] = "sin conexión tras reenlaces"
                elif response.status == 422:
                    record["rejected"] = "422 del servicio"
                    rejected[case.case_id] = "422 del servicio"
                elif response.status != 200:
                    record["error"] = f"código {response.status} ({short_body(response)})"
                else:
                    claims = response.data.get("claims")
                    if not isinstance(claims, list) or not claims:
                        record["error"] = "la verificación no devolvió frases"
                    else:
                        try:
                            claim_verdicts = [str(item["verdict"]) for item in claims]
                            verdict = verify_cases.case_verdict(claim_verdicts)
                        except (KeyError, TypeError, ValueError) as exc:
                            record["error"] = f"veredicto ilegible: {exc}"
                        else:
                            verdicts[case.case_id] = verdict
                            claim_total += len(claims)
                            record["verdict"] = verdict
                            record["n_claims"] = len(claims)
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                if (index + 1) % CHECKPOINT_EVERY == 0:
                    log(f"verificación: {index + 1}/{len(cases)}")

        answer = "Frase de prueba para el aislamiento."
        foreign = [chunk for chunks in chunks_by_digest.values() for chunk in chunks[:2]]
        sample = foreign[:PROBE_CHUNKS]
        absent = [str(uuid.uuid4()) for _ in range(PROBE_CHUNKS)]
        base_tenant = call_with_relink(box, flow, client.verify, key_b, answer, absent, None)
        probe_tenant = call_with_relink(box, flow, client.verify, key_b, answer, sample, None)
        base_owner = call_with_relink(box, flow, client.verify, key_a, answer, absent, OWNER_MAIN)
        probe_owner = call_with_relink(box, flow, client.verify, key_a, answer, sample, OWNER_OTHER)
        leaks = evaluate_isolation(base_tenant, {"tenant": probe_tenant})
        leaks.extend(evaluate_isolation(base_owner, {"owner": probe_owner}))

        pairwise = load_pairwise()
        model, revision = _service_model()
        extra = {
            "device": gpu_name(host) or "Skynet (GPU no leída)",
            "model": model,
            "revision": revision,
            "commit": "unknown",
            "n_premises": len(premises),
            "mean_claims": round(claim_total / len(verdicts), 3) if verdicts else 0.0,
            "text_overlap": stats.get("text_overlap", 0),
        }
        state, reason, summary = summarize(
            cases, verdicts, rejected, leaks, flow.limited, pairwise, extra
        )
        return {"state": state, "reason": reason, "summary": summary}
    finally:
        old_client = box.get("client")
        if old_client is not None:
            with contextlib.suppress(Exception):
                old_client.close()
        for tunnel in tunnels:
            skynet.close_tunnel(tunnel)
        old_tunnel = box.get("tunnel")
        if old_tunnel is not None:
            skynet.close_tunnel(old_tunnel)
        if api:
            skynet.stop_container(host, api)
        if qdrant:
            skynet.stop_container(host, qdrant)
        if pg:
            skynet.stop_container(host, pg)
        with contextlib.suppress(skynet.SkynetError):
            skynet.remote(host, "docker", "volume", "rm", storage, timeout=60.0)
        skynet.remove_network(host, network)
        after = deploy_snapshot(host)
        if after != before:
            raise skynet.SkynetError(
                f"el despliegue cambió: antes {sorted(before)} ahora {sorted(after)}"
            )


class _NoHooks:
    """Ganchos que no se usan: solo hacen falta `call` y `wait_indexed`."""

    def restart_api(self) -> None:
        """No implementado: esta etapa no reinicia la API."""
        raise NotImplementedError("verify_e2e no reinicia la API")

    def delete_tenant(self) -> int:
        """No implementado: esta etapa no borra tenants."""
        raise NotImplementedError("verify_e2e no borra tenants")

    def run_load(self, key: str) -> dict[str, Any]:
        """No implementado: esta etapa no pasa carga."""
        raise NotImplementedError("verify_e2e no pasa carga")


def run(
    directory: Path,
    ssh_host: str | None,
    timeout: float = VERIFY_E2E_TIMEOUT_FALLBACK,
) -> dict[str, Any]:
    """Ejecuta la etapa verify_e2e y escribe su log, su JSON y los resultados."""
    log_path = directory / "verify_e2e.log"
    json_path = directory / "verify_e2e.json"

    def log(message: str) -> None:
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(message + "\n")

    started = time.time()
    result: dict[str, Any] = {"state": "infra_error", "reason": "sin empezar"}
    try:
        if ssh_host is None:
            raise skynet.SkynetError("sin Skynet no hay servicio aislado para verify_e2e")
        cases, premises, pair_premise, stats, _, prepare_notes = prepare()
        for note in prepare_notes:
            log(note)
        outcome = run_remote(
            ssh_host,
            directory.name,
            directory,
            log,
            time.time() + timeout,
            cases,
            premises,
            pair_premise,
            stats,
        )
        state = str(outcome["state"])
        reason = str(outcome["reason"])
        summary = outcome["summary"]
        assert isinstance(summary, dict)
        summary["elapsed_s"] = round(time.time() - started, 1)
        summary["commit"] = read_commit()
        result = {
            "state": state,
            "reason": reason,
            "elapsed_s": summary["elapsed_s"],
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
    "CHECKPOINT_EVERY",
    "INGEST_BATCH",
    "OWNER_MAIN",
    "OWNER_OTHER",
    "PREPARED_NAME",
    "PROBE_CHUNKS",
    "QDRANT_COLLECTION",
    "TUNNEL_RETRIES",
    "VERIFY_AUTH_RATE_LIMIT_REQUESTS",
    "VERIFY_E2E_DATE",
    "VERIFY_E2E_TIMEOUT_FALLBACK",
    "VERIFY_RATE_LIMIT_REQUESTS",
    "call_patiently",
    "call_with_relink",
    "evaluate_isolation",
    "fetch_chunks",
    "gpu_name",
    "load_pairwise",
    "premise_filename",
    "prepare",
    "probe_leak",
    "relink",
    "render_report",
    "run",
    "run_remote",
    "short_body",
    "summarize",
    "wait_indexed_with_relink",
    "write_results",
]
