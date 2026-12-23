"""Subida de carpetas contra un Ragmur falso en memoria, sin red ni Skynet."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from deploy import upload_folder
from ragmur_mcp.tunnel import FixedEndpoint


class FakeRagmur:
    """Proxy falso: un 429 y un 503 al principio, un duplicado (200), un fallo y páginas de 2."""

    def __init__(self, existing: list[str]) -> None:
        self.documents: dict[str, dict[str, object]] = {
            f"old-{n}": {"id": f"old-{n}", "filename": name, "status": "indexed", "error": None}
            for n, name in enumerate(existing)
        }
        self.limited_once = False
        self.full_once = False
        self.polls = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Ragmur-UI"] == "1"
        if request.method == "POST":
            if not self.limited_once:
                self.limited_once = True
                return httpx.Response(429, headers={"retry-after": "1"}, json={})
            if not self.full_once:
                self.full_once = True
                return httpx.Response(503, headers={"retry-after": "1"}, json={})
            name = request.content.split(b'filename="')[1].split(b'"')[0].decode()
            if name == "copia.md":
                body = {"document_id": "old-0", "status": "indexed", "duplicate": True}
                return httpx.Response(200, json=body)
            if name == "roto.pdf":
                return httpx.Response(415, json={"detail": "Unsupported file"})
            document_id = f"new-{len(self.documents)}"
            status = "failed" if name == "malo.txt" else "pending"
            error = "boom" if status == "failed" else None
            self.documents[document_id] = {
                "id": document_id,
                "filename": name,
                "status": status,
                "error": error,
            }
            return httpx.Response(202, json={"document_id": document_id, "status": "pending"})
        return self._list(request)

    def _list(self, request: httpx.Request) -> httpx.Response:
        self.polls += 1
        if self.polls > 3:
            for item in self.documents.values():
                if item["status"] == "pending":
                    item["status"] = "indexed"
        items = list(self.documents.values())
        start = int(request.url.params.get("cursor", "0"))
        page = items[start : start + 2]
        cursor = str(start + 2) if start + 2 < len(items) else None
        return httpx.Response(200, json={"items": page, "next_cursor": cursor})


def make_folder(tmp_path: Path) -> Path:
    folder = tmp_path / "corpus"
    (folder / "sub").mkdir(parents=True)
    for name in ("ya.md", "nuevo.md", "copia.md", "malo.txt", "foto.png"):
        (folder / name).write_text("texto", encoding="utf-8")
    (folder / "sub" / "roto.pdf").write_bytes(b"%PDF-1.4")
    return folder


def test_pending_files_skips_known_names_and_unsupported_types(tmp_path: Path) -> None:
    names = [path.name for path in upload_folder.pending_files(make_folder(tmp_path), ["ya.md"])]
    assert names == ["copia.md", "malo.txt", "nuevo.md", "roto.pdf"]


async def test_run_uploads_retries_429_and_reports_each_outcome(tmp_path: Path) -> None:
    fake = FakeRagmur(existing=["ya.md", "otro.pdf", "más.md"])
    report = await upload_folder.run(
        make_folder(tmp_path),
        FixedEndpoint("http://127.0.0.1:8200"),
        index_wait=60,
        transport=httpx.MockTransport(fake),
        sleep=0,
    )

    assert sorted(report.uploaded.values()) == ["malo.txt", "nuevo.md"]
    assert report.duplicates == ["copia.md"]
    assert report.rejected == {"roto.pdf": "415: Unsupported file"}
    assert report.failed == {"malo.txt": "boom"}
    assert fake.limited_once and fake.full_once


async def test_busy_that_never_ends_is_an_error(tmp_path: Path) -> None:
    def always_busy(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(always_busy)) as http:
        with pytest.raises(upload_folder.UploadError, match="still busy"):
            await upload_folder.send(http, "GET", "http://x/v1/documents", sleep=0)


async def test_filenames_keep_accents(tmp_path: Path) -> None:
    seen: list[str] = []

    def record(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            seen.append(request.content.split(b'filename="')[1].split(b'"')[0].decode())
            body = {"document_id": "d", "status": "indexed", "duplicate": True}
            return httpx.Response(200, json=body)
        return httpx.Response(200, json={"items": [], "next_cursor": None})

    folder = tmp_path / "f"
    folder.mkdir()
    (folder / "Ley de prevención.md").write_text("x", encoding="utf-8")

    await upload_folder.run(folder, FixedEndpoint("http://h"), 5, httpx.MockTransport(record), 0)

    assert seen == ["Ley de prevención.md"]
