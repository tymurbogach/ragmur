"""Configuración del servicio `answer` (pydantic-settings, variables de entorno)."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class LLMSettings(BaseSettings):
    """Valores que necesita la puerta única al LLM (`llm/provider.py`).

    Ningún valor de proveedor está escrito en el código: el modelo y la clave
    llegan por entorno. `eval/` reutiliza esta clase para medir lectores.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    llm_model: str | None = None
    llm_api_key: SecretStr | None = None
    llm_api_base: str | None = None
    # Cabeceras extra por petición (p. ej. sesión de OpenCode Go).
    # En entorno llega como JSON: LLM_EXTRA_HEADERS='{"X":"y"}'.
    # Los valores pueden ser secretos: nunca se registran ni van en errores.
    # `repr=False` los oculta también de `repr()` y `str()`.
    llm_extra_headers: dict[str, str] = Field(default_factory=dict, repr=False)
    llm_timeout_seconds: float = Field(default=60, gt=0, allow_inf_nan=False)
    llm_max_tokens: int = Field(default=512, gt=0)
    # `le=5` acota el peor caso: 6 intentos de como mucho
    # (`timeout` + 10 s) cada uno (ver `ARCHITECTURE.md`).
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    # Razonamiento interno del modelo (*thinking*): `None` no envía nada y decide el
    # modelo; `false` lo apaga. Los modelos locales que razonan lo necesitan apagado.
    llm_think: bool | None = None

    @field_validator("llm_model", "llm_api_key", "llm_api_base", "llm_think", mode="before")
    @classmethod
    def empty_llm_string_is_none(cls, value: object) -> object:
        """Convierte `""` en `None` para las opciones del LLM.

        En un fichero de entorno una variable sin valor (`LLM_MODEL=`) llega
        como cadena vacía, no como ausencia; sin este validador el servicio
        intentaría usar `""` como modelo, clave o URL base.
        """
        return None if value == "" else value


