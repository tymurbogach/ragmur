"""Configuración activa del LLM, cambiable en caliente (sin reiniciar).

El cambio solo elige entre modelos de una lista permitida: el modelo y su
dirección base determinan a dónde viajan los textos de los usuarios y a quién se
factura, así que nunca llegan libres desde la API. La clave sale siempre del
entorno y solo viaja al destino configurado.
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
        return self._settings_for(active.model, active.api_base)

    def swap(self, model: str) -> ActiveLLM:
        """Activa `model` si está permitido; la siguiente petición ya lo usa."""
        if model not in self.allowed():
            raise ModelNotAllowedError(model)
        self._active = ActiveLLM(model, self._api_base(model))
        return self._active

    def verifier(self, active: LLMSettings) -> LLMSettings:
        """Ajustes del verificador: `LLM_VERIFIER_MODEL` o el modelo de `active`.

        Si el verificador va a otro destino que el configurado, usa
        `LLM_VERIFIER_API_KEY` y no recibe nada del redactor.
        """
        model = self._settings.llm_verifier_model
        if model is None:
            return active
        settings = self._settings_for(model, self._api_base(model))
        if self._settings.llm_verifier_api_key is None:
            return settings
        return settings.model_copy(update={"llm_api_key": self._settings.llm_verifier_api_key})

    def fallback(self, active: LLMSettings) -> LLMSettings | None:
        """Ajustes del modelo de reserva, sin reintentos; `None` si no aplica."""
        model = self._settings.llm_fallback_model
        if model is None or model == active.llm_model:
            return None
        return self._settings_for(model, self._api_base(model)).model_copy(
            update={
                "llm_max_retries": 0,
                "llm_timeout_seconds": self._settings.llm_fallback_timeout_seconds,
            }
        )

    def _settings_for(self, model: str | None, api_base: str | None) -> LLMSettings:
        """Ajustes para llamar a `model` en `api_base`.

        La clave, las cabeceras y `think` del entorno son del destino configurado
        (proveedor de `LLM_MODEL` y `LLM_API_BASE`). A otro destino no se envía nada
        de eso: un cambio de modelo no puede llevar un secreto a otro proveedor.
        """
        update: dict[str, object] = {"llm_model": model, "llm_api_base": api_base}
        configured = (_provider(self._settings.llm_model), self._settings.llm_api_base)
        if (_provider(model), api_base) != configured:
            update.update(llm_api_key=None, llm_extra_headers={}, llm_think=None)
        return self._settings.model_copy(update=update)

    def _api_base(self, model: str) -> str | None:
        if model in self._settings.llm_model_bases:
            return self._settings.llm_model_bases[model]
        if model == self._settings.llm_model:
            return self._settings.llm_api_base
        return None
