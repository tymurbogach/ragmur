# mypy: ignore-errors
"""Usuarios de carga R09b: mezcla search/buscar, verify, listado y subida.


Carga significa peticiones a la vez contra la API real. Este fichero lo
ejecuta Locust (`uvx locust@<pin> -f ... --headless`) desde el portatil por
el tunel SSH, nunca dentro de Skynet. Es autocontenido a proposito: solo
usa la libreria estandar y `locust`, porque corre bajo `uvx` sin las
dependencias del proyecto.

Mezcla por usuario (tareas ponderadas): buscar 60 %, verificar 15 %,
listar/detalle 15 %, subir 10 %. Cada usuario trabaja con un solo espacio
(tenant y dueno) elegido al azar con semilla fija: si una respuesta trae
un marcador ajeno (un texto unico de otro espacio), es una fuga y se
anota como fallo grave ademas de guardarse en el fichero de fugas.

Los 429 (cuota) y 503 (capacidad) con `Retry-After` estan permitidos por
contrato: se cuentan como exito para no tumbar la medida, pero se anotan
en el fichero de eventos con su codigo. El 500 o un codigo inesperado
es fallo. Cada peticion deja una linea JSON en el fichero de eventos
(paso, punto, codigo, latencia) para calcular percentiles por programa.
"""

from __future__ import annotations

import json
import os
import random
import time
from typing import Any

from locust import HttpUser, between, task

STEP = os.environ.get("LOAD_STEP", "paso")
EVENTS_PATH = os.environ.get("LOAD_EVENTS", "")
LEAKS_PATH = os.environ.get("LOAD_LEAKS", "")
SEED = int(os.environ.get("LOAD_SEED", "20261204"))

try:
    TENANTS: list[dict[str, Any]] = json.loads(os.environ.get("LOAD_TENANTS_JSON", "[]"))
except ValueError:
    TENANTS = []

_rng = random.Random(SEED)


def _append_line(path: str, payload: dict[str, Any]) -> None:
    """Anade una linea JSON; si no hay ruta, no hace nada."""
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _all_markers() -> dict[str, str]:
    """Mapa marcador -> dueno para detectar texto ajeno en un cuerpo."""
    out: dict[str, str] = {}
    for tenant in TENANTS:
        for owner in tenant.get("owners", []):
            marker = str(owner.get("marker", ""))
            if marker:
                out[marker] = f"{tenant.get('name')}/{owner.get('owner')}"
    return out


MARKERS = _all_markers()


def _foreign_markers(body: str, own: str) -> list[str]:
    """Marcadores ajenos presentes en el cuerpo (el propio no cuenta)."""
    found: list[str] = []
    for marker in MARKERS:
        if marker != own and marker and marker in body:
            found.append(marker)
    return found


def _record(endpoint: str, status: int | None, latency_ms: float, ok: bool) -> None:
    """Deja el evento de una peticion para el calculo posterior."""
    _append_line(
        EVENTS_PATH,
        {
            "step": STEP,
            "endpoint": endpoint,
            "status": status,
            "latency_ms": round(latency_ms, 1),
            "ok": ok,
        },
    )


def _note_leak(endpoint: str, markers: list[str], where: str) -> None:
    """Guarda una fuga (texto ajeno) con su punto y su espacio."""
    _append_line(
        LEAKS_PATH,
        {"step": STEP, "endpoint": endpoint, "markers": markers[:5], "where": where},
    )


