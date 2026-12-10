"""Registro cerrado de candidatos NLI del ciclo V.

Cada candidato fija modelo, revisión, tokenizador y su revisión, tipo de
etiquetas y licencia. Un `id` fuera de este registro falla en el portátil
antes de tocar Skynet. Las revisiones son confirmaciones (hash) completas de
Hugging Face, no ramas móviles.

C1 y C3 solo traen `sentencepiece.bpe.model` y la librería `sentencepiece` no
está instalada, así que cargan el tokenizador de `FacebookAI/xlm-roberta-large`
(N03). La huella SHA-256 del `sentencepiece.bpe.model` idéntico en C1, C3 y ese
repositorio (medida al planificar, TASKS.md §2) es la evidencia de que el
tokenizador es el suyo:

`cfc8146abe2a0488e9e2a0c56de7952f7c11ab059eca145a0a727afce0db2865`.
"""

from __future__ import annotations

from dataclasses import dataclass

# SHA-256 del `sentencepiece.bpe.model`, idéntico en C1, C3 y
# `FacebookAI/xlm-roberta-large` (evidencia de tokenizador compartido).
XLM_ROBERTA_SENTENCEPIECE_SHA256 = (
    "cfc8146abe2a0488e9e2a0c56de7952f7c11ab059eca145a0a727afce0db2865"
)

XLM_ROBERTA_TOKENIZER = "FacebookAI/xlm-roberta-large"
XLM_ROBERTA_TOKENIZER_REVISION = "c23d21b0620b635a76227c604d44e43a9f0ee389"


@dataclass(frozen=True)
class Candidate:
    """Un candidato medible por la etapa `nli`."""

    id: str
    model: str
    revision: str
    tokenizer: str | None
    tokenizer_revision: str | None
    label_kind: str
    license: str


CANDIDATES: dict[str, Candidate] = {
    # `base` es el modelo por defecto del servicio: B1 desde el ciclo M (§3.63),
    # carpeta local con su huella SHA-256 como revisión (§3.64).
    "base": Candidate(
        id="base",
        model="./models/verifiers/es-b1-epoch1",
        revision="c367452f57f482fb90ca489b7b29c861dcd8c99ad74730090b7dde6e40fa599a",
        tokenizer=None,
        tokenizer_revision=None,
        label_kind="binary",
        license="MIT",
    ),
    # El modelo por defecto hasta el ciclo M, para poder compararlo.
    "mdeberta": Candidate(
        id="mdeberta",
        model="MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7",
        revision="b5113eb38ab63efdd7f280f8c144ea8b13f978ce",
        tokenizer=None,
        tokenizer_revision=None,
        label_kind="three-way",
        license="MIT",
    ),
    "C1": Candidate(
        id="C1",
        model="joeddav/xlm-roberta-large-xnli",
        revision="b227ee8435ceadfa86dc1368a34254e2838bf242",
        tokenizer=XLM_ROBERTA_TOKENIZER,
        tokenizer_revision=XLM_ROBERTA_TOKENIZER_REVISION,
        label_kind="three-way",
        license="MIT",
    ),
    "C2": Candidate(
        id="C2",
        model="MoritzLaurer/mDeBERTa-v3-base-mnli-xnli",
        revision="8adb042d524ecd5c26d3e3ba0e3fbcf7e2d0864c",
        tokenizer=None,
        tokenizer_revision=None,
        label_kind="three-way",
        license="MIT",
    ),
    "C3": Candidate(
        id="C3",
        model="vicgalle/xlm-roberta-large-xnli-anli",
        revision="85981da85b85045fecd6e81e501767de7da370eb",
        tokenizer=XLM_ROBERTA_TOKENIZER,
        tokenizer_revision=XLM_ROBERTA_TOKENIZER_REVISION,
        label_kind="three-way",
        license="MIT",
    ),
    "C4": Candidate(
        id="C4",
        model="MoritzLaurer/bge-m3-zeroshot-v2.0",
        revision="9abf1c8aaeb82a2447809c20753ed0b106b76652",
        tokenizer=None,
        tokenizer_revision=None,
        label_kind="binary",
        license="MIT",
    ),
}


def resolve_candidate(raw: str | None) -> Candidate:
    """Traduce `RAGMUR_NLI_CANDIDATE` al registro; vacío significa `base`.

    Un `id` desconocido es `ValueError` en el portátil, antes de Skynet.
    """
    candidate_id = (raw or "").strip() or "base"
    try:
        return CANDIDATES[candidate_id]
    except KeyError:
        valid = ", ".join(sorted(CANDIDATES))
        raise ValueError(
            f"candidato NLI desconocido: {candidate_id!r} (válidos: {valid})"
        ) from None


__all__ = [
    "CANDIDATES",
    "XLM_ROBERTA_SENTENCEPIECE_SHA256",
    "XLM_ROBERTA_TOKENIZER",
    "XLM_ROBERTA_TOKENIZER_REVISION",
    "Candidate",
    "resolve_candidate",
]
