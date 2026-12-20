"""Rutas de `answer`: respuesta con citas, configuración del LLM y salud."""

from __future__ import annotations

import logging
import time

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse

from ragmur_answer.api.deps import ApiKeyDep, Resources, ResourcesDep, require_admin
from ragmur_answer.api.schemas import (
    AnswerRequest,
    AnswerResponse,
    Citation,
    ClaimOut,
    LLMConfigIn,
    LLMConfigOut,
    VerificationOut,
)
from ragmur_answer.client.core import (
    CoreError,
    CoreRejectedError,
    CoreUnavailableError,
    Verification,
)
from ragmur_answer.core.config import LLMSettings
from ragmur_answer.generation.doubt import is_doubtful
from ragmur_answer.generation.evidence import cut_for, is_weak
from ragmur_answer.generation.generator import cited_numbers, generate_within, strip_citations
from ragmur_answer.generation.policy import remove_sentences
from ragmur_answer.llm.provider import (
    LLMAuthError,
    LLMConfigError,
    LLMError,
    LLMQuotaExceeded,
    LLMRateLimited,
    LLMTimeout,
)
from ragmur_answer.llm.runtime import ModelNotAllowedError
from ragmur_answer.verification.claims import judge_claims

logger = logging.getLogger(__name__)
router = APIRouter()

NO_EVIDENCE_REASON = "No relevant fragments found"


def _error(status: int, code: str, detail: str, retry_after: float | None = None) -> JSONResponse:
    headers = {"Retry-After": str(max(1, int(retry_after)))} if retry_after is not None else None
    return JSONResponse({"code": code, "detail": detail}, status_code=status, headers=headers)


def _ms(start: float) -> float:
    return round((time.monotonic() - start) * 1000, 1)


def _nli_verification(result: Verification) -> tuple[VerificationOut, str]:
    """Los veredictos de `core`, sin cambios."""
    claims = [
        ClaimOut(
            text=claim.text,
            verdict=claim.verdict,
            score=claim.score,
            best_chunk_id=claim.best_chunk_id,
        )
        for claim in result.claims
    ]
    return VerificationOut(summary=result.summary, claims=claims), "ok"


async def _llm_verification(
    result: Verification,
    premises: list[str],
    resources: Resources,
    llm_settings: LLMSettings,
) -> tuple[VerificationOut | None, str]:
    """Juzga con el LLM las frases que cortó `core`."""
    judgements = await judge_claims(
        [claim.text for claim in result.claims],
        premises,
        settings=resources.llm.verifier(llm_settings),
        max_claims=resources.settings.llm_verifier_max_claims,
        timeout_seconds=resources.settings.llm_verifier_timeout_seconds,
    )
    if result.claims and all(judgement is None for judgement in judgements):
        return None, "unavailable"
    claims = [
        ClaimOut(
            text=claim.text,
            verdict=None if judgement is None else judgement.verdict,
            score=None,
            best_chunk_id=None,
            nli_verdict=claim.verdict,
        )
        for claim, judgement in zip(result.claims, judgements, strict=True)
    ]
    summary = dict.fromkeys(("supported", "weak", "unsupported", "contradicted"), 0)
    for claim_out in claims:
        if claim_out.verdict is not None:
            summary[claim_out.verdict] += 1
    status = "partial" if any(judgement is None for judgement in judgements) else "ok"
    return VerificationOut(summary=summary, claims=claims), status


def _remove_unsupported(text: str, verification: VerificationOut | None) -> str:
    """Política `remove`: fuera las frases rechazadas y las que quedaron sin juzgar."""
    if verification is None:
        return ""
    bad = {
        index
        for index, claim in enumerate(verification.claims)
        if claim.verdict not in ("supported", "weak")
    }
    for index in bad:
        verification.claims[index].removed = True
    if not bad:
        return text
    return remove_sentences(text, [claim.text for claim in verification.claims], bad)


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
    remove = resources.settings.answer_unsupported_policy == "remove"
    if remove and not body.verify:
        raise HTTPException(status_code=422, detail="Verification is mandatory on this service")
    verifier = body.verifier or resources.settings.answer_verifier
    top_k = body.top_k or resources.settings.answer_top_k
    document_ids = [str(item) for item in body.document_ids] if body.document_ids else None

    step = time.monotonic()
    try:
        chunks = await resources.core.search(
            api_key,
            body.query,
            top_k,
            body.owner_id,
            document_ids,
            resources.settings.answer_search_candidates,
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
            verifier=verifier,
            verification=None,
            provider=provider,
            timings_ms=timings,
        )

    step = time.monotonic()
    try:
        generated = await generate_within(
            body.query,
            chunks,
            settings=llm_settings,
            fallback=resources.llm.fallback(llm_settings),
            max_context_chars=resources.settings.answer_context_chars,
            total_seconds=resources.settings.answer_generation_timeout_seconds,
            fallback_seconds=resources.settings.llm_fallback_timeout_seconds,
            detect_refusals=resources.settings.answer_refusal_detector,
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
            text=chunk.text,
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
            if verifier == "llm":
                verification, status = await _llm_verification(
                    result, [chunk.text for chunk in generated.used], resources, llm_settings
                )
            else:
                verification, status = _nli_verification(result)
        except CoreRejectedError:
            status = "rejected"
        except CoreError:
            status = "unavailable"
        timings["verification"] = _ms(step)
    text = generated.text
    if remove and text is not None:
        text = _remove_unsupported(text, verification) or None
        kept = set(cited_numbers(text or "", len(generated.used)))
        citations = [citation for citation in citations if citation.number in kept]
    doubtful: bool | None = None
    if text is not None and resources.settings.answer_doubt_signal != "off":
        step = time.monotonic()
        doubtful = await is_doubtful(
            body.query,
            generated.used,
            text,
            settings=resources.settings,
            llm_settings=llm_settings,
        )
        timings["check"] = _ms(step)
    timings["total"] = _ms(started)
    return AnswerResponse(
        answer=text,
        abstained=generated.abstained,
        citations=citations,
        verification_status=status,
        verifier=verifier,
        verification=verification,
        weak_evidence=None
        if text is None
        else is_weak(chunks, cut_for(resources.settings, body.query, chunks)),
        doubtful=doubtful,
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
