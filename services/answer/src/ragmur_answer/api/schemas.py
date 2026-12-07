"""Esquemas de entrada y salida de `answer` (Pydantic v2)."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

OWNER_ID_MAX_LENGTH = 128


class AnswerRequest(BaseModel):
    """Pregunta del usuario."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=2000)
    top_k: int | None = Field(default=None, ge=1, le=20)
    owner_id: str | None = Field(default=None, max_length=OWNER_ID_MAX_LENGTH)
    document_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=100)
    verify: bool = True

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


class ClaimOut(BaseModel):
    """Veredicto de una frase de la respuesta."""

    text: str
    verdict: Literal["supported", "weak", "unsupported", "contradicted"]
    score: float
    best_chunk_id: str | None


class VerificationOut(BaseModel):
    """Veredictos de `core` sobre la respuesta."""

    summary: dict[str, int]
    claims: list[ClaimOut]


class AnswerResponse(BaseModel):
    """Respuesta redactada con citas y verificación."""

    answer: str | None
    abstained: bool
    citations: list[Citation]
    # `ok`: verificada; `skipped`: no se pidió o no hay respuesta;
    # `unavailable` o `rejected`: `core` no pudo verificar y la respuesta sale sin veredicto.
    verification_status: Literal["ok", "skipped", "unavailable", "rejected"]
    verification: VerificationOut | None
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