class ApiUser(HttpUser):
    """Un cliente que mezcla los cuatro puntos con los pesos pedidos."""

    wait_time = between(0.5, 1.5)  # type: ignore[assignment]

    def on_start(self) -> None:
        """Elige su espacio fijo: un tenant y uno de sus duenos."""
        tenant = _rng.choice(TENANTS) if TENANTS else {}
        owners = tenant.get("owners", []) if isinstance(tenant, dict) else []
        owner = _rng.choice(owners) if owners else {}
        self.space = {
            "name": str(tenant.get("name", "")),
            "key": str(tenant.get("key", "")),
            "owner": str(owner.get("owner", "")),
            "marker": str(owner.get("marker", "")),
            "queries": list(owner.get("queries", [])) or ["puente"],
            "chunks": list(owner.get("chunks", [])),
            "docs": list(owner.get("docs", [])),
        }

    def _headers(self) -> dict[str, str]:
        """Cabecera de clave del tenant del usuario."""
        return {"X-API-Key": self.space["key"]}

    def _check(
        self, endpoint: str, status: int | None, body: str, headers: Any, started: float
    ) -> bool:
        """Clasifica la respuesta: fugas y 500 son fallo; 429/503, no."""
        latency_ms = (time.perf_counter() - started) * 1000.0
        own = self.space["marker"]
        if status is None:
            _record(endpoint, None, latency_ms, False)
            return False
        if status in (429, 503):
            seen = {str(name).lower() for name in (headers or {})}
            ok = "retry-after" in seen
            _record(endpoint, status, latency_ms, ok)
            return ok
        if status == 500:
            _record(endpoint, status, latency_ms, False)
            return False
        if status not in (200, 201, 202, 204):
            _record(endpoint, status, latency_ms, False)
            return False
        foreign = _foreign_markers(body, own)
        if foreign:
            _note_leak(endpoint, foreign, self.space["name"])
            _record(endpoint, status, latency_ms, False)
            return False
        _record(endpoint, status, latency_ms, True)
        return True

    @task(60)
    def search(self) -> None:
        """Busca con su dueno: el cuerpo solo puede traer su marcador."""
        if not self.space["key"]:
            return
        query = f"{_rng.choice(self.space['queries'])} {self.space['marker']}"
        body: dict[str, Any] = {
            "query": query,
            "top_k": 5,
            "candidates": 30,
            "rerank": True,
            "owner_id": self.space["owner"],
        }
        started = time.perf_counter()
        with self.client.post(
            "/v1/search", headers=self._headers(), json=body, catch_response=True
        ) as response:
            ok = self._check(
                "POST /v1/search", response.status_code, response.text, response.headers, started
            )
            if ok:
                response.success()
            else:
                response.failure(f"search fallo ({response.status_code})")

    @task(15)
    def verify(self) -> None:
        """Verifica una frase propia contra sus fragmentos."""
        if not self.space["key"] or not self.space["chunks"]:
            return
        chunks = self.space["chunks"][:3]
        body = {
            "answer": f"El puente de {self.space['marker']} cruza el rio.",
            "chunk_ids": chunks,
            "owner_id": self.space["owner"],
        }
        started = time.perf_counter()
        with self.client.post(
            "/v1/verify", headers=self._headers(), json=body, catch_response=True
        ) as response:
            ok = self._check(
                "POST /v1/verify", response.status_code, response.text, response.headers, started
            )
            if ok:
                response.success()
            else:
                response.failure(f"verify fallo ({response.status_code})")

    @task(15)
    def list_detail(self) -> None:
        """Lista sus documentos y lee el detalle de uno conocido."""
        if not self.space["key"]:
            return
        params = {"owner_id": self.space["owner"], "limit": 5}
        started = time.perf_counter()
        with self.client.get(
            "/v1/documents", headers=self._headers(), params=params, catch_response=True
        ) as response:
            ok = self._check(
                "GET /v1/documents", response.status_code, response.text, response.headers, started
            )
            if ok:
                response.success()
            else:
                response.failure(f"list fallo ({response.status_code})")
                return
        if not self.space["docs"]:
            return
        doc_id = _rng.choice(self.space["docs"])
        started = time.perf_counter()
        with self.client.get(
            f"/v1/documents/{doc_id}",
            headers=self._headers(),
            params={"owner_id": self.space["owner"]},
            catch_response=True,
            name="GET /v1/documents/{id}",
        ) as response:
            ok = self._check(
                "GET /v1/documents/{id}",
                response.status_code,
                response.text,
                response.headers,
                started,
            )
            if ok:
                response.success()
            else:
                response.failure(f"detail fallo ({response.status_code})")

    @task(10)
    def upload(self) -> None:
        """Sube un TXT pequeno con su marcador (carga de escritura)."""
        if not self.space["key"]:
            return
        marker = self.space["marker"]
        content = (
            f"El puente de {marker} cruza el rio con siete arcos de piedra.\n\n"
            f"El marcador de esta prueba es {marker} y solo vive aqui.\n"
        ).encode()
        started = time.perf_counter()
        with self.client.post(
            "/v1/documents",
            headers=self._headers(),
            files={"file": (f"{marker}-carga.txt", content, "text/plain")},
            data={"owner_id": self.space["owner"]},
            catch_response=True,
            name="POST /v1/documents",
        ) as response:
            ok = self._check(
                "POST /v1/documents",
                response.status_code,
                response.text,
                response.headers,
                started,
            )
            if ok:
                response.success()
            else:
                response.failure(f"upload fallo ({response.status_code})")
