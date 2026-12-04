"""Casos construidos para la etapa verify_e2e (R08): el verificador de principio a fin.

Un caso construido une una hipótesis humana de InferES (práctica, temas 1-5)
con varios fragmentos (premisas de la misma práctica): la respuesta correcta
sale de la etiqueta humana del par y de cómo se construyó el caso, nunca de
un LLM.

Clases (kinds), una por par:

- K1 `supported`: hipótesis de un par `ent` con su propia premisa más 2
  premisas distractoras de otros temas. Se espera `supported`.
- K2 `absent`: la misma hipótesis de un par `ent` con SOLO 3 premisas
  distractoras de otros temas (nunca su propia premisa ni ninguna del mismo
  tema). Se espera NO apoyada (`unsupported` o `weak`). Riesgo residual: una
  distractora puede apoyar por azar; se mide y se publica.
- K3 `contradicted`: hipótesis de un par `cnt` con su premisa más 2
  distractoras. Se espera `contradicted` (y en ningún caso `supported`).
- K4 `neutral`: hipótesis de un par `neutral` con su premisa más 2
  distractoras. Se espera `unsupported` o `weak` (no apoyada).

Identificador estable: `r08-<id del par>-<kind>`. La mitad (`selection` o
`confirmation`) sale del hash del id del caso (`nli_data.half_of`), igual que
en el resto del ciclo. Ningún fragmento puede aparecer en las dos mitades a
nivel de par: las distractoras de un caso se sacan de la MISMA mitad que el
caso (por la mitad del id de su propio par), y la premisa que es evidencia
propia de un caso de una mitad nunca sirve de distractora en la otra.

Este módulo es puro: recibe pares ya leídos y solo construye casos, agrega
veredictos y calcula métricas. No toca red, disco ni sellados.
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass
from typing import Any, Final

from eval.phase1 import nli_data
from eval.phase1.nli_data import Pair

KINDS: Final[tuple[str, ...]] = ("K1", "K2", "K3", "K4")

CaseVerdict = str

# Semilla fija del ciclo para el muestreo y las distractoras (ver TASKS.md §2).
SEED: Final[int] = 20261204

# Cuántas distractoras lleva cada clase: con evidencia propia van 2 (3 textos
# en total, como la celda de 3 de la medida por pares); sin ella van 3.
N_WITH_OWN: Final[int] = 2
N_ABSENT: Final[int] = 3

# Muestreo de `cnt` y `neutral`: cada clase debe rondar al menos 600 casos.
TARGET_CNT: Final[int] = 650
TARGET_NEUTRAL: Final[int] = 650

# Etiqueta humana que aporta la evidencia propia de cada clase con premisa.
OWN_LABEL: Final[dict[str, str]] = {"K1": "supported", "K3": "contradicted", "K4": "unsupported"}

# Lo esperado por clase: `not-supported` vale `unsupported` o `weak`.
EXPECTED: Final[dict[str, str]] = {
    "K1": "supported",
    "K2": "not-supported",
    "K3": "contradicted",
    "K4": "not-supported",
}


@dataclass(frozen=True, slots=True)
class VerifyCase:
    """Un caso construido: hipótesis, premisas de evidencia y lo esperado."""

    case_id: str
    kind: str
    hypothesis: str
    pair_id: str
    topic: str
    evidence_pair_ids: tuple[str, ...]
    expected: str
    half: str


def case_id_of(pair_id: str, kind: str) -> str:
    """Identificador estable del caso a partir del par y la clase."""
    return f"r08-{pair_id}-{kind}"


def expected_of(kind: str) -> str:
    """Lo esperado para una clase (`supported`, `not-supported`, `contradicted`)."""
    return EXPECTED[kind]


def order_pairs(pairs: list[Pair]) -> list[Pair]:
    """Orden determinista de los pares (por id): independiente de la entrada."""
    return sorted(pairs, key=lambda pair: pair.id)


def sample_ids(ids: list[str], count: int, seed: int = SEED) -> list[str]:
    """Muestra determinista de `count` ids con la semilla fija del ciclo."""
    rng = random.Random(seed)
    picked = list(ids)
    rng.shuffle(picked)
    return picked[:count]


def own_half(pair_id: str, kind: str) -> str:
    """Mitad del caso con evidencia propia de un par (determinista)."""
    return nli_data.half_of(case_id_of(pair_id, kind))


def own_pairs_by_half(
    ent_ids: list[str], cnt_ids: list[str], neutral_ids: list[str]
) -> dict[str, set[str]]:
    """Pares que son evidencia propia en cada mitad, por id de par.

    Cada par `ent` aporta su caso K1, cada `cnt` muestreado su K3 y cada
    `neutral` muestreado su K4, cada uno en la mitad que le da el hash de su
    id de caso. El resultado dice, por mitad, qué pares no pueden servir de
    distractora en la otra mitad.
    """
    by_half: dict[str, set[str]] = {"selection": set(), "confirmation": set()}
    for pair_id in ent_ids:
        by_half[own_half(pair_id, "K1")].add(pair_id)
    for pair_id in cnt_ids:
        by_half[own_half(pair_id, "K3")].add(pair_id)
    for pair_id in neutral_ids:
        by_half[own_half(pair_id, "K4")].add(pair_id)
    return by_half


def candidates_for(
    pair: Pair,
    case_half: str,
    by_id: dict[str, Pair],
    own_other_half: set[str],
) -> list[Pair]:
    """Pares que pueden ser distractora de un caso, en orden estable.

    Solo valen pares de la misma mitad que el caso, de otro tema, con otra
    premisa y que no sean evidencia propia de la otra mitad.
    """
    out: list[Pair] = []
    for candidate in by_id.values():
        if candidate.id == pair.id:
            continue
        if candidate.topic == pair.topic:
            continue
        if candidate.premise == pair.premise:
            continue
        if nli_data.half_of(candidate.id) != case_half:
            continue
        if candidate.id in own_other_half:
            continue
        out.append(candidate)
    out.sort(key=lambda item: item.id)
    return out


def pick_distractors(candidates: list[Pair], count: int, rng: random.Random) -> list[Pair]:
    """Elige `count` distractoras distintas por premisa con el azar dado."""
    pool = list(candidates)
    rng.shuffle(pool)
    chosen: list[Pair] = []
    seen: set[str] = set()
    for candidate in pool:
        if candidate.premise in seen:
            continue
        seen.add(candidate.premise)
        chosen.append(candidate)
        if len(chosen) >= count:
            break
    if len(chosen) < count:
        raise ValueError(f"solo {len(chosen)} distractoras distintas para {count} pedidas")
    return chosen


def build_cases(
    pairs: list[Pair],
    n_cnt: int = TARGET_CNT,
    n_neutral: int = TARGET_NEUTRAL,
    seed: int = SEED,
) -> list[VerifyCase]:
    """Construye los casos K1-K4 sobre los pares de práctica.

    Usa todos los pares `ent` (K1 con evidencia propia y K2 sin ella) y una
    muestra determinista de `cnt` (K3) y `neutral` (K4). El orden de proceso
    es por id de caso y el azar solo usa `seed`: con la misma entrada sale lo
    mismo. Falla si algún caso se queda sin distractoras suficientes.
    """
    ordered = order_pairs(pairs)
    by_id = {pair.id: pair for pair in ordered}
    ent_ids = [pair.id for pair in ordered if pair.label == "supported"]
    cnt_ids = [pair.id for pair in ordered if pair.label == "contradicted"]
    neutral_ids = [pair.id for pair in ordered if pair.label == "unsupported"]
    kept_cnt = set(sample_ids(sorted(cnt_ids), min(n_cnt, len(cnt_ids)), seed))
    kept_neutral = set(sample_ids(sorted(neutral_ids), min(n_neutral, len(neutral_ids)), seed))
    own_by_half = own_pairs_by_half(ent_ids, sorted(kept_cnt), sorted(kept_neutral))
    rng = random.Random(seed)
    cases: list[VerifyCase] = []
    for pair in ordered:
        kinds: list[str] = []
        if pair.label == "supported":
            kinds = ["K1", "K2"]
        elif pair.label == "contradicted" and pair.id in kept_cnt:
            kinds = ["K3"]
        elif pair.label == "unsupported" and pair.id in kept_neutral:
            kinds = ["K4"]
        for kind in kinds:
            case_id = case_id_of(pair.id, kind)
            half = nli_data.half_of(case_id)
            other = "confirmation" if half == "selection" else "selection"
            candidates = candidates_for(pair, half, by_id, own_by_half[other])
            count = N_WITH_OWN if kind in ("K1", "K3", "K4") else N_ABSENT
            chosen = pick_distractors(candidates, count, rng)
            if kind == "K2":
                evidence = tuple(item.id for item in chosen)
            else:
                evidence = (pair.id, *(item.id for item in chosen))
            cases.append(
                VerifyCase(
                    case_id=case_id,
                    kind=kind,
                    hypothesis=pair.hypothesis,
                    pair_id=pair.id,
                    topic=pair.topic,
                    evidence_pair_ids=evidence,
                    expected=expected_of(kind),
                    half=half,
                )
            )
    cases.sort(key=lambda case: case.case_id)
    return cases


def count_by_kind_half(cases: list[VerifyCase]) -> dict[str, dict[str, int]]:
    """Casos por clase y mitad (para el informe)."""
    counts: dict[str, dict[str, int]] = {
        kind: {"selection": 0, "confirmation": 0} for kind in KINDS
    }
    for case in cases:
        counts[case.kind][case.half] += 1
    return counts


def needed_premises(cases: list[VerifyCase], by_id: dict[str, Pair]) -> list[tuple[str, str]]:
    """Premisas únicas que hay que ingerir: (id de par, texto), orden estable."""
    seen: set[str] = set()
    out: list[tuple[str, str]] = []
    for case in cases:
        for pair_id in case.evidence_pair_ids:
            if pair_id in seen:
                continue
            seen.add(pair_id)
            out.append((pair_id, by_id[pair_id].premise))
    out.sort(key=lambda item: item[0])
    return out


def case_verdict(claim_verdicts: list[str]) -> CaseVerdict:
    """Agrega los veredictos por frase de `/verify` a un veredicto del caso.

    Con una sola frase (lo habitual: cada hipótesis es una frase) es la
    identidad. Con varias: apoyo solo si TODAS apoyan; si no, contradicción
    si alguna contradice sin apoyo; si no, `weak` si alguna lo es; si no,
    `unsupported`. Es la misma prioridad que la ruta del servicio.
    """
    if not claim_verdicts:
        raise ValueError("un caso necesita al menos una frase puntuada")
    for verdict in claim_verdicts:
        if verdict not in nli_data.VERDICTS:
            raise ValueError(f"veredicto inválido: {verdict!r}")
    if all(verdict == "supported" for verdict in claim_verdicts):
        return "supported"
    if any(verdict == "supported" for verdict in claim_verdicts):
        return "weak"
    if any(verdict == "contradicted" for verdict in claim_verdicts):
        return "contradicted"
    if any(verdict == "weak" for verdict in claim_verdicts):
        return "weak"
    return "unsupported"


def rate_with_wilson(successes: int, trials: int) -> dict[str, float]:
    """Tasa con intervalo de Wilson al 95 % (redondeo a 4 decimales)."""
    low, high = nli_data.wilson(successes, trials)
    return {
        "n": float(trials),
        "rate": round(successes / trials, 4) if trials else 0.0,
        "wilson_lo": round(low, 4),
        "wilson_hi": round(high, 4),
    }


def summarize(cases: list[VerifyCase], verdicts: dict[str, str]) -> dict[str, Any]:
    """Métricas por programa sobre casos ya puntuados.

    FS (respaldo falso): parte de K2+K4 (+K3 como "no apoyada") que el
    servicio contesta `supported`. Recall de apoyo: parte de K1 contestada
    `supported`. Recall de contradicción: parte de K3 contestada
    `contradicted`. Cada tasa lleva n e intervalo de Wilson, en total y por
    mitad. Los casos sin veredicto se cuentan aparte y no entran en tasas.
    """
    missing = [case.case_id for case in cases if case.case_id not in verdicts]
    scored = [case for case in cases if case.case_id in verdicts]
    by_half: dict[str, dict[str, Any]] = {}
    for half in nli_data.HALVES:
        group = [case for case in scored if case.half == half]
        by_half[half] = _summarize_group(group, verdicts)
    total: dict[str, object] = _summarize_group(scored, verdicts)
    counts = count_by_kind_half(cases)
    return {
        "total": total,
        "by_half": by_half,
        "counts": counts,
        "n_cases": len(cases),
        "n_scored": len(scored),
        "n_missing": len(missing),
    }


def _summarize_group(cases: list[VerifyCase], verdicts: dict[str, str]) -> dict[str, Any]:
    """Tasas de un grupo de casos (total o una mitad)."""
    k1 = [case for case in cases if case.kind == "K1"]
    k3 = [case for case in cases if case.kind == "K3"]
    neg = [case for case in cases if case.kind in ("K2", "K4", "K3")]
    fs_hits = sum(1 for case in neg if verdicts[case.case_id] == "supported")
    recall_hits = sum(1 for case in k1 if verdicts[case.case_id] == "supported")
    contra_hits = sum(1 for case in k3 if verdicts[case.case_id] == "contradicted")
    not_supported_hits = sum(1 for case in k3 if verdicts[case.case_id] != "supported")
    return {
        "n": len(cases),
        "n_k1": len(k1),
        "n_k3": len(k3),
        "n_not_supported": len(neg),
        "false_support": rate_with_wilson(fs_hits, len(neg)),
        "recall_support": rate_with_wilson(recall_hits, len(k1)),
        "recall_contradicted": rate_with_wilson(contra_hits, len(k3)),
        "k3_not_supported": rate_with_wilson(not_supported_hits, len(k3)),
        "verdict_counts": dict(Counter(verdicts[case.case_id] for case in cases)),
    }


__all__ = [
    "EXPECTED",
    "KINDS",
    "N_ABSENT",
    "N_WITH_OWN",
    "OWN_LABEL",
    "SEED",
    "TARGET_CNT",
    "TARGET_NEUTRAL",
    "CaseVerdict",
    "VerifyCase",
    "build_cases",
    "candidates_for",
    "case_id_of",
    "case_verdict",
    "count_by_kind_half",
    "expected_of",
    "needed_premises",
    "order_pairs",
    "own_half",
    "own_pairs_by_half",
    "pick_distractors",
    "rate_with_wilson",
    "sample_ids",
    "summarize",
]
