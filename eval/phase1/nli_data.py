"""Selección congelada, distractores, veredicto y métricas NLI (C03).

La cifra principal usa 4.602 pares de ``train.csv`` de InferES (temas 1-5,
premisa e hipótesis no vacías, en el orden del fichero, sin deduplicar) y la
principal filtra ``Anno_Type != "Automated"`` (3.124 pares). Las etiquetas se
traducen con ``LABELS``. Este módulo no importa cargadores de conjuntos: solo
trabaja sobre filas ya leídas, así que el cálculo en el contenedor puede
importarlo sin romper la regla de sitio de cálculo.

Distractores (algoritmo exacto del plan): ``P`` es la lista seleccionada en su
orden (incluye ``Automated``), ``n = len(P) = 4602``, ``id`` es la columna
``ID`` y ``t`` es ``Topic``.
"""

from __future__ import annotations

import hashlib
import math
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Final, Literal

LABELS: Final[dict[str, str]] = {
    "neutral": "unsupported",
    "ent": "supported",
    "cnt": "contradicted",
}
TOPICS: Final[frozenset[str]] = frozenset({"1", "2", "3", "4", "5"})

EXPECTED_TOTAL: Final[int] = 4602
EXPECTED_PRINCIPAL: Final[int] = 3124

EXPECTED_VECTORS: Final[dict[str, tuple[str, ...]]] = {
    "1968": ("2428", "5511", "4367", "2559"),
    "2148": ("4488", "793", "632", "93"),
}

Verdict = Literal["supported", "weak", "unsupported", "contradicted"]
VERDICTS: Final[tuple[str, ...]] = ("supported", "weak", "unsupported", "contradicted")

# Segunda prueba EU (V03): afirmaciones sobre documentos reales en español,
# revisadas a mano (F02). Una fila por afirmación, no por caso: el
# identificador une caso y posición (`<caso>#<n>`).
# `EU_TEST_NAME` solo existe para rechazar el sellado sin abrirlo jamás:
# ningún código de este módulo (ni de la etapa) lo lee ni lo lista.
EU_DEV_FILENAME: Final[str] = "eu_nli_dev.yaml"
EU_TEST_NAME: Final[str] = "eu_nli_test.yaml"
EU_EXPECTED_CLAIMS: Final[int] = 233
EU_LABELS: Final[frozenset[str]] = frozenset({"supported", "contradicted", "unsupported"})

# Celdas de B1 (ciclo M, DECISIONS.md §3.65), medidas en Skynet
# 20261210T171413-d89dbb63 con los umbrales 0,80116 y 0,52055. B1 es de dos
# clases: la columna `contradicted` vale 0. Es una foto de regresión, no una nota:
# B1 se entrenó con parte de los temas 1 a 5 de InferES, que son estos pares.
EXPECTED_CELLS: Final[dict[int, dict[str, tuple[int, int, int, int]]]] = {
    1: {
        "supported": (1027, 171, 145, 0),
        "unsupported": (18, 27, 181, 0),
        "contradicted": (52, 94, 1409, 0),
    },
    3: {
        "supported": (1027, 171, 145, 0),
        "unsupported": (18, 28, 180, 0),
        "contradicted": (52, 95, 1408, 0),
    },
    5: {
        "supported": (1027, 171, 145, 0),
        "unsupported": (18, 29, 179, 0),
        "contradicted": (52, 96, 1407, 0),
    },
}
CELL_TOLERANCE: Final[int] = 5

FALSE_SUPPORT_MAX: Final[float] = 0.05
FALSE_SUPPORT_WILSON_MAX: Final[float] = 0.10
SUPPORT_RECALL_MIN: Final[float] = 0.50


HALVES: Final[tuple[str, str]] = ("selection", "confirmation")


@dataclass(frozen=True, slots=True)
class Pair:
    """Un par premisa-hipótesis con su etiqueta humana y su procedencia."""

    id: str
    premise: str
    hypothesis: str
    label: str
    topic: str
    anno: str


