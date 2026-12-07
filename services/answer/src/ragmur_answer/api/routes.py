"""Rutas de `answer`: respuesta con citas, configuración del LLM y salud."""

from __future__ import annotations

import logging
import time

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse

from ragmur_answer.api.deps import ApiKeyDep, ResourcesDep, require_admin
from ragmur_answer.api.schemas import (
    AnswerRequest,
    AnswerResponse,
    Citation,
    ClaimOut,
    LLMConfigIn,
    LLMConfigOut,
    VerificationOut,
)
from ragmur_answer.client.core import CoreError, CoreRejectedError, CoreUnavailableError
from ragmur_answer.generation.generator import generate, strip_citations
from ragmur_answer.llm.provider import (
    LLMAuthError,
    LLMConfigError,
    LLMError,
    LLMQuotaExceeded,
    LLMRateLimited,
    LLMTimeout,
)
from ragmur_answer.llm.runtime import ModelNotAllowedError

logger = logging.getLogger(__name__)
router = APIRouter()

NO_EVIDENCE_REASON = "No relevant fragments found"


def _error(status: int, code: str, detail: str, retry_after: float | None = None) -> JSONResponse:
    headers = {"Retry-After": str(max(1, int(retry_after)))} if retry_after is not None else None
    return JSONResponse({"code": code, "detail": detail}, status_code=status, headers=headers)


def _ms(start: float) -> float:
    return round((time.monotonic() - start) * 1000, 1)


@router.get("/health")
async def health() -> dict[str, str]:
    """El proceso está vivo (no comprueba `core`)."""
    return {"status": "ok"}


@router.get("/ready")
async def ready(resources: ResourcesDep) -> JSONResponse:
    """Listo si `core` responde y hay un modelo configurado."""
    core_ok = await resources.core.is_ready()
    llm_ok = resources.llm.active().model is not None
    body = {"status": "ok" if core_ok and llm_ok else "degraded", "core": core_ok, "llm": llm_ok}
    return JSONResponse(body, status_code=200 if core_ok and llm_ok else 503)


@router.post("/v1/answer", response_model=AnswerResponse)
async def answer(
    body: AnswerRequest,
    api_key: ApiKeyDep,
    resources: ResourcesDep,
) -> AnswerResponse | JSONResponse:
    """Busca, redacta con el LLM y verifica cada frase contra los fragmentos usados."""
    started = time.monotonic()
    timings: dict[str, float] = {}
    top_k = body.top_k or resources.settings.answer_top_k
    document_ids = [str(item) for item in body.document_ids] if body.document_ids else None

    step = time.monotonic()
    try:
        chunks = await resources.core.search(
            api_key, body.query, top_k, body.owner_id, document_ids
        )
    except CoreRejectedError as exc:
        return JSONResponse(
            exc.body,
            status_code=exc.status_code,
            headers={"Retry-After": exc.retry_after} if exc.retry_after else None,
        )
    except CoreUnavailableError:
        return _error(502, "core_unavailable", "Search service unavailable")
    timings["retrieval"] = _ms(step)

    llm_settings = resources.llm.current()
    provider = llm_settings.llm_model
    if not chunks:
        timings["total"] = _ms(started)
        return AnswerResponse(
            answer=None,
            abstained=True,
            citations=[],
            verification_status="skipped",
            verification=None,
            provider=provider,
            timings_ms=timings,
        )

    step = time.monotonic()
    try:
        generated = await generate(
            body.query,
            chunks,
            settings=llm_settings,
            max_context_chars=resources.settings.answer_context_chars,
        )
    except LLMConfigError:
        return _error(503, "llm_not_configured", "No LLM model is configured")
    except LLMTimeout:
        return _error(504, "llm_timeout", "The language model did not answer in time")
    except LLMRateLimited as exc:
        return _error(429, "llm_rate_limited", "The language model is busy", exc.retry_after)
    except (LLMAuthError, LLMQuotaExceeded, LLMError):
        logger.warning("llm call failed", extra={"model": provider})
        return _error(502, "llm_unavailable", "The language model is unavailable")
    timings["generation"] = _ms(step)

    citations = [
        Citation(
            number=generated.used.index(chunk) + 1,
            chunk_id=chunk.chunk_id,
            document_id=chunk.document_id,
            filename=chunk.filename,
            locator=chunk.locator,
        )
        for chunk in generated.cited
    ]
    status: str = "skipped"
    verification: VerificationOut | None = None
    verifiable = strip_citations(generated.text) if generated.text is not None else ""
    if verifiable and body.verify:
        step = time.monotonic()
        try:
            result = await resources.core.verify(
                api_key, verifiable, [chunk.chunk_id for chunk in generated.used], body.owner_id
            )
            verification = VerificationOut(
                summary=result.summary,
                claims=[
                    ClaimOut(
                        text=claim.text,
                        verdict=claim.verdict,
                        score=claim.score,
                        best_chunk_id=claim.best_chunk_id,
                    )
                    for claim in result.claims
                ],
            )
            status = "ok"
        except CoreRejectedError:
            status = "rejected"
        except CoreError:
            status = "unavailable"
        timings["verification"] = _ms(step)
    timings["total"] = _ms(started)
    return AnswerResponse(
        answer=generated.text,
        abstained=generated.abstained,
        citations=citations,
        verification_status=status,
        verification=verification,
        provider=generated.completion.model,
        timings_ms=timings,
    )


@router.get("/v1/config/llm", response_model=LLMConfigOut, dependencies=[Depends(require_admin)])
async def get_llm_config(resources: ResourcesDep) -> LLMConfigOut:
    """Modelo activo y modelos permitidos."""
    return LLMConfigOut(model=resources.llm.active().model, allowed=resources.llm.allowed())


@router.put("/v1/config/llm", response_model=LLMConfigOut, dependencies=[Depends(require_admin)])
async def put_llm_config(body: LLMConfigIn, resources: ResourcesDep) -> LLMConfigOut:
    """Cambia el modelo activo entre los permitidos; vale desde la siguiente petición."""
    try:
        resources.llm.swap(body.model)
    except ModelNotAllowedError as exc:
        raise HTTPException(status_code=422, detail="Model is not in the allowed list") from exc
    logger.info("llm model changed", extra={"model": body.model})
    return LLMConfigOut(model=resources.llm.active().model, allowed=resources.llm.allowed())
