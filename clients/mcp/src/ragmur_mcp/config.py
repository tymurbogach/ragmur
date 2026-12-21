"""Configuración del servidor MCP, leída de variables `RAGMUR_MCP_*`.

El agente que arranca el servidor pasa estas variables en su configuración. Sin
ninguna, el servidor abre un túnel SSH a `skynet` y llama al proxy de la pantalla.
"""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Valores del servidor MCP. Ninguno es secreto: la clave vive en Skynet."""

    model_config = SettingsConfigDict(env_prefix="RAGMUR_MCP_", extra="ignore")

    # Nombre del anfitrión para `ssh`, tal como aparece en `~/.ssh/config`.
    ssh_host: str = "skynet"
    # Puerto del proxy de la pantalla dentro de Skynet.
    remote_port: int = Field(default=8200, ge=1, le=65535)
    # Con valor, no se abre túnel: se llama a esta URL (por ejemplo, un túnel ya abierto).
    url: str | None = None
    # Por encima de los 240 s del proxy para `/v1/answer`: así llega su error y no el nuestro.
    timeout_seconds: float = Field(default=250.0, gt=0)
    connect_timeout_seconds: float = Field(default=15.0, gt=0)