def select_pairs(rows: Iterable[Mapping[str, str]]) -> list[Pair]:
    """Aplica la selección congelada: temas 1-5, textos no vacíos, orden dado."""
    selected: list[Pair] = []
    for row in rows:
        topic = str(row.get("Topic", ""))
        if topic not in TOPICS:
            continue
        premise = str(row.get("Premise", ""))
        hypothesis = str(row.get("Hypothesis", ""))
        if not premise.strip() or not hypothesis.strip():
            continue
        raw_label = str(row.get("Label", ""))
        if raw_label not in LABELS:
            raise ValueError(f"etiqueta desconocida: {raw_label!r}")
        selected.append(
            Pair(
                id=str(row.get("ID", "")),
                premise=premise,
                hypothesis=hypothesis,
                label=LABELS[raw_label],
                topic=topic,
                anno=str(row.get("Anno_Type", "")),
            )
        )
    return selected


def principal_only(pairs: list[Pair]) -> list[Pair]:
    """Filtra la cifra principal: todo lo que no sea ``Automated``."""
    return [pair for pair in pairs if pair.anno != "Automated"]


def half_of(pair_id: str) -> str:
    """Mitad determinista de un par por el hash de su id.

    ``selection`` elige el umbral y ``confirmation`` lo confirma, con la misma
    regla vigente (suelo de recall 0,50). El reparto usa el hash SHA-256 del
    identificador, así que no depende del orden de la lista y es estable entre
    ejecuciones y modelos.
    """
    digest = hashlib.sha256(pair_id.encode("utf-8")).hexdigest()
    return "selection" if int(digest, 16) % 2 == 0 else "confirmation"


def split_halves(pairs: list[Pair]) -> dict[str, list[Pair]]:
    """Reparte los pares en las dos mitades por hash del id."""
    halves: dict[str, list[Pair]] = {"selection": [], "confirmation": []}
    for pair in pairs:
        halves[half_of(pair.id)].append(pair)
    return halves


def distractors(ordered: list[Pair], pair: Pair, texts: int = 5) -> list[Pair]:
    """Devuelve ``[p] + elegidos[:textos-1]`` con el algoritmo exacto del plan."""
    if texts < 1:
        raise ValueError("los textos deben ser al menos 1")
    total = len(ordered)
    index = int(hashlib.sha256(pair.id.encode()).hexdigest(), 16) % total
    chosen: list[Pair] = []
    while len(chosen) < 4:
        candidate = ordered[index % total]
        index += 37
        while candidate.topic == pair.topic or candidate.premise in [c.premise for c in chosen]:
            candidate = ordered[index % total]
            index += 1
        chosen.append(candidate)
    return [pair, *chosen[: texts - 1]]


def apply_verdict(
    entailment: float,
    contradiction: float,
    supported: float = 0.75,
    weak: float = 0.5,
    contradiction_threshold: float = 0.75,
    conflict_margin: float = 0.15,
) -> Verdict:
    """Aplica la regla de veredicto de ``/verify`` sobre dos máximos.

    La contradicción sobre su umbral gana, salvo que el apoyo supere su umbral
    y aventaje a la contradicción en el margen de conflicto. Es la misma
    precedencia que la ruta del servicio. El redondeo a nueve decimales evita
    que el ruido de coma flotante decida el empate exacto.
    """
    gap = round(entailment - contradiction, 9)
    support_wins = entailment >= supported and gap >= conflict_margin
    if contradiction >= contradiction_threshold and not support_wins:
        return "contradicted"
    if entailment >= supported:
        return "supported"
    if entailment >= weak:
        return "weak"
    return "unsupported"


def baseline_shape(hypothesis: str) -> Verdict:
    """Línea base trivial solo con la forma de la frase, sin su contenido.

    Usa el número de palabras de la hipótesis: corta, media o larga. Si las
    etiquetas humanas se pudieran adivinar por la longitud, esta línea base
    lo mostraría y la cifra principal quedaría bajo sospecha de fuga.
    """
    words = len(hypothesis.split())
    if words <= 6:
        return "supported"
    if words <= 12:
        return "unsupported"
    return "contradicted"


def wilson(successes: int, trials: int, z: float = 1.96) -> tuple[float, float]:
    """Intervalo de Wilson al 95 % para una proporción."""
    if trials <= 0:
        return (0.0, 1.0)
    center = (successes + z * z / 2.0) / (trials + z * z)
    half = z * math.sqrt(successes * (trials - successes) / trials + z * z / 4.0) / (trials + z * z)
    return (max(0.0, center - half), min(1.0, center + half))


