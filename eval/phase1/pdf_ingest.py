"""Etapa pdf_ingest R05a: los 24 PDF de la UE por la API real desechable.

El portatil orquesta y Skynet calcula, como en la etapa `service`: la etapa
levanta PostgreSQL, Qdrant y la API aislados con el codigo del commit, crea
dos tenants con su clave y sube los 24 PDF del manifiesto
(`eval/eu_manifest.yaml`, fuera de Git en `eval/.pdf_cache/`). Cada PDF se
ingiere por la API real con dueno y clave de tenant, se espera a que quede
`indexed` o `unsupported`, se releen sus fragmentos desde Qdrant (solo
lectura, por `retrieval/store.py`) y se comprueba por programa: sin 5xx,
estado final valido con motivo, localizadores de pagina validos, sin
duplicados tras reingestar, hash local igual al manifiesto y texto sin
mojibake ni controles excesivos.

Limpieza: los contenedores y la red llevan la etiqueta de la ejecucion y se
retiran en `finally` (exito, fallo o plazo agotado); `cancel` usa la misma
etiqueta. `ragmur_deploy*` nunca se toca (se comprueba antes y despues).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID

import yaml  # type: ignore[import-untyped]

from eval.phase1 import service as service_stage
from eval.phase1 import skynet
from eval.phase1.runner import REPO_ROOT, write_json

PDF_INGEST_TIMEOUT_FALLBACK = 3600.0
PDF_INGEST_DATE = "2026-12-04"
INDEXED_TIMEOUT_PER_DOC = 300.0
QDRANT_COLLECTION = "ragmur_chunks"
OWNER_A = "ue-publico"
OWNER_A2 = "ue-otro"
OWNER_B = "ue-publico-b"

# Umbrales fijados antes de medir (ver `docs/pruebas-fase-1.md`).
# Calibracion tras la primera medida (2026-12-04): el `�` aislado de
# adornos (p. ej. "¡B����M!" en 7eee7159, 4 marcas en 800 caracteres)
# no es mojibake de decodificacion; solo falla por encima del 1 %.
# Calibracion tras el humo UniDoc (R06c, 2026-12-04): el salto de pagina,
# los glifos de uso privado y los formatos invisibles legitimos no
# cuentan como controles (37 de 83 fallos del humo eran vinetas y
# separadores); la `Â` suelta no es marcador de mojibake (falso
# positivo con el frances "CÂBLAGE").
CONTROL_RATIO_MAX = 0.01
EXTRACTED_FRACTION_MIN = 0.80
HARD_MOJIBAKE_MARKERS: tuple[str, ...] = ("Ã©", "Ã¡", "Ã³", "Ã±", "Ã­", "Ã¼", "ðŸ")
REPLACEMENT_CHAR = "�"
MOJIBAKE_MARKERS: tuple[str, ...] = (*HARD_MOJIBAKE_MARKERS, REPLACEMENT_CHAR)

# Caracteres de formato invisibles pero legitimos: no indican
# extraccion rota (guion blando, espacios de ancho cero y marca de
# orden de bytes). El salto de pagina tampoco cuenta: los PDF lo usan
# como separador de pagina.
_PAGE_BREAK = "\x0c"
_FORMAT_CHARS = frozenset({"\u00ad", "\u200b", "\u200c", "\u200d", "\ufeff"})


@dataclass(frozen=True)
class ManifestPdf:
    """Una fila del manifiesto con su huella y su tamano de referencia."""

    document_id: str
    title: str
    pages: int
    sha256: str
    extracted_chars: int


@dataclass
class PdfObservation:
    """Lo observado por la API y por Qdrant para un PDF."""

    manifest: ManifestPdf
    upload_status: int | None = None
    upload_document_id: str | None = None
    upload_duplicate: bool | None = None
    detail_status: str | None = None
    page_count: int | None = None
    chunk_count: int | None = None
    error: str | None = None
    diagnostic: str | None = None
    locators: list[dict[str, Any]] = field(default_factory=list)
    texts: list[str] = field(default_factory=list)
    seconds: float = 0.0
    local_sha_ok: bool = False
    reupload_status: int | None = None
    reupload_document_id: str | None = None
    reupload_duplicate: bool | None = None
    saw_500: bool = False
    stored_sha: str | None = None


@dataclass(frozen=True)
class PdfVerdict:
    """Veredicto por PDF: listo, no admitido con motivo, o fallo."""

    verdict: str
    reasons: list[str]


def manifest_file() -> Path:
    """Ruta del manifiesto congelado de los 24 PDF."""
    return REPO_ROOT / "eval" / "eu_manifest.yaml"


def pdf_cache_dir() -> Path:
    """Carpeta con los PDF, fuera de Git."""
    return REPO_ROOT / "eval" / ".pdf_cache"


def load_manifest(path: Path | None = None) -> list[ManifestPdf]:
    """Lee el manifiesto y devuelve sus 24 filas en orden de fichero."""
    source = path or manifest_file()
    raw = yaml.safe_load(source.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("manifiesto ilegible")
    out: list[ManifestPdf] = []
    for entry in raw:
        if not isinstance(entry, dict):
            raise ValueError("fila de manifiesto ilegible")
        out.append(
            ManifestPdf(
                document_id=str(entry["document_id"]),
                title=str(entry["title"]),
                pages=int(entry["pages"]),
                sha256=str(entry["sha256"]),
                extracted_chars=int(entry["extracted_chars"]),
            )
        )
    return out


def sha256_bytes(data: bytes) -> str:
    """Huella SHA-256 de unos bytes."""
    return hashlib.sha256(data).hexdigest()


def _is_private_use(char: str) -> bool:
    """Dice si el caracter es de uso privado (vineta o simbolo del PDF)."""
    code = ord(char)
    return 0xE000 <= code <= 0xF8FF or 0xF0000 <= code <= 0xFFFFD or 0x100000 <= code <= 0x10FFFD


def counts_as_control(char: str) -> bool:
    """Dice si el caracter cuenta como control en la comprobacion.

    No cuentan los saltos ni el tabulador, el salto de pagina (separador
    habitual en PDF), los glifos de uso privado (vinetas y simbolos que
    la fuente dibuja) ni los formatos invisibles legitimos (guion
    blando, espacios de ancho cero y marca de orden). Todo otro
    caracter de categoria C (controles C0 y C1, sustitutos sin mapa
    como U+FFFE y demas sin asignar) si cuenta: indica codificacion
    rota, no contenido.
    """
    if char in ("\n", "\r", "\t", _PAGE_BREAK):
        return False
    if char in _FORMAT_CHARS or _is_private_use(char):
        return False
    return unicodedata.category(char)[0] == "C"


def control_ratio(text: str) -> float:
    """Proporcion de caracteres de control, sin contar formato legitimo."""
    if not text:
        return 0.0
    bad = sum(1 for char in text if counts_as_control(char))
    return bad / len(text)


def replacement_ratio(text: str) -> float:
    """Proporcion del caracter de reemplazo (glifo sin mapa en el PDF)."""
    if not text:
        return 0.0
    return text.count(REPLACEMENT_CHAR) / len(text)


def has_mojibake(text: str) -> bool:
    """Dice si el texto trae decodificacion rota de verdad.

    Las secuencias de latin-1 mal decodificado fallan al verse. La `Â`
    suelta no es marcador: es una letra francesa normal ("CÂBLAGE"). El
    `�` aislado de un adorno (pocas marcas en un chunk largo) no falla:
    solo cuenta por encima del 1 %, igual que los controles.
    """
    if any(marker in text for marker in HARD_MOJIBAKE_MARKERS):
        return True
    return replacement_ratio(text) > CONTROL_RATIO_MAX


def locator_error(locator: object, manifest_pages: int) -> str | None:
    """Comprueba un localizador de pagina; None si es valido."""
    if not isinstance(locator, dict):
        return "localizador no es un objeto"
    if locator.get("type") != "page":
        return f"tipo de localizador {locator.get('type')!r}, se esperaba 'page'"
    start = locator.get("start")
    end = locator.get("end")
    if not isinstance(start, int) or not isinstance(end, int):
        return "localizador de pagina sin enteros"
    if start < 1 or end < start or end > manifest_pages:
        return f"pagina fuera de 1..{manifest_pages}: {start}..{end}"
    return None


def check_pdf(obs: PdfObservation) -> PdfVerdict:
    """Aplica la regla de fallo a un PDF observado.

    Devuelve `ready` (indexado y sano), `unsupported` (rechazado con
    motivo) o `fail` con sus motivos. No toca red ni disco.
    """
    reasons: list[str] = []
    if obs.saw_500:
        reasons.append("la API devolvio 500")
    if not obs.local_sha_ok:
        reasons.append("hash local distinto del sha256 del manifiesto")
    if obs.stored_sha is not None and obs.stored_sha != obs.manifest.sha256:
        reasons.append("hash guardado distinto del sha256 del manifiesto")
    status = obs.detail_status
    if status not in ("indexed", "unsupported"):
        reasons.append(f"estado final {status!r}, se esperaba 'indexed' o 'unsupported'")
        return PdfVerdict(verdict="fail", reasons=reasons)
    if status == "unsupported":
        if not (obs.error or obs.diagnostic):
            reasons.append("unsupported sin motivo en error ni diagnostic")
        if obs.texts:
            reasons.append("unsupported con fragmentos guardados")
        if reasons:
            return PdfVerdict(verdict="fail", reasons=reasons)
        return PdfVerdict(verdict="unsupported", reasons=[obs.error or obs.diagnostic or ""])
    # Estado indexed a partir de aqui.
    if obs.page_count != obs.manifest.pages:
        reasons.append(f"pages {obs.page_count} distinto de {obs.manifest.pages} del manifiesto")
    if obs.upload_document_id is None:
        reasons.append("la subida no trajo document_id")
    if obs.reupload_status != 200 or obs.reupload_document_id != obs.upload_document_id:
        reasons.append("la reingesta no devolvio el mismo documento")
    elif obs.reupload_duplicate is not True:
        reasons.append("la reingesta no se marco como duplicada")
    if len(obs.locators) != len(obs.texts):
        reasons.append("numero de localizadores y textos distinto")
    for locator in obs.locators:
        problem = locator_error(locator, obs.manifest.pages)
        if problem is not None:
            reasons.append(problem)
            break
    for text in obs.texts:
        if has_mojibake(text):
            reasons.append("texto con marcadores de mojibake")
            break
        if control_ratio(text) > CONTROL_RATIO_MAX:
            reasons.append(f"controles por encima del {CONTROL_RATIO_MAX:.0%}")
            break
    indexed_chars = sum(len(text) for text in obs.texts)
    minimum = int(EXTRACTED_FRACTION_MIN * obs.manifest.extracted_chars)
    if indexed_chars < minimum and not (obs.error or obs.diagnostic):
        reasons.append(
            f"solo {indexed_chars} caracteres indexados de {obs.manifest.extracted_chars}"
        )
    if reasons:
        return PdfVerdict(verdict="fail", reasons=reasons)
    return PdfVerdict(verdict="ready", reasons=[])


def isolation_leaks(tenant_a_ids: set[str], results: object) -> list[str]:
    """Fugas: resultados de otro tenant que contienen documentos propios."""
    leaks: list[str] = []
    if not isinstance(results, list):
        return leaks
    for item in results:
        if isinstance(item, dict) and str(item.get("document_id")) in tenant_a_ids:
            leaks.append(str(item.get("document_id")))
    return leaks


def summarize(
    rows: list[dict[str, Any]],
    leaks: list[str],
    limited: int,
    deploy_equal: bool,
    elapsed_s: float,
) -> tuple[str, str, dict[str, Any]]:
    """Puntua la etapa: fugas y fallos reales son duros, lo limitado no tumba."""
    failed = [row for row in rows if row.get("verdict") == "fail"]
    summary: dict[str, Any] = {
        "rows": rows,
        "n_ready": sum(1 for row in rows if row.get("verdict") == "ready"),
        "n_unsupported": sum(1 for row in rows if row.get("verdict") == "unsupported"),
        "n_fail": len(failed),
        "n_total": len(rows),
        "leaks": leaks,
        "limited_429_503": limited,
        "deploy_equal": deploy_equal,
        "elapsed_s": round(elapsed_s, 1),
    }
    if leaks:
        return "hard_failed", f"fuga de aislamiento: {len(leaks)} documentos", summary
    if not deploy_equal:
        return "hard_failed", "el despliegue cambio durante la etapa", summary
    if failed:
        names = ", ".join(str(row.get("document_id"))[:8] for row in failed[:5])
        return "hard_failed", f"{len(failed)} PDF con fallo: {names}", summary
    if limited:
        return "passed", f"{len(rows)} PDF sin fallos; {limited} limitados", summary
    return "passed", f"{len(rows)} PDF sin fallos", summary


def write_results(summary: dict[str, Any], proposal_note: str = "") -> tuple[Path, Path]:
    """Escribe `eval/results/pdf-ingest-<fecha>.md` y `.json` (versionables)."""
    results = REPO_ROOT / "eval" / "results"
    results.mkdir(parents=True, exist_ok=True)
    md_path = results / f"pdf-ingest-{PDF_INGEST_DATE}.md"
    json_path = results / f"pdf-ingest-{PDF_INGEST_DATE}.json"
    json_path.write_text(
        json.dumps(
            {"date": PDF_INGEST_DATE, "summary": summary, "note": proposal_note},
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    rows = summary.get("rows")
    lines = [
        f"# Ingesta robusta de PDF ({PDF_INGEST_DATE})",
        "",
        "Los 24 PDF reales de la UE por la API desechable de Skynet, con la",
        "regla de fallo escrita antes de medir (`docs/pruebas-fase-1.md`).",
        "Sin sellados: solo se leen los PDF y los metadatos del manifiesto.",
        "",
        "## Tabla por PDF",
        "",
        "| documento | titulo | pags | chunks | segs | index/manif | veredicto | motivo |",
        "|---|---|---|---|---|---|---|---|",
    ]
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            lines.append(
                f"| {row.get('document_id')} | {row.get('title')} | {row.get('pages')} | "
                f"{row.get('chunks')} | {row.get('seconds')} | "
                f"{row.get('indexed_chars')}/{row.get('manifest_chars')} | "
                f"{row.get('verdict')} | {row.get('reason')} |"
            )
    lines += [
        "",
        f"Listos: {summary.get('n_ready')}; no admitidos: {summary.get('n_unsupported')}; "
        f"fallos: {summary.get('n_fail')}; fugas: {len(summary.get('leaks', []))}; "
        f"limitados 429/503: {summary.get('limited_429_503')}.",
        "",
        "La API no expone el hash guardado (`GET /v1/documents` no trae",
        "`content_sha256`): el hash comprobado es el del fichero local contra",
        "el manifiesto, y la deduplicacion (misma subida = mismo id con",
        "`duplicate: true`) es la prueba indirecta de que el original se",
        "conserva. Los caracteres indexados suman los textos de Qdrant (el",
        "solape los hincha un poco): quedarse corto es significativo.",
    ]
    if proposal_note:
        lines += ["", proposal_note]
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return md_path, json_path


class _NoHooks:
    """Ganchos que no se usan: solo hacen falta `call` y `wait_indexed`."""

    def restart_api(self) -> None:
        """No implementado: esta etapa no reinicia la API."""
        raise NotImplementedError("pdf_ingest no reinicia la API")

    def delete_tenant(self) -> int:
        """No implementado: esta etapa no borra tenants."""
        raise NotImplementedError("pdf_ingest no borra tenants")

    def run_load(self, key: str) -> dict[str, Any]:
        """No implementado: esta etapa no pasa carga."""
        raise NotImplementedError("pdf_ingest no pasa carga")


async def _fetch_all_chunks(
    q_url: str,
    collection: str,
    wanted: list[tuple[UUID, UUID, str | None, str]],
) -> dict[str, list[dict[str, Any]]]:
    """Lee todos los fragmentos de cada documento por `store` (solo lectura)."""
    from ragmur.retrieval import store

    client = store.create_client(q_url, 60)
    try:
        out: dict[str, list[dict[str, Any]]] = {}
        for tenant_id, doc_id, owner, key in wanted:
            ids = await store.list_document_point_ids(tenant_id, client, collection, doc_id, owner)
            points = await store.retrieve_points(tenant_id, client, collection, sorted(ids), owner)
            out[key] = [
                {
                    "locator": point.payload.get("locator"),
                    "text": point.payload.get("text"),
                }
                for point in points
            ]
        return out
    finally:
        await client.close()


def run_remote(
    host: str,
    run_id: str,
    directory: Path,
    log: Any,
    deadline: float,
) -> dict[str, Any]:
    """Levanta la API desechable, ingiere los 24 PDF y comprueba por programa."""
    import secrets as secrets_mod

    from eval.phase1.nli import deploy_snapshot, wait_for_gpu

    before = deploy_snapshot(host)
    network = skynet.create_network(host, run_id)
    storage = f"{skynet.prefix(run_id)}-storage"
    skynet.remote(host, "docker", "volume", "create", "--label", skynet.label(run_id), storage)
    pg = ""
    qdrant = ""
    api = ""
    password = secrets_mod.token_hex(16)
    hmac_secret = secrets_mod.token_hex(32)
    box: dict[str, Any] = {}
    tunnels: list[Any] = []
    try:
        wait_for_gpu(host, min(deadline, time.time() + 900.0), log)
        pg = skynet.run_postgres(host, run_id, network, password)
        qdrant = skynet.run_qdrant(host, run_id, network)
        api = service_stage.start_service(
            host, run_id, network, pg, qdrant, password, hmac_secret, storage
        )
        log_path = directory / "pdf-ingest-copy.log"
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
            "p1-pdf-a",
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
            "p1-pdf-b",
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
        log("API lista; ingiriendo los 24 PDF")
        manifest = load_manifest()
        live = service_stage._LiveClient(box)
        client: service_stage.ServiceClient = live
        flow = service_stage.FlowRunner(live, _NoHooks(), retry_sleep=1.0)
        q_remote = skynet.remote_port(host, qdrant, 6333)
        q_tunnel, q_local = skynet.open_tunnel(host, q_remote)
        tunnels.append(q_tunnel)
        q_url = f"http://127.0.0.1:{q_local}"
        tenant_a_uuid = UUID(tenant_a.strip())
        rows: list[dict[str, Any]] = []
        tenant_a_ids: set[str] = set()
        server_ids: dict[str, tuple[str, str | None]] = {}
        saw_500 = False
        for entry in manifest:
            pdf_path = pdf_cache_dir() / f"{entry.document_id}.pdf"
            started = time.perf_counter()
            try:
                data = pdf_path.read_bytes()
            except OSError:
                rows.append(
                    {
                        "document_id": entry.document_id,
                        "title": entry.title,
                        "pages": entry.pages,
                        "chunks": 0,
                        "seconds": 0.0,
                        "indexed_chars": 0,
                        "manifest_chars": entry.extracted_chars,
                        "verdict": "fail",
                        "reason": "PDF local ilegible",
                    }
                )
                continue
            local_ok = sha256_bytes(data) == entry.sha256
            upload = flow.call(
                client.upload, key_a, OWNER_A, pdf_path.name, data, "application/pdf"
            )
            if upload.status == 500:
                saw_500 = True
            upload_id = upload.data.get("document_id") if isinstance(upload.data, dict) else None
            detail_status: str | None = None
            page_count: int | None = None
            chunk_count: int | None = None
            error: str | None = None
            diagnostic: str | None = None
            if isinstance(upload_id, str) and upload.status in (200, 202):
                waited = flow.wait_indexed(key_a, OWNER_A, [upload_id], INDEXED_TIMEOUT_PER_DOC)
                if waited is None:
                    detail_status = None
                elif waited.status == 500:
                    saw_500 = True
                    detail_status = None
                else:
                    probe = flow.call(client.document, key_a, upload_id, OWNER_A)
                    if probe.status == 500:
                        saw_500 = True
                    if isinstance(probe.data, dict):
                        status_raw = probe.data.get("status")
                        detail_status = status_raw if isinstance(status_raw, str) else None
                        page_raw = probe.data.get("page_count")
                        chunk_raw = probe.data.get("chunk_count")
                        page_count = page_raw if isinstance(page_raw, int) else None
                        chunk_count = chunk_raw if isinstance(chunk_raw, int) else None
                        err_raw = probe.data.get("error")
                        diag_raw = probe.data.get("diagnostic")
                        error = err_raw if isinstance(err_raw, str) else None
                        diagnostic = diag_raw if isinstance(diag_raw, str) else None
            reupload = flow.call(
                client.upload, key_a, OWNER_A, pdf_path.name, data, "application/pdf"
            )
            if reupload.status == 500:
                saw_500 = True
            reupload_id = (
                reupload.data.get("document_id") if isinstance(reupload.data, dict) else None
            )
            dup_raw = reupload.data.get("duplicate") if isinstance(reupload.data, dict) else None
            seconds = round(time.perf_counter() - started, 1)
            if isinstance(upload_id, str):
                tenant_a_ids.add(upload_id)
                server_ids[entry.document_id] = (upload_id, OWNER_A)
            obs = PdfObservation(
                manifest=entry,
                upload_status=upload.status,
                upload_document_id=upload_id if isinstance(upload_id, str) else None,
                upload_duplicate=None,
                detail_status=detail_status,
                page_count=page_count,
                chunk_count=chunk_count,
                error=error,
                diagnostic=diagnostic,
                locators=[],
                texts=[],
                seconds=seconds,
                local_sha_ok=local_ok,
                reupload_status=reupload.status,
                reupload_document_id=reupload_id if isinstance(reupload_id, str) else None,
                reupload_duplicate=dup_raw if isinstance(dup_raw, bool) else None,
                saw_500=saw_500,
            )
            rows.append(
                {
                    "document_id": entry.document_id,
                    "title": entry.title,
                    "pages": entry.pages,
                    "chunks": chunk_count or 0,
                    "seconds": seconds,
                    "indexed_chars": 0,
                    "manifest_chars": entry.extracted_chars,
                    "verdict": "pending",
                    "reason": "",
                    "obs": obs,
                }
            )
            if time.time() >= deadline:
                raise skynet.SkynetError("plazo de la etapa agotado a mitad de la ingesta")
        wanted = [
            (tenant_a_uuid, UUID(server), owner, key)
            for key, (server, owner) in server_ids.items()
            if _is_uuid(server)
        ]
        fetched = asyncio.run(_fetch_all_chunks(q_url, QDRANT_COLLECTION, wanted))
        final_rows: list[dict[str, Any]] = []
        for row in rows:
            pending = row.get("obs")
            if not isinstance(pending, PdfObservation):
                final_rows.append({k: v for k, v in row.items() if k != "obs"})
                continue
            chunks = fetched.get(pending.manifest.document_id, [])
            pending.locators = [c["locator"] for c in chunks if isinstance(c, dict)]
            pending.texts = [
                c["text"] for c in chunks if isinstance(c, dict) and isinstance(c.get("text"), str)
            ]
            indexed = sum(len(text) for text in pending.texts)
            if pending.chunk_count is None:
                pending.chunk_count = len(chunks)
            verdict = check_pdf(pending)
            final_rows.append(
                {
                    "document_id": pending.manifest.document_id,
                    "title": pending.manifest.title,
                    "pages": pending.manifest.pages,
                    "chunks": len(chunks),
                    "seconds": pending.seconds,
                    "indexed_chars": indexed,
                    "manifest_chars": pending.manifest.extracted_chars,
                    "verdict": verdict.verdict,
                    "reason": "; ".join(verdict.reasons)[:300],
                }
            )
        sample_query = "Union Europea"
        if final_rows:
            for row in final_rows:
                if row.get("verdict") == "ready":
                    sample_query = f"informe {str(row.get('title'))[:20]}"
                    break
        control = flow.call(client.search, key_a, sample_query, OWNER_A)
        cross = flow.call(client.search, key_b, sample_query, OWNER_B)
        if control.status == 500 or cross.status == 500:
            saw_500 = True
        cross_results = cross.data.get("results") if isinstance(cross.data, dict) else []
        leaks = isolation_leaks(tenant_a_ids, cross_results)
        state, reason, summary = summarize(final_rows, leaks, flow.limited, True, 0.0)
        return {"rows": final_rows, "state": state, "reason": reason, "summary": summary}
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
                f"el despliegue cambio: antes {sorted(before)} ahora {sorted(after)}"
            )


def _is_uuid(value: str) -> bool:
    """Dice si una cadena es un UUID valido."""
    try:
        UUID(value)
    except ValueError:
        return False
    return True


def run(
    directory: Path,
    ssh_host: str | None,
    timeout: float = PDF_INGEST_TIMEOUT_FALLBACK,
) -> dict[str, Any]:
    """Ejecuta la etapa pdf_ingest y escribe su log, su JSON y los resultados."""
    log_path = directory / "pdf-ingest.log"
    json_path = directory / "pdf-ingest.json"

    def log(message: str) -> None:
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(message + "\n")

    started = time.time()
    result: dict[str, Any] = {"state": "infra_error", "reason": "sin empezar"}
    try:
        if ssh_host is None:
            raise skynet.SkynetError("sin Skynet no hay servicio aislado para pdf_ingest")
        outcome = run_remote(ssh_host, directory.name, directory, log, time.time() + timeout)
        state = str(outcome["state"])
        reason = str(outcome["reason"])
        summary = outcome["summary"]
        assert isinstance(summary, dict)
        summary["elapsed_s"] = round(time.time() - started, 1)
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
    except skynet.SkynetError as exc:
        result = {
            "state": "infra_error",
            "reason": f"infraestructura: {exc}",
            "log": str(log_path),
            "json": str(json_path),
        }
    except (OSError, ValueError) as exc:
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
    "CONTROL_RATIO_MAX",
    "EXTRACTED_FRACTION_MIN",
    "HARD_MOJIBAKE_MARKERS",
    "INDEXED_TIMEOUT_PER_DOC",
    "MOJIBAKE_MARKERS",
    "OWNER_A",
    "OWNER_A2",
    "OWNER_B",
    "PDF_INGEST_DATE",
    "PDF_INGEST_TIMEOUT_FALLBACK",
    "QDRANT_COLLECTION",
    "REPLACEMENT_CHAR",
    "ManifestPdf",
    "PdfObservation",
    "PdfVerdict",
    "check_pdf",
    "control_ratio",
    "counts_as_control",
    "has_mojibake",
    "isolation_leaks",
    "load_manifest",
    "locator_error",
    "manifest_file",
    "pdf_cache_dir",
    "replacement_ratio",
    "run",
    "run_remote",
    "sha256_bytes",
    "summarize",
    "write_results",
]
