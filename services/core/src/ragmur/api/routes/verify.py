"""Verificación de afirmaciones contra fragmentos autorizados."""

import asyncio
import math
from collections import Counter
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from ragmur.api.deps import CurrentTenant, ResourcesDep
from ragmur.api.schemas import (
    VerifyClaim,
    VerifyRequest,
    VerifyResponse,
    VerifySummary,
    error_responses,
)
from ragmur.core.config import Settings, get_settings
from ragmur.db.models import Document
from ragmur.retrieval import store
from ragmur.retrieval.models import run_inference
from ragmur.verification.language import detect_language
from ragmur.verification.splitter import split_claims

router = APIRouter(prefix="/v1", tags=["verify"])

Verdict = Literal["supported", "weak", "unsupported", "contradicted"]


@dataclass(frozen=True, slots=True)
class Thresholds:
    """Umbrales de veredicto de un verificador."""

    supported: float
    weak: float
    contradiction: float
    margin: float


def multilingual_thresholds(settings: Settings, label_kind: str) -> Thresholds:
    """Umbrales del verificador multilingüe.

    Un modelo de dos clases no contradice nunca (DECISIONS.md §3.61): como en
    inglés, su umbral de contradicción es infinito y no hay veredicto `contradicted`.
    """
    return Thresholds(
        settings.verify_supported_threshold,
        settings.verify_weak_threshold,
        math.inf if label_kind == "binary" else settings.verify_contradiction_threshold,
        settings.verify_conflict_margin,
    )


def english_route(claim: str, premises: list[str]) -> bool:
    """Dice si una afirmación se verifica con el modelo en inglés.

    Exige que ningún fragmento esté en español y que al menos uno esté en inglés.
    La afirmación no puede estar en español. Si hay duda, se usa el modelo multilingüe.
    """
    if detect_language(claim) == "es":
        return False
    languages = {detect_language(premise) for premise in premises}
    return "es" not in languages and "en" in languages