def confusion(rows: list[dict[str, str]], key: str) -> dict[str, Counter[str]]:
    """Cuenta veredictos por etiqueta humana para una clave de veredicto."""
    matrix: dict[str, Counter[str]] = {
        "supported": Counter(),
        "unsupported": Counter(),
        "contradicted": Counter(),
    }
    for row in rows:
        human = row["y"]
        if human in matrix:
            matrix[human][str(row[key])] += 1
    return matrix


def quality_refs(matrix: dict[str, Counter[str]]) -> dict[str, float]:
    """Referencias diagnósticas sobre la matriz de 1 texto (cifra principal)."""
    n_sup = sum(matrix["supported"].values())
    n_uns = sum(matrix["unsupported"].values())
    n_con = sum(matrix["contradicted"].values())
    false_support_n = matrix["contradicted"]["supported"] + matrix["unsupported"]["supported"]
    false_support_d = n_con + n_uns
    false_support = false_support_n / false_support_d if false_support_d else 0.0
    _, wilson_hi = wilson(false_support_n, false_support_d)
    recall_support = matrix["supported"]["supported"] / n_sup if n_sup else 0.0
    return {
        "false_support": false_support,
        "false_support_wilson_hi": wilson_hi,
        "recall_support": recall_support,
    }


def quality_errors(refs: dict[str, float]) -> list[str]:
    """Traduce las referencias a una lista de incumplimientos (vacía si cumple)."""
    errors: list[str] = []
    if refs["false_support"] > FALSE_SUPPORT_MAX:
        errors.append(f"respaldo falso {refs['false_support']:.3f} supera {FALSE_SUPPORT_MAX:.2f}")
    if refs["false_support_wilson_hi"] > FALSE_SUPPORT_WILSON_MAX:
        errors.append(
            f"Wilson superior {refs['false_support_wilson_hi']:.3f} supera "
            f"{FALSE_SUPPORT_WILSON_MAX:.2f}"
        )
    if refs["recall_support"] < SUPPORT_RECALL_MIN:
        errors.append(f"recall de apoyo {refs['recall_support']:.3f} bajo {SUPPORT_RECALL_MIN:.2f}")
    return errors


def cell_mismatches(
    matrix: dict[str, Counter[str]],
    key: int,
    tolerance: int = CELL_TOLERANCE,
) -> list[str]:
    """Compara cada celda con la esperada (±``tolerance`` casos)."""
    expected = EXPECTED_CELLS[key]
    mismatches: list[str] = []
    for human in ("supported", "unsupported", "contradicted"):
        for verdict, want in zip(VERDICTS, expected[human], strict=True):
            got = matrix[human][verdict]
            if abs(got - want) > tolerance:
                mismatches.append(
                    f"{key} textos {human}/{verdict}: {got} frente a {want} ±{tolerance}"
                )
    return mismatches


@dataclass(frozen=True, slots=True)
class EuPair:
    """Una afirmación EU de desarrollo con su premisa y su documento."""

    id: str
    premise: str
    hypothesis: str
    label: str
    document_id: str


def _eu_claim_id(case_id: str, index: int) -> str:
    """Identificador de fila EU: caso más posición de la afirmación."""
    return f"{case_id}#{index}"


