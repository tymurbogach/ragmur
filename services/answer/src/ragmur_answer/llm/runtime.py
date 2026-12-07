"""Configuración activa del LLM, cambiable en caliente (sin reiniciar).

El cambio solo elige entre modelos de una lista permitida: el modelo y su
dirección base determinan a dónde viajan los textos de los usuarios y a quién se
factura, así que nunca llegan libres desde la API. La clave del proveedor sale
siempre del entorno.
"""

from __future__ import annotations

from dataclasses import dataclass

from ragmur_answer.core.config import LLMSettings, Settings


class ModelNotAllowedError(ValueError):
    """El modelo pedido no está en la lista permitida."""


@dataclass(frozen=True)
class ActiveLLM:
    """Modelo y dirección base activos."""

    model: str | None
    api_base: str | None


class LLMRuntime:
    """Guarda el modelo activo. Cada petición toma una copia al empezar."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._active = ActiveLLM(settings.llm_model, settings.llm_api_base)

    def allowed(self) -> list[str]:
        """Modelos que se pueden activar, sin repetidos y en orden estable."""
        names = [self._settings.llm_model, *self._settings.llm_allowed_models]
        seen: list[str] = []
        for name in names:
            if name and name not in seen:
                seen.append(name)
        return seen

    def active(self) -> ActiveLLM:
        """Modelo activo ahora."""
        return self._active

    def current(self) -> LLMSettings:
        """Ajustes del LLM con el modelo activo, para una sola petición."""
        active = self._active
        return self._settings.model_copy(
            update={"llm_model": active.model, "llm_api_base": active.api_base}
        )

    def swap(self, model: str) -> ActiveLLM:
        """Activa `model` si está permitido; la siguiente petición ya lo usa."""
        if model not in self.allowed():
            raise ModelNotAllowedError(model)
        if model in self._settings.llm_model_bases:
            api_base: str | None = self._settings.llm_model_bases[model]
        elif model == self._settings.llm_model:
            api_base = self._settings.llm_api_base
        else:
            api_base = None
        self._active = ActiveLLM(model, api_base)
        return self._active
