"""Aplicación FastAPI de `answer`."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Receive, Scope, Send

from ragmur_answer.api.deps import Resources
from ragmur_answer.api.routes import router
from ragmur_answer.client.core import CoreClient
from ragmur_answer.core.config import get_settings
from ragmur_answer.core.logging import configure_logging
from ragmur_answer.llm.runtime import LLMRuntime

MAX_BODY_BYTES = 64 * 1024


class BodyLimit:
    """Rechaza cuerpos con `Content-Length` mayor que el tope (413)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            for name, value in scope["headers"]:
                if name == b"content-length" and value.isdigit() and int(value) > MAX_BODY_BYTES:
                    response = JSONResponse(
                        {"code": "http_413", "detail": "Request body too large"}, status_code=413
                    )
                    await response(scope, receive, send)
                    return
        await self.app(scope, receive, send)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Crea los recursos una vez y los cierra al apagar."""
    settings = get_settings()
    configure_logging(settings.log_level)
    core = CoreClient(settings.core_url, settings.core_timeout_seconds)
    app.state.resources = Resources(settings=settings, core=core, llm=LLMRuntime(settings))
    try:
        yield
    finally:
        await core.aclose()


def create_app() -> FastAPI:
    """Construye la aplicación con sus rutas y el formato de error de `core`."""
    app = FastAPI(title="Ragmur answer", version="0.1.0", lifespan=lifespan)
    app.add_middleware(BodyLimit)
    app.include_router(router)

    # La clase de Starlette, no la de FastAPI: cubre también los 404 y 405 del enrutador.
    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(
            {"code": f"http_{exc.status_code}", "detail": str(exc.detail)},
            status_code=exc.status_code,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            {"code": "http_422", "detail": "Invalid request fields"}, status_code=422
        )

    return app


app = create_app()