def select_eu_pairs(cases: object) -> list[EuPair]:
    """Aplica la selección EU congelada: solo `dev`, 233 afirmaciones.

    Falla cerrado si algún caso trae otro `split`, si una etiqueta no es
    `supported`, `contradicted` o `unsupported`, o si el total de
    afirmaciones no es 233.
    """
    if not isinstance(cases, list):
        raise ValueError("EU dev debe ser una lista de casos")
    pairs: list[EuPair] = []
    for case in cases:
        if not isinstance(case, dict):
            raise ValueError("EU dev tiene un caso sin formato de diccionario")
        case_id = case.get("id")
        split = case.get("split")
        if split != "dev":
            raise ValueError(f"EU dev solo admite split dev, caso {case_id!r}: {split!r}")
        premise = case.get("premise")
        document_id = case.get("document_id")
        if not isinstance(premise, str) or not premise.strip():
            raise ValueError(f"EU dev {case_id!r} necesita una premisa no vacía")
        if not isinstance(document_id, str) or not document_id:
            raise ValueError(f"EU dev {case_id!r} necesita document_id")
        claims = case.get("claims")
        if not isinstance(claims, list) or not claims:
            raise ValueError(f"EU dev {case_id!r} necesita afirmaciones no vacías")
        for index, claim in enumerate(claims):
            if not isinstance(claim, dict):
                raise ValueError(f"EU dev {case_id!r} tiene una afirmación ilegible")
            label = claim.get("label")
            if label not in EU_LABELS:
                raise ValueError(f"EU dev {case_id!r}#{index}: etiqueta {label!r} inválida")
            text = claim.get("text")
            if not isinstance(text, str) or not text.strip():
                raise ValueError(f"EU dev {case_id!r}#{index} tiene una afirmación vacía")
            pairs.append(
                EuPair(
                    id=_eu_claim_id(str(case_id), index),
                    premise=premise,
                    hypothesis=text,
                    label=str(label),
                    document_id=document_id,
                )
            )
    if len(pairs) != EU_EXPECTED_CLAIMS:
        raise ValueError(f"EU dev trae {len(pairs)} afirmaciones frente a {EU_EXPECTED_CLAIMS}")
    return pairs


def load_eu_dev(path: object) -> list[EuPair]:
    """Lee el yaml EU de desarrollo y devuelve sus 233 pares.

    Rechaza el sellado por su nombre antes de abrir nada: el fichero de
    test nunca se lee, ni siquiera para comprobarlo.
    """
    from pathlib import Path as _Path

    if not isinstance(path, _Path):
        path = _Path(str(path))
    if path.name == EU_TEST_NAME:
        raise ValueError(f"sellado {EU_TEST_NAME}: ni abrir ni evaluar")
    import yaml as _yaml  # type: ignore[import-untyped]

    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"no se pudo leer EU dev en {path}: {exc}") from exc
    try:
        cases = _yaml.safe_load(raw)
    except Exception as exc:
        raise ValueError(f"EU dev ilegible en {path}: {exc}") from exc
    return select_eu_pairs(cases)


def summarize_eu(
    rows: list[dict[str, str]],
    supported: float,
    weak: float,
    contradiction_threshold: float,
    conflict_margin: float,
) -> dict[str, float]:
    """FS y recall EU con Wilson sobre filas ya puntuadas (un texto).

    `rows` lleva `y` (etiqueta humana), `e` y `c` (máximos del verificador).
    """
    scored = [
        {
            "y": row["y"],
            "v": apply_verdict(
                float(row["e"]),
                float(row["c"]),
                supported,
                weak,
                contradiction_threshold,
                conflict_margin,
            ),
        }
        for row in rows
    ]
    matrix = confusion(scored, "v")
    refs = quality_refs(matrix)
    false_n = matrix["contradicted"]["supported"] + matrix["unsupported"]["supported"]
    false_d = sum(matrix["contradicted"].values()) + sum(matrix["unsupported"].values())
    low, high = wilson(false_n, false_d)
    return {
        "n": float(len(rows)),
        "fs": refs["false_support"],
        "recall": refs["recall_support"],
        "wilson_lo": low,
        "wilson_hi": high,
    }


__all__ = [
    "CELL_TOLERANCE",
    "EU_DEV_FILENAME",
    "EU_EXPECTED_CLAIMS",
    "EU_LABELS",
    "EU_TEST_NAME",
    "EXPECTED_CELLS",
    "EXPECTED_PRINCIPAL",
    "EXPECTED_TOTAL",
    "EXPECTED_VECTORS",
    "FALSE_SUPPORT_MAX",
    "FALSE_SUPPORT_WILSON_MAX",
    "HALVES",
    "LABELS",
    "SUPPORT_RECALL_MIN",
    "TOPICS",
    "VERDICTS",
    "EuPair",
    "Pair",
    "Verdict",
    "apply_verdict",
    "baseline_shape",
    "cell_mismatches",
    "confusion",
    "distractors",
    "half_of",
    "load_eu_dev",
    "principal_only",
    "quality_errors",
    "quality_refs",
    "select_eu_pairs",
    "select_pairs",
    "split_halves",
    "summarize_eu",
    "wilson",
]