class Settings(LLMSettings):
    """Configuración completa de `answer`."""

    # Dirección de `core` dentro de la red de contenedores. Es el único
    # camino a los datos: `answer` no conoce PostgreSQL ni Qdrant.
    core_url: str = "http://core:8000"
    core_timeout_seconds: float = Field(default=30, gt=0, allow_inf_nan=False)
    # Modelos que `PUT /v1/config/llm` puede activar, además del de `LLM_MODEL`.
    # En entorno llega como JSON: LLM_ALLOWED_MODELS='["ollama/qwen3:8b"]'.
    llm_allowed_models: list[str] = Field(default_factory=list)
    # Dirección base por modelo permitido. Un modelo sin entrada usa `LLM_API_BASE`
    # solo si es el de `LLM_MODEL`; si no, no lleva dirección base. La dirección no
    # se puede cambiar por la API: decide a dónde viajan los textos de los usuarios.
    llm_model_bases: dict[str, str] = Field(default_factory=dict)
    # Sin token de administración, `PUT /v1/config/llm` queda desactivado (403).
    admin_token: SecretStr | None = None
    answer_top_k: int = Field(default=5, ge=1, le=20)
    # Candidatos que ve el reordenador de `core`. Vacío usa el valor de `core` (30).
    # Con 100 sube el acierto entre los 5 primeros unos 2 puntos y la búsqueda tarda
    # unos 260 ms más (DECISIONS §3.85). Los cortes de `weak_evidence` salen de 30.
    answer_search_candidates: int | None = Field(default=None, ge=1, le=100)
    # Tope de texto de fragmentos que viaja al LLM, en caracteres.
    answer_context_chars: int = Field(default=12000, ge=500)
    log_level: str = "INFO"
    # Quién da el veredicto de cada frase si la petición no lo dice. `nli` es el
    # verificador de `core`; `llm` juzga cada frase con un modelo de lenguaje.
    answer_verifier: Literal["nli", "llm"] = "nli"
    # Modelo que verifica en modo `llm`. Sin valor, el mismo que redacta. Debe estar
    # en la lista permitida: recibe los fragmentos de los documentos.
    llm_verifier_model: str | None = None
    # Clave del verificador cuando va a otro destino que el redactor. La del redactor
    # nunca se envía a otro proveedor.
    llm_verifier_api_key: SecretStr | None = None
    # Frases `unsupported` o `contradicted`: `mark` las deja con su veredicto y
    # `remove` las quita del texto. Con `remove` nada sale sin verificar.
    answer_unsupported_policy: Literal["mark", "remove"] = "mark"
    # Nota del reordenador por debajo de la cual la respuesta sale con `weak_evidence`.
    # Es la salida cruda del modelo (puede ser negativa). Vacío desactiva el aviso.
    answer_weak_evidence_score: float | None = Field(default=0.75, allow_inf_nan=False)
    # El mismo corte para preguntas y fragmentos en inglés. Vacío usa el de arriba.
    answer_weak_evidence_score_en: float | None = Field(default=None, allow_inf_nan=False)
    # Segunda pasada del redactor sobre su propia respuesta (`generation/doubt.py`).
    # El listón es la probabilidad de «NO» a partir de la que la respuesta sale con
    # `doubtful`. Un idioma sin listón no se revisa. Los valores salen de medir.
    answer_doubt_signal: Literal["off", "exact", "blind", "both"] = "off"
    answer_doubt_threshold_es: float | None = Field(default=None, gt=0, le=1)
    answer_doubt_threshold_en: float | None = Field(default=None, gt=0, le=1)
    answer_doubt_timeout_seconds: float = Field(default=15, gt=0, allow_inf_nan=False)
    # Modelo con el que se midieron esos listones. La probabilidad de «NO» es propia de
    # cada modelo: con otro modelo activo la revisión no corre (DECISIONS §3.88).
    answer_doubt_model: str | None = None
    # Una respuesta sin citas que solo dice con palabras que el dato no está («no se
    # menciona») sale como abstención. Apagado hasta medirlo con varios modelos (ciclo B).
    answer_refusal_detector: bool = False
    llm_verifier_max_claims: int = Field(default=20, ge=1, le=100)
    llm_verifier_timeout_seconds: float = Field(default=120, gt=0, allow_inf_nan=False)
    # Tope de toda la redacción: intentos, esperas entre ellos y modelo de reserva.
    answer_generation_timeout_seconds: float = Field(default=120, gt=0, allow_inf_nan=False)
    # Modelo que redacta si el activo falla o no llega a tiempo. Solo en el mismo
    # destino que `LLM_MODEL`: un fallo nunca puede llevar documentos a otro sitio.
    llm_fallback_model: str | None = None
    llm_fallback_timeout_seconds: float = Field(default=30, gt=0, allow_inf_nan=False)

    @field_validator(
        "llm_verifier_model",
        "llm_verifier_api_key",
        "llm_fallback_model",
        "answer_doubt_model",
        mode="before",
    )
    @classmethod
    def empty_verifier_model_is_none(cls, value: object) -> object:
        """Una variable vacía deja que verifique el modelo que redacta."""
        return None if value == "" else value

    @field_validator(
        "answer_weak_evidence_score",
        "answer_weak_evidence_score_en",
        "answer_doubt_threshold_es",
        "answer_doubt_threshold_en",
        mode="before",
    )
    @classmethod
    def empty_weak_evidence_score_is_none(cls, value: object) -> object:
        """Una variable vacía desactiva el aviso."""
        return None if value == "" else value

    @model_validator(mode="after")
    def doubt_names_its_model(self) -> "Settings":
        """Los listones de la revisión solo valen con el modelo que los dio."""
        if self.answer_doubt_signal != "off" and self.answer_doubt_model is None:
            raise ValueError(
                "ANSWER_DOUBT_MODEL must name the model the doubt thresholds were measured with"
            )
        return self

    @model_validator(mode="after")
    def verifier_model_is_allowed(self) -> "Settings":
        """El modelo verificador obedece la misma lista que el redactor."""
        allowed = [self.llm_model, *self.llm_allowed_models]
        if self.llm_verifier_model is not None and self.llm_verifier_model not in allowed:
            raise ValueError("LLM_VERIFIER_MODEL must be LLM_MODEL or one of LLM_ALLOWED_MODELS")
        return self

    @model_validator(mode="after")
    def fallback_stays_at_the_same_destination(self) -> "Settings":
        """El modelo de reserva está permitido, va al mismo sitio y le queda tiempo."""
        model = self.llm_fallback_model
        if model is None:
            return self
        if model != self.llm_model and model not in self.llm_allowed_models:
            raise ValueError("LLM_FALLBACK_MODEL must be LLM_MODEL or one of LLM_ALLOWED_MODELS")
        base = self.llm_model_bases.get(
            model, self.llm_api_base if model == self.llm_model else None
        )
        primary = (self.llm_model or "").split("/", 1)[0], self.llm_api_base
        if (model.split("/", 1)[0], base) != primary:
            raise ValueError(
                "LLM_FALLBACK_MODEL must use the same provider and address as LLM_MODEL"
            )
        if self.llm_fallback_timeout_seconds >= self.answer_generation_timeout_seconds:
            raise ValueError(
                "LLM_FALLBACK_TIMEOUT_SECONDS must be lower than ANSWER_GENERATION_TIMEOUT_SECONDS"
            )
        return self

    @field_validator("admin_token", mode="before")
    @classmethod
    def empty_admin_token_is_none(cls, value: object) -> object:
        """Una variable vacía desactiva el token de administración."""
        return None if value == "" else value


@lru_cache
def get_settings() -> Settings:
    """Configuración cacheada del proceso."""
    return Settings()
