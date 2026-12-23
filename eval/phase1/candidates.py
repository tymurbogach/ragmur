"""Registro cerrado de candidatos NLI del ciclo V.

Cada candidato fija modelo, revisión, tipo de etiquetas y licencia. Un `id`
fuera de este registro falla en el portátil antes de tocar Skynet. Las
revisiones son confirmaciones (hash) completas de Hugging Face, no ramas móviles.

C1 y C3 salieron del registro el 2026-12-23: necesitaban un tokenizador aparte y
el servicio ya no tiene ese ajuste. Para repetir sus medidas hay que volver al
commit ad503d4.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Candidate:
    """Un candidato medible por la etapa `nli`."""

    id: str
    model: str
    revision: str
    label_kind: str
    license: str


CANDIDATES: dict[str, Candidate] = {
    # `base` es el modelo por defecto del servicio: B1 desde el ciclo M (§3.63),
    # carpeta local con su huella SHA-256 como revisión (§3.64).
    "base": Candidate(
        id="base",
        model="./models/verifiers/es-b1-epoch1",
        revision="c367452f57f482fb90ca489b7b29c861dcd8c99ad74730090b7dde6e40fa599a",
        label_kind="binary",
        license="MIT",
    ),
    # El modelo por defecto hasta el ciclo M, para poder compararlo.
    "mdeberta": Candidate(
        id="mdeberta",
        model="MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7",
        revision="b5113eb38ab63efdd7f280f8c144ea8b13f978ce",
        label_kind="three-way",
        license="MIT",
    ),
    "C2": Candidate(
        id="C2",
        model="MoritzLaurer/mDeBERTa-v3-base-mnli-xnli",
        revision="8adb042d524ecd5c26d3e3ba0e3fbcf7e2d0864c",
        label_kind="three-way",
        license="MIT",
    ),
    "C4": Candidate(
        id="C4",
        model="MoritzLaurer/bge-m3-zeroshot-v2.0",
        revision="9abf1c8aaeb82a2447809c20753ed0b106b76652",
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
    "Candidate",
    "resolve_candidate",
]
