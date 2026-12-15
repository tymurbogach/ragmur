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


def _provider(model: str | None) -> str:
    """Prefijo de proveedor de LiteLLM: `groq` en `groq/openai/gpt-oss-120b`."""
    return (model or "").split("/", 1)[0]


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
        self._active = ActiveLLM(model, self._api_base(model))
        return self._active

    def verifier(self, active: LLMSettings) -> LLMSettings:
        """Ajustes del verificador: `LLM_VERIFIER_MODEL` o el modelo de `active`.

        La clave, las cabeceras y `think` del redactor solo se heredan si el
        verificador va al mismo destino (mismo proveedor y misma dirección base).
        Si no, se usa `LLM_VERIFIER_API_KEY` y no se envía nada más.
        """
        model = self._settings.llm_verifier_model
        if model is None:
            return active
        api_base = self._api_base(model)
        update: dict[str, object] = {"llm_model": model, "llm_api_base": api_base}
        if self._settings.llm_verifier_api_key is not None:
            update["llm_api_key"] = self._settings.llm_verifier_api_key
        if (_provider(model), api_base) != (_provider(active.llm_model), active.llm_api_base):
            update["llm_api_key"] = self._settings.llm_verifier_api_key
            update["llm_extra_headers"] = {}
            update["llm_think"] = None
        return active.model_copy(update=update)

    def _api_base(self, model: str) -> str | None:
        if model in self._settings.llm_model_bases:
            return self._settings.llm_model_bases[model]
        if model == self._settings.llm_model:
            return self._settings.llm_api_base
        return None
