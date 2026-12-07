"""Configuración de `eval/`: ajustes de `core` más los del LLM del lector.

`core` no conoce el LLM. Los lectores de la fase 2 que `eval/` mide como sistema
bajo prueba necesitan los dos conjuntos de valores en un solo objeto.
"""

from functools import lru_cache

from pydantic_settings import SettingsConfigDict

from ragmur.core.config import Settings as CoreSettings
from ragmur_answer.core.config import LLMSettings


class EvalSettings(CoreSettings, LLMSettings):
    """Ajustes de `core` y del LLM juntos (solo para `eval/`)."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


@lru_cache
def get_settings() -> EvalSettings:
    """Configuración cacheada para las herramientas de evaluación."""
    return EvalSettings()
