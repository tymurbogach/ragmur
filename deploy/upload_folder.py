"""Sube una carpeta de documentos a Ragmur por el proxy de la pantalla.

Uso: uv run python -m deploy.upload_folder CARPETA [--host skynet] [--url URL]

Sube cada PDF, DOCX, TXT o MD cuyo nombre aún no esté en Ragmur, respeta el límite
de peticiones (429) y espera a que todo quede indexado. Usa el mismo camino que el
servidor MCP: túnel SSH y cabecera `X-Ragmur-UI`. La clave sigue en Skynet.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from ragmur_mcp.tunnel import Endpoint, FixedEndpoint, SshTunnel

logger = logging.getLogger("upload_folder")

MIME = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".md": "text/markdown",
}
UI_HEADER = {"X-Ragmur-UI": "1"}
DONE = {"indexed", "failed", "unsupported"}
CONCURRENCY = 4
MAX_TRIES = 30
# Ante un 503 por capacidad, espera el triple de lo pedido: indexar un PDF tarda varios segundos.
BACKOFF = 3.0
POLL_SECONDS = 10.0


class UploadError(Exception):
    """El proxy o Ragmur rechazó una petición que no se puede reintentar."""


@dataclass
class Report:
    """Qué pasó con cada fichero."""

    uploaded: dict[str, str] = field(default_factory=dict)
    duplicates: list[str] = field(default_factory=list)
    rejected: dict[str, str] = field(default_factory=dict)
    failed: dict[str, str] = field(default_factory=dict)


def pending_files(folder: Path, existing: Iterable[str]) -> list[Path]:
    """Ficheros admitidos cuyo nombre no está ya en Ragmur."""
    known = set(existing)
    return sorted(
        path
        for path in folder.rglob("*")
        if path.is_file() and path.suffix.lower() in MIME and path.name not in known
    )


async def send(
    http: httpx.AsyncClient, method: str, url: str, sleep: float = 1.0, **kwargs: Any
) -> httpx.Response:
    """Envía la petición; si Ragmur pide esperar (429, o 503 con `Retry-After`), espera y repite."""
    for _ in range(MAX_TRIES):
        response = await http.request(method, url, headers=UI_HEADER, **kwargs)
        full = response.status_code == 503 and "retry-after" in response.headers
        if response.status_code != 429 and not full:
            return response
        # El 429 trae la espera exacta; el 503 pide 1 s, pero el indexado tarda más.
        wait = float(response.headers.get("retry-after", "5")) * (BACKOFF if full else 1.0)
        await asyncio.sleep(wait * sleep)
    raise UploadError(f"still busy after {MAX_TRIES} tries: {url}")


async def list_documents(http: httpx.AsyncClient, base: str, sleep: float = 1.0) -> list[Any]:
    """Todos los documentos del tenant, página a página."""
    items: list[Any] = []
    params: dict[str, str | int] = {"limit": 100}
    while True:
        response = await send(http, "GET", f"{base}/v1/documents", sleep, params=params)
        if response.status_code != 200:
            raise UploadError(f"listing failed with {response.status_code}")
        page = response.json()
        items.extend(page["items"])
        if page["next_cursor"] is None:
            return items
        params["cursor"] = page["next_cursor"]


async def upload(
    http: httpx.AsyncClient, base: str, path: Path, report: Report, sleep: float = 1.0
) -> None:
    """Sube un fichero y anota el resultado."""
    content = await asyncio.to_thread(path.read_bytes)
    files = {"file": (path.name, content, MIME[path.suffix.lower()])}
    response = await send(http, "POST", f"{base}/v1/documents", sleep, files=files)
    # 202: aceptado. 200: ese fichero ya estaba en Ragmur.
    if response.status_code in (200, 202):
        body = response.json()
        if body.get("duplicate"):
            report.duplicates.append(path.name)
        else:
            report.uploaded[body["document_id"]] = path.name
        return
    try:
        detail = str(response.json().get("detail"))
    except ValueError:
        detail = response.reason_phrase
    report.rejected[path.name] = f"{response.status_code}: {detail}"


async def wait_indexed(
    http: httpx.AsyncClient, base: str, report: Report, sleep: float = 1.0
) -> None:
    """Espera a que cada documento subido termine; anota los que fallan."""
    waiting = set(report.uploaded)
    while waiting:
        documents = {item["id"]: item for item in await list_documents(http, base, sleep)}
        for document_id in list(waiting):
            item = documents.get(document_id)
            if item is None or item["status"] not in DONE:
                continue
            waiting.discard(document_id)
            if item["status"] != "indexed":
                report.failed[report.uploaded[document_id]] = str(
                    item.get("error") or item["status"]
                )
        logger.info("indexing: %d left", len(waiting))
        if waiting:
            await asyncio.sleep(POLL_SECONDS * sleep)


async def run(
    folder: Path,
    endpoint: Endpoint,
    index_wait: float,
    transport: httpx.AsyncBaseTransport | None = None,
    sleep: float = 1.0,
    headers: dict[str, str] | None = None,
) -> Report:
    """Sube lo que falta de la carpeta y espera al indexado.

    `headers` va en cada petición: con `X-API-Key` se habla con `core` directamente,
    sin el proxy de la pantalla (lo usa el examen vivo con el tenant `test`).
    """
    report = Report()
    async with httpx.AsyncClient(timeout=180.0, transport=transport, headers=headers) as http:
        try:
            base = await endpoint.url()
            existing = [item["filename"] for item in await list_documents(http, base, sleep)]
            files = pending_files(folder, existing)
            logger.info("%d files to upload, %d already in Ragmur", len(files), len(existing))
            gate = asyncio.Semaphore(CONCURRENCY)

            async def one(path: Path) -> None:
                async with gate:
                    await upload(http, base, path, report, sleep)
                done = len(report.uploaded) + len(report.duplicates) + len(report.rejected)
                if done % 25 == 0 or done == len(files):
                    logger.info("uploaded %d of %d", done, len(files))

            await asyncio.gather(*(one(path) for path in files))
            try:
                async with asyncio.timeout(index_wait):
                    await wait_indexed(http, base, report, sleep)
            except TimeoutError as exc:
                raise UploadError(f"documents still indexing after {index_wait:.0f} s") from exc
        finally:
            await endpoint.close()
    return report


def main() -> None:
    """Punto de entrada de la línea de órdenes."""
    parser = argparse.ArgumentParser(description="Sube una carpeta de documentos a Ragmur")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--host", default="skynet", help="anfitrión SSH de Ragmur")
    parser.add_argument("--remote-port", type=int, default=8200)
    parser.add_argument("--url", help="URL del proxy ya alcanzable; sin túnel")
    parser.add_argument("--wait", type=float, default=3600.0, help="espera máxima al indexado")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    endpoint: Endpoint = (
        FixedEndpoint(args.url) if args.url else SshTunnel(args.host, args.remote_port, 15.0)
    )
    report = asyncio.run(run(args.folder, endpoint, args.wait))
    sys.stdout.write(
        f"uploaded {len(report.uploaded)}, duplicates {len(report.duplicates)}, "
        f"rejected {len(report.rejected)}, failed {len(report.failed)}\n"
    )
    for name, reason in {**report.rejected, **report.failed}.items():
        sys.stdout.write(f"  {name}: {reason}\n")
    if report.rejected or report.failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
