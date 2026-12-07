"""Errores de subida sin PostgreSQL real: dependencias fingidas.

Los defectos los encontró el fuzz R02: un cuerpo multipart roto devolvía 400
(código fuera del contrato) porque FastAPI lo convierte al resolver `file`,
y un NUL en `owner_id` o en el nombre del fichero llegaba al driver y salía
como 503. El servicio debe responder 422 con el código estable, como el
resto de entradas inválidas.
"""

from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from ragmur.api import deps, schemas
from ragmur.main import create_app


class _SesionesNulas:
    """Sesiones que nunca deben usarse: el 422 sale antes de la base."""

    def __call__(self) -> "_SesionesNulas":
        return self

    async def __aenter__(self) -> "_SesionesNulas":
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def scalar(self, *args: object, **kwargs: object) -> object:
        """Falla alto si la ruta toca la base con un NUL."""
        raise AssertionError("no debe tocar la base con un NUL")


def _app_sin_base() -> FastAPI:
    """App con tenant y recursos fingidos (el 422 sale antes de usarlos)."""
    from types import SimpleNamespace

    app = create_app()
    app.dependency_overrides[deps.get_current_tenant] = lambda: UUID(int=1)
    app.dependency_overrides[deps.get_resources] = lambda: SimpleNamespace(
        sessions=_SesionesNulas()
    )
    return app


async def test_multiparche_roto_devuelve_422() -> None:
    """Un multipart que no se puede analizar es 422, no 400."""
    app = _app_sin_base()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/v1/documents",
            headers={"Content-Type": "multipart/form-data; boundary=zzz"},
            content=b"esto no es multipart",
        )
    assert response.status_code == 422
    assert response.json() == {"code": "invalid_request", "detail": "Invalid request"}


async def test_dueno_con_nul_devuelve_422() -> None:
    """Un NUL en `owner_id` es 422, no un 503 del driver."""
    app = _app_sin_base()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        listado = await client.get("/v1/documents", params={"owner_id": "a\x00b"})
        assert listado.status_code == 422
        assert listado.json() == {"code": "http_422", "detail": "Invalid owner_id"}
        detalle = await client.get(f"/v1/documents/{UUID(int=2)}", params={"owner_id": "a\x00b"})
        assert detalle.status_code == 422
        assert detalle.json() == {"code": "http_422", "detail": "Invalid owner_id"}
    with pytest.raises(Exception, match="owner_id"):
        schemas.SearchRequest(query="hola", owner_id="a\x00b")
    with pytest.raises(Exception, match="owner_id"):
        schemas.VerifyRequest(answer="hola.", chunk_ids=[UUID(int=3)], owner_id="a\x00b")


async def test_nombre_con_nul_devuelve_422() -> None:
    """Un NUL en el nombre del fichero es 422, no un 503 del driver."""
    app = _app_sin_base()
    cuerpo = (
        b"--zzz\r\n"
        b'Content-Disposition: form-data; name="file"; filename="a\x00b.txt"\r\n'
        b"Content-Type: text/plain\r\n\r\n"
        b"hola\r\n"
        b"--zzz--\r\n"
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/v1/documents",
            headers={"Content-Type": "multipart/form-data; boundary=zzz"},
            content=cuerpo,
        )
    assert response.status_code == 422
    assert response.json() == {"code": "http_422", "detail": "Invalid filename"}