@router.post(
    "/verify",
    response_model=VerifyResponse,
    responses=error_responses(401, 413, 422, 429, 503),
)
async def verify(
    request: VerifyRequest, tenant_id: CurrentTenant, resources: ResourcesDep
) -> VerifyResponse:
    """Puntúa cada frase contra los fragmentos autorizados y disponibles."""
    settings = get_settings()
    if len(request.answer) > settings.verify_max_answer_chars:
        raise HTTPException(422, detail="Answer too long")
    if len(set(request.chunk_ids)) > settings.verify_max_chunks:
        raise HTTPException(422, detail="Too many chunks")
    try:
        claims = await asyncio.to_thread(
            split_claims,
            request.answer,
            settings.verify_max_claims,
            settings.verify_max_answer_chars,
        )
    except ValueError as exc:
        raise HTTPException(422, detail="Invalid answer") from exc
    for claim in claims:
        try:
            await asyncio.to_thread(resources.verifier.check_hypothesis, claim)
        except ValueError as exc:
            raise HTTPException(422, detail="Claim too long") from exc
    unique_ids = list(dict.fromkeys(request.chunk_ids))
    try:
        points = await store.retrieve_points(
            tenant_id,
            resources.qdrant,
            settings.qdrant_collection,
            unique_ids,
            request.owner_id,
        )
        document_ids = {UUID(str(point.payload["document_id"])) for point in points}
    except Exception as exc:
        raise HTTPException(503, detail="Verification unavailable") from exc
    if not points:
        return _unsupported(claims, None)
    try:
        async with resources.sessions() as session:
            filters = [
                Document.tenant_id == tenant_id,
                Document.status == "indexed",
                Document.id.in_(document_ids),
            ]
            if request.owner_id is not None:
                filters.append(Document.owner_id == request.owner_id)
            valid = set((await session.scalars(select(Document.id).where(*filters))).all())
    except Exception as exc:
        raise HTTPException(503, detail="Verification unavailable") from exc
    available = [point for point in points if UUID(str(point.payload["document_id"])) in valid]
    if not available:
        return _unsupported(claims, None)
    if len(claims) * len(available) > settings.verify_max_pairs:
        raise HTTPException(422, detail="Too many claim-chunk pairs")
    premises = [str(point.payload["text"]) for point in available]
    pair_premises: list[str] = []
    pair_hypotheses: list[str] = []
    pair_index: list[tuple[int, int]] = []
    for claim_idx, claim in enumerate(claims):
        for chunk_idx, premise in enumerate(premises):
            pair_premises.append(premise)
            pair_hypotheses.append(claim)
            pair_index.append((claim_idx, chunk_idx))
    use_english = [
        resources.verifier_en is not None and english_route(claim, premises) for claim in claims
    ]
    groups: list[tuple[bool, list[int]]] = [
        (english, [i for i, flag in enumerate(use_english) if flag is english])
        for english in (False, True)
    ]
    max_ent = [0.0] * len(claims)
    max_contra = [0.0] * len(claims)
    best_ent: list[UUID | None] = [None] * len(claims)
    best_contra: list[UUID | None] = [None] * len(claims)
    try:
        async with resources.models.lock:
            for english, members in groups:
                if not members:
                    continue
                verifier = resources.verifier_en if english else resources.verifier
                if verifier is None:
                    raise RuntimeError("Verifier not loaded")
                wanted = set(members)
                subset = [
                    (position, pair)
                    for position, pair in enumerate(pair_index)
                    if pair[0] in wanted
                ]
                scores = await run_inference(
                    verifier.score_pairs,
                    [pair_premises[position] for position, _ in subset],
                    [pair_hypotheses[position] for position, _ in subset],
                    settings.nli_batch_size,
                )
                for (_, (claim_idx, chunk_idx)), (ent, contra) in zip(subset, scores, strict=True):
                    if ent > max_ent[claim_idx]:
                        max_ent[claim_idx] = ent
                        best_ent[claim_idx] = available[chunk_idx].id
                    if contra > max_contra[claim_idx]:
                        max_contra[claim_idx] = contra
                        best_contra[claim_idx] = available[chunk_idx].id
    except ValueError as exc:
        raise HTTPException(422, detail="Verification input exceeds model limits") from exc
    except Exception as exc:
        raise HTTPException(503, detail="Verification unavailable") from exc
    multilingual = multilingual_thresholds(
        settings, getattr(resources.verifier, "label_kind", "three-way")
    )
    english_thresholds = Thresholds(
        settings.verify_en_supported_threshold,
        settings.verify_en_weak_threshold,
        math.inf,
        settings.verify_conflict_margin,
    )
    results: list[VerifyClaim] = []
    for idx, claim in enumerate(claims):
        limits = english_thresholds if use_english[idx] else multilingual
        ent, contra = max_ent[idx], max_contra[idx]
        # D7: el apoyo que supera su umbral y aventaja a la contradicción en el
        # margen gana a una contradicción aislada (DECISIONS.md §3.36). El redondeo
        # evita que el ruido de coma flotante decida el empate exacto.
        support_wins = ent >= limits.supported and round(ent - contra, 9) >= limits.margin
        if contra >= limits.contradiction and not support_wins:
            verdict: Verdict = "contradicted"
            score = contra
            best = best_contra[idx]
        elif ent >= limits.supported:
            verdict = "supported"
            score = ent
            best = best_ent[idx]
        elif ent >= limits.weak:
            verdict = "weak"
            score = ent
            best = best_ent[idx]
        else:
            verdict = "unsupported"
            score = ent
            best = None
        results.append(VerifyClaim(text=claim, verdict=verdict, score=score, best_chunk_id=best))
    counts = Counter(claim.verdict for claim in results)
    return VerifyResponse(
        claims=results,
        summary=VerifySummary(
            supported=counts.get("supported", 0),
            weak=counts.get("weak", 0),
            unsupported=counts.get("unsupported", 0),
            contradicted=counts.get("contradicted", 0),
        ),
    )


def _unsupported(claims: list[str], best: UUID | None) -> VerifyResponse:
    """Devuelve todas las frases como no respaldadas sin evidencia válida."""
    results = [
        VerifyClaim(text=claim, verdict="unsupported", score=0.0, best_chunk_id=best)
        for claim in claims
    ]
    return VerifyResponse(
        claims=results,
        summary=VerifySummary(supported=0, weak=0, unsupported=len(results), contradicted=0),
    )
