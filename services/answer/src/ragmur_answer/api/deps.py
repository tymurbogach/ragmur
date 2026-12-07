"""Recursos compartidos y dependencias de las rutas de `answer`."""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer

from ragmur_answer.client.core import CoreClient
from ragmur_answer.core.config import Settings
from ragmur_answer.llm.runtime import LLMRuntime

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)
admin_bearer = HTTPBearer(auto_error=False)


@dataclass
class Resources:
    """Objetos creados una vez al arrancar y reutilizados entre peticiones."""

    settings: Settings
    core: CoreClient
    llm: LLMRuntime


def get_resources(request: Request) -> Resources:
    """Recursos del proceso guardados en `app.state`."""
    resources: Resources = request.app.state.resources
    return resources


def require_api_key(key: Annotated[str | None, Depends(api_key_header)]) -> str:
    """Exige la cabecera `X-API-Key`. `core` decide si la clave es válida."""
    if not key or not key.strip():
        raise HTTPException(status_code=401, detail="API key missing, invalid or revoked")
    return key


def require_admin(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(admin_bearer)],
    resources: Annotated[Resources, Depends(get_resources)],
) -> None:
    """Exige el token de administración; sin token configurado la ruta está cerrada."""
    token = resources.settings.admin_token
    if token is None:
        raise HTTPException(status_code=403, detail="LLM configuration endpoint is disabled")
    supplied = credentials.credentials if credentials is not None else ""
    if not hmac.compare_digest(supplied.encode(), token.get_secret_value().encode()):
        raise HTTPException(status_code=401, detail="Admin token missing or invalid")


ResourcesDep = Annotated[Resources, Depends(get_resources)]
ApiKeyDep = Annotated[str, Depends(require_api_key)]
