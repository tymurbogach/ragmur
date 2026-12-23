"""Esquemas de entrada y salida de `answer` (Pydantic v2)."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

# El mismo límite que `core` (ARCHITECTURE.md): con otro menor, un usuario final podría
# subir documentos y no preguntar por ellos.
OWNER_ID_MAX_LENGTH = 256


class AnswerRequest(BaseModel):
    """Pregunta del usuario."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=2000)
    top_k: int | None = Field(default=None, ge=1, le=20)
    owner_id: str | None = Field(default=None, max_length=OWNER_ID_MAX_LENGTH)
    document_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=100)
    verify: bool = True
    # Sin valor vale `ANSWER_VERIFIER` del servicio.
    verifier: Literal["nli", "llm"] | None = None

    @model_validator(mode="after")
    def validate_request(self) -> AnswerRequest:
        """Rechaza textos en blanco y NUL, igual que `core`."""
        if not self.query.strip():
            raise ValueError("query must not be blank")
        if self.owner_id is not None and (not self.owner_id.strip() or "\x00" in self.owner_id):
            raise ValueError("owner_id must be non-blank text without NUL")
        return self


class Citation(BaseModel):
    """Fragmento que respalda la respuesta; `number` es el `[n]` del texto."""

    number: int
    chunk_id: str
    document_id: str
    filename: str
    locator: dict[str, Any]
    # Texto del fragmento tal como lo vio el LLM, para enseñar de dónde sale la respuesta.
    text: str


Verdict = Literal["supported", "weak", "unsupported", "contradicted"]


class ClaimOut(BaseModel):
    """Veredicto de una frase de la respuesta.

    En modo `llm`, `verdict` es `None` si la frase quedó sin juzgar, no hay `score`
    ni `best_chunk_id`, y `nli_verdict` trae el veredicto de `core` para la misma frase.
    """

    text: str
    verdict: Verdict | None
    score: float | None
    best_chunk_id: str | None
    nli_verdict: Verdict | None = None
    # `true` si la política `remove` quitó la frase de `answer`.
    removed: bool = False


class VerificationOut(BaseModel):
    """Veredictos de `core` sobre la respuesta."""

    summary: dict[str, int]
    claims: list[ClaimOut]


class AnswerResponse(BaseModel):
    """Respuesta redactada con citas y verificación."""

    answer: str | None
    abstained: bool
    citations: list[Citation]
    # `ok`: verificada; `partial`: el LLM verificador dejó frases sin juzgar;
    # `skipped`: no se pidió o no hay respuesta; `unavailable` o `rejected`: no se
    # pudo verificar y la respuesta sale sin veredicto.
    verification_status: Literal["ok", "partial", "skipped", "unavailable", "rejected"]
    verifier: Literal["nli", "llm"]
    verification: VerificationOut | None
    # `true`: ningún fragmento se parece mucho a la pregunta, así que la respuesta
    # puede ser sobre otra cosa. `null` si no hay respuesta o no se evaluó.
    weak_evidence: bool | None = None
    doubtful: bool | None = None
    provider: str | None
    timings_ms: dict[str, float]


class LLMConfigOut(BaseModel):
    """Modelo activo y modelos permitidos (sin claves)."""

    model: str | None
    allowed: list[str]


class LLMConfigIn(BaseModel):
    """Petición de cambio de modelo."""

    model_config = ConfigDict(extra="forbid")

    model: str = Field(min_length=1, max_length=200)
