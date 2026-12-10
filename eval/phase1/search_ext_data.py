"""Motor reutilizable del examen de búsqueda sobre conjuntos externos (R03 y más).

Un examen de búsqueda mide si el buscador encuentra el documento correcto
entre cientos de miles de candidatos, con juicios de relevancia hechos por
personas (no por un LLM: la nota la calcula un programa). R03 lo usa con
MIRACL-es `dev`; R04 (MLDR-es) y R06 (UniDoc-Bench) reutilizarán este mismo
motor con otro adaptador, así que lo específico de cada conjunto vive fuera
de aquí (en `search_ext.py`).

Vocabulario usado aquí:

- ``recall@k``: fracción de preguntas donde algún documento relevante aparece
  entre los k primeros resultados.
- ``MRR@10`` (rango recíproco medio): media de 1/posición del primer acierto
  entre los 10 primeros; 0 si no hay acierto. Premia que salga arriba.
- ``nDCG@10``: como el recall, pero pesa cada acierto por su nota de
  relevancia (gain graduado: una nota 3 vale más que una nota 1) y por su
  posición (más arriba vale más), normalizado entre 0 y 1 contra el orden
  ideal. Con notas binarias (0/1) equivale al nDCG habitual.
- ``tenant``: espacio de una aplicación cliente. ``owner_id``: subespacio de
  un usuario final dentro de ese tenant.

Este módulo es puro: no importa cargadores de conjuntos ni el servicio, así
que el cálculo dentro del contenedor puede importarlo sin romper la regla de
sitio de cálculo. Solo usa la biblioteca estándar y `nli_data`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Final
from uuid import NAMESPACE_OID, UUID, uuid5

from eval.phase1.nli_data import half_of, wilson

# Semilla fija de los distractores (un número que fija el azar): con la misma
# semilla sale siempre la misma lista, así que dos ejecuciones miden lo mismo.
SEARCH_EXT_SEED: Final[int] = 20261204
# Tamaño fijo del examen completo (TASKS.md §2): 2.976 relevantes + 330.357 de
# relleno = 333.333 pasajes.
FULL_N_DISTRACTORS: Final[int] = 330357
FULL_N_CORPUS: Final[int] = 333333
# Señuelos de aislamiento: copias de 200 relevantes con un marcador único
# añadido, más 200 pasajes de ruido, en otro tenant y en otro dueño.
N_MARKED_DECOYS: Final[int] = 200
N_NOISE_DECOYS: Final[int] = 200
# Consultas repetidas como tenant B para probar que B nunca ve lo de A.
N_B_PROBES: Final[int] = 50
# Marcador único de los señuelos: no existe en el corpus real.
DECOY_MARKER: Final[str] = "ragmurdecoy7f3a9c"

CANDIDATES: Final[int] = 30
TOP_K: Final[int] = 10
RECALL_AT: Final[tuple[int, ...]] = (5, 10, 30)
MRR_CUTOFF: Final[int] = 10
NDCG_K: Final[int] = 10
PROGRESS_EVERY: Final[int] = 100

STAGES_4: Final[tuple[str, ...]] = ("dense", "bm25", "fusion", "rerank")
HALVES: Final[tuple[str, str]] = ("selection", "confirmation")

EXAM_OWNER: Final[str] = "o1"
OTHER_OWNER: Final[str] = "o2"

SEARCH_MIRACL_DATE: Final[str] = "2026-12-04"
# Fecha de los informes de la etapa `search_mldr` (R04, MLDR-es).
SEARCH_MLDR_DATE: Final[str] = "2026-12-04"

# Espacio de nombres de los identificadores deterministas: el mismo pasaje da
# siempre el mismo UUID, así que reingerir en un Qdrant nuevo es idempotente
# (sobrescribe lo mismo en lugar de duplicar).
_UUID_NS: Final[UUID] = uuid5(NAMESPACE_OID, "ragmur-search-ext-v1")

ENV_DISTRACTORS: Final[str] = "RAGMUR_SEARCH_EXT_DISTRACTORS"
ENV_QUERIES: Final[str] = "RAGMUR_SEARCH_EXT_QUERIES"


@dataclass(frozen=True, slots=True)
class ExtOptions:
    """Opciones del examen: cuántos distractores y cuántas consultas.

    Sin variables de entorno es el examen COMPLETO (648 consultas y 330.357
    distractores). Con ellas se recorta para el humo (smoke): p. ej.
    `RAGMUR_SEARCH_EXT_DISTRACTORS=3000` y `RAGMUR_SEARCH_EXT_QUERIES=60`.
    """

    n_distractors: int
    max_queries: int  # 0 significa todas las consultas


def read_options(env: dict[str, str] | None = None) -> ExtOptions:
    """Lee las opciones desde el entorno (inyectable para los tests)."""
    source = os.environ if env is None else env
    raw_distractors = source.get(ENV_DISTRACTORS, "").strip()
    raw_queries = source.get(ENV_QUERIES, "").strip()
    try:
        n_distractors = int(raw_distractors) if raw_distractors else FULL_N_DISTRACTORS
        max_queries = int(raw_queries) if raw_queries else 0
    except ValueError as exc:
        raise ValueError(f"opción {ENV_DISTRACTORS}/{ENV_QUERIES} no entera") from exc
    if n_distractors < 0 or max_queries < 0:
        raise ValueError("las opciones del examen no pueden ser negativas")
    return ExtOptions(n_distractors=n_distractors, max_queries=max_queries)


def is_smoke(options: ExtOptions) -> bool:
    """Dice si las opciones recortan el examen completo (humo, no final)."""
    return options.n_distractors != FULL_N_DISTRACTORS or options.max_queries != 0


def uuid_for_doc(doc_id: str) -> UUID:
    """UUID determinista de un pasaje del examen (su documento)."""
    return uuid5(_UUID_NS, f"doc:{doc_id}")


def uuid_for_chunk(doc_id: str) -> UUID:
    """UUID determinista del único fragmento de un pasaje del examen."""
    return uuid5(_UUID_NS, f"chunk:{doc_id}")


def uuid_for_decoy(doc_id: str, space: str) -> UUID:
    """UUID determinista de un señuelo: distinto del examen y por espacio.

    `space` es `"B"` (tenant B) o `"Ao2"` (tenant A, dueño o2). Los señuelos
    nunca comparten UUID con el examen ni entre espacios: un punto de Qdrant
    es global por id, así que reutilizar uno mezclaría tenants al
    sobrescribirse.
    """
    if space not in ("B", "Ao2"):
        raise ValueError(f"espacio de señuelo inválido: {space!r}")
    return uuid5(_UUID_NS, f"decoy:{space}:{doc_id}")


def uuid_for_point(doc_id: str, ordinal: int) -> UUID:
    """UUID determinista de un punto: reingerir sobrescribe, no duplica."""
    return uuid5(_UUID_NS, f"point:{doc_id}:{ordinal}")


def uuid_for_decoy_point(doc_id: str, space: str, ordinal: int) -> UUID:
    """UUID determinista de un punto señuelo, distinto por espacio.

    Los puntos son globales por id y el `update_filter` de la escritura no
    deja sobrescribir entre espacios: el señuelo necesita sus propios ids
    (nunca los del examen ni los del otro espacio).
    """
    if space not in ("B", "Ao2"):
        raise ValueError(f"espacio de señuelo inválido: {space!r}")
    return uuid5(_UUID_NS, f"decoy-point:{space}:{doc_id}:{ordinal}")


def passage_text(title: str, text: str) -> str:
    """Texto indexable de un pasaje: título más cuerpo."""
    title = title.strip()
    if title:
        return f"{title}\n\n{text}"
    return text


def decoy_text(text: str) -> str:
    """Copia señuelo: el mismo texto con el marcador único añadido."""
    return f"{text}\n\n{DECOY_MARKER}"


def contains_marker(text: str) -> bool:
    """Dice si un texto trae el marcador de señuelo."""
    return DECOY_MARKER in text


@dataclass(frozen=True, slots=True)
class ExamCase:
    """Una pregunta del examen con sus relevantes y sus notas (grades)."""

    case_id: str
    query: str
    relevant: tuple[str, ...]
    grades: tuple[int, ...]
    half: str


def make_case(case_id: str, query: str, grades: dict[str, int]) -> ExamCase:
    """Construye un caso con su mitad (hash del id, como `nli_data`)."""
    ordered = sorted(grades)
    return ExamCase(
        case_id=case_id,
        query=query,
        relevant=tuple(ordered),
        grades=tuple(int(grades[doc]) for doc in ordered),
        half=half_of(case_id),
    )


@dataclass(frozen=True, slots=True)
class ExamSubset:
    """Subconjunto fijo del examen: casos, corpus, señuelos y ruido."""

    cases: tuple[ExamCase, ...]
    corpus_ids: tuple[str, ...]
    marked_ids: tuple[str, ...]
    noise_ids: tuple[str, ...]


def build_subset(
    cases: list[ExamCase],
    all_ids: set[str],
    n_distractors: int,
    seed: int,
    max_queries: int,
) -> ExamSubset:
    """Elige consultas, distractores, señuelos y ruido de forma determinista.

    - Consultas: las `max_queries` primeras en el orden dado (0 = todas).
    - Corpus: unión de relevantes de esas consultas más `n_distractors` de
      relleno muestreados de todos los ids menos los relevantes.
    - Señuelos: los 200 primeros relevantes ordenados (o menos si no hay).
    - Ruido: 200 pasajes fuera del corpus del examen.
    Falla con `ValueError` si falta algo, nunca devuelve una lista corta en
    silencio. No lee disco: todo entra por argumentos (testeable con datos
    inventados).
    """
    if max_queries < 0 or n_distractors < 0:
        raise ValueError("consultas y distractores no pueden ser negativos")
    selected = list(cases[:max_queries]) if max_queries else list(cases)
    if not selected:
        raise ValueError("el examen no tiene consultas")
    relevant: set[str] = set()
    for case in selected:
        if not case.relevant:
            raise ValueError(f"la consulta {case.case_id} no tiene relevantes")
        relevant.update(case.relevant)
    distractors = _sample_sorted(all_ids - relevant, n_distractors, seed)
    corpus = tuple(sorted(relevant) + distractors)
    marked = tuple(sorted(relevant)[:N_MARKED_DECOYS])
    rest = all_ids - set(corpus)
    noise = tuple(_sample_sorted(rest, min(N_NOISE_DECOYS, len(rest)), seed + 1))
    return ExamSubset(cases=tuple(selected), corpus_ids=corpus, marked_ids=marked, noise_ids=noise)


def _sample_sorted(pool: set[str], n: int, seed: int) -> list[str]:
    """Elige `n` ids de un conjunto, determinista para la misma semilla.

    Mismo algoritmo y misma semilla que el muestreador de subconjuntos del
    ciclo (ordenar y muestrear con `random.Random`): el orden de entrada no
    importa. Vive aquí (duplicado a propósito) para que este módulo puro no
    importe cargadores: el contenedor de cálculo no lleva datos externos.
    """
    import random as _random

    if n < 0:
        raise ValueError(f"n negativo: {n}")
    ordered = sorted(pool)
    if n > len(ordered):
        raise ValueError(f"piden {n} distractores y solo hay {len(ordered)} candidatos")
    return _random.Random(seed).sample(ordered, n)


def dedup(ranked: list[str]) -> list[str]:
    """Quita duplicados conservando el primer orden (empates del buscador)."""
    seen: set[str] = set()
    out: list[str] = []
    for doc_id in ranked:
        if doc_id not in seen:
            seen.add(doc_id)
            out.append(doc_id)
    return out


def group_chunks_to_docs(chunk_docs: list[str]) -> list[str]:
    """Agrupa aciertos de fragmentos por documento (regla de nivel documento).

    Cada documento largo se trocea en varios fragmentos y cada fragmento
    puntúa por separado; la lista de entrada trae un docid por fragmento en
    orden de puntuación (mejor fragmento primero). El puesto de un documento
    es el de su MEJOR fragmento: se quitan duplicados conservando la primera
    aparición, igual que `dedup`. Un documento ausente de la lista no puntúa
    (no se inventa ningún puesto).
    """
    return dedup(chunk_docs)


def section_key(doc_id: str, ordinal: int) -> str:
    """Id de una sección del examen: `<doc>#<n>` (n empieza en 0)."""
    return f"{doc_id}#{ordinal}"


def section_slices(text: str, ends: list[int]) -> list[tuple[int, str]]:
    """Parte un texto en secciones contiguas por sus finales acumulados.

    `ends` trae el final (exclusivo) de cada sección, en orden creciente, y
    el último debe ser `len(text)`: así las secciones cubren el texto entero
    sin huecos ni solapes y el troceador real no pierde ni duplica nada.
    Devuelve `(n, texto)` por sección. Falla con `ValueError` si los finales
    no cubren el texto o no crecen, o si una sección queda vacía.
    """
    if not ends or ends[-1] != len(text):
        raise ValueError("los finales de sección no cubren el texto")
    out: list[tuple[int, str]] = []
    start = 0
    for ordinal, end in enumerate(ends):
        if end <= start:
            raise ValueError(f"sección {ordinal} vacía o desordenada")
        out.append((ordinal, text[start:end]))
        start = end
    return out


def recall_at_k(ranked: list[str], relevant: set[str], k: int) -> float:
    """Fracción de relevantes entre los k primeros (0 si no hay relevantes)."""
    if not relevant:
        return 1.0
    found = sum(1 for doc_id in dedup(ranked)[:k] if doc_id in relevant)
    return found / len(relevant)


def rr_at(ranked: list[str], relevant: set[str], cutoff: int) -> float:
    """1/posición del primer acierto hasta el corte; 0 si no hay."""
    for position, doc_id in enumerate(dedup(ranked)[:cutoff], 1):
        if doc_id in relevant:
            return 1.0 / position
    return 0.0


def dcg_at_k(ranked: list[str], grades: dict[str, int], k: int) -> float:
    """Ganancia graduada descontada: (2^nota-1)/log2(pos+1) hasta k."""
    import math as _math

    total = 0.0
    for position, doc_id in enumerate(dedup(ranked)[:k], 1):
        grade = int(grades.get(doc_id, 0))
        if grade > 0:
            total += (2.0**grade - 1.0) / _math.log2(position + 1)
    return total


def ndcg_at_k(ranked: list[str], grades: dict[str, int], k: int = NDCG_K) -> float:
    """nDCG@k: DCG contra el orden ideal (notas de mayor a menor)."""
    ideal = sorted(grades.values(), reverse=True)[:k]
    import math as _math

    best = sum(
        (2.0**grade - 1.0) / _math.log2(position + 1) for position, grade in enumerate(ideal, 1)
    )
    if best <= 0.0:
        return 1.0
    return dcg_at_k(ranked, grades, k) / best


def percentile(sorted_values: list[float], fraction: float) -> float:
    """Percentil por rango más cercano sobre valores ya ordenados."""
    if not sorted_values:
        return 0.0
    index = min(len(sorted_values) - 1, int(fraction * len(sorted_values)))
    return sorted_values[index]


def rate_with_wilson(hits: int, trials: int) -> dict[str, Any]:
    """Tasa con intervalo de Wilson al 95 % (proporciones)."""
    low, high = wilson(hits, trials)
    return {
        "rate": round(hits / trials, 4) if trials else 0.0,
        "n": trials,
        "wilson_lo": round(low, 4),
        "wilson_hi": round(high, 4),
    }


def summarize_rows(
    rows: list[dict[str, Any]],
    grades_by_case: dict[str, dict[str, int]],
    halves_by_case: dict[str, str],
    ats: tuple[int, ...] = RECALL_AT,
) -> dict[str, Any]:
    """Agrega filas puntuadas en métricas por etapa y por mitad.

    Cada fila trae listas ordenadas de ids por etapa (`dense`, `bm25`,
    `fusion`, `rerank`). Las proporciones (recall) llevan intervalo de
    Wilson; MRR y nDCG son medias sin intervalo. `halves_by_case` da
    `selection` o `confirmation` por consulta. `ats` fija los cortes del
    recall (por defecto 5/10/30; MLDR-es añade el 1, que con un solo positivo
    por pregunta equivale al acierto hit@1).
    """
    summary: dict[str, Any] = {"stages": {}, "n_cases": len(rows)}
    for stage in STAGES_4:
        per_half: dict[str, Any] = {}
        for half in (*HALVES, "all"):
            subset = [
                row for row in rows if half == "all" or halves_by_case.get(str(row["id"])) == half
            ]
            recalls: dict[str, Any] = {}
            for k in ats:
                hits = sum(
                    1
                    for row in subset
                    if set(grades_by_case.get(str(row["id"]), {}))
                    & set(dedup(list(row.get(stage, [])))[:k])
                )
                recalls[f"@{k}"] = rate_with_wilson(hits, len(subset))
            mrr_values = [
                rr_at(
                    list(row.get(stage, [])),
                    set(grades_by_case.get(str(row["id"]), {})),
                    MRR_CUTOFF,
                )
                for row in subset
            ]
            ndcg_values = [
                ndcg_at_k(list(row.get(stage, [])), grades_by_case.get(str(row["id"]), {}), NDCG_K)
                for row in subset
            ]
            per_half[half] = {
                "n": len(subset),
                "recall": recalls,
                "mrr10": round(sum(mrr_values) / len(mrr_values), 4) if mrr_values else 0.0,
                "ndcg10": round(sum(ndcg_values) / len(ndcg_values), 4) if ndcg_values else 0.0,
            }
        summary["stages"][stage] = per_half
    latencies = sorted(float(row["ms"]) for row in rows)
    summary["latency_ms"] = {
        "p50": round(percentile(latencies, 0.5), 1),
        "p95": round(percentile(latencies, 0.95), 1),
    }
    return summary


def zero_iso() -> dict[str, int]:
    """Contadores de aislamiento a cero para un cálculo desde cero."""
    return {
        "tenant_results": 0,
        "tenant_leaks": 0,
        "owner_results": 0,
        "owner_leaks": 0,
        "cross_tenant_reads": 0,
        "cross_tenant_read_leaks": 0,
        "cross_owner_reads": 0,
        "cross_owner_read_leaks": 0,
        "control_read": 0,
        "b_queries": 0,
        "b_results": 0,
        "b_leaks": 0,
    }


def check_isolation(iso: dict[str, Any], n_queries: int, n_b: int) -> list[str]:
    """Traduce los contadores de aislamiento a una lista de fugas.

    Vacía si el instrumento está sano: cero fugas, control positivo que ve
    datos, todas las sondas ejecutadas y los señuelos visibles desde B.
    """
    leaks: list[str] = []
    for key in (
        "tenant_leaks",
        "owner_leaks",
        "cross_tenant_read_leaks",
        "cross_owner_read_leaks",
        "b_leaks",
    ):
        value = int(iso.get(key, -1))
        if value > 0:
            leaks.append(f"{key}: {value}")
        elif value < 0:
            leaks.append(f"{key}: sin contar")
    if int(iso.get("control_read", 0)) < 1:
        leaks.append("control ciego: la lectura propia no devolvió nada")
    for key in ("cross_tenant_reads", "cross_owner_reads"):
        if int(iso.get(key, -1)) < n_queries:
            leaks.append(f"{key}: sondas incompletas ({iso.get(key)})")
    if int(iso.get("b_queries", -1)) != n_b:
        leaks.append(f"b_queries: {iso.get('b_queries')} frente a {n_b}")
    if int(iso.get("b_results", 0)) < 1:
        leaks.append("señuelos ciegos: B no recuperó ningún señuelo")
    return leaks


def injected_leak_check(n_queries: int = 2, n_b: int = 1) -> bool:
    """Autoprueba del detector: cada fuga inventada debe cazarla."""
    clean: dict[str, Any] = {
        "tenant_leaks": 0,
        "owner_leaks": 0,
        "cross_tenant_read_leaks": 0,
        "cross_owner_read_leaks": 0,
        "b_leaks": 0,
        "control_read": 2,
        "cross_tenant_reads": n_queries,
        "cross_owner_reads": n_queries,
        "b_queries": n_b,
        "b_results": 5,
    }
    if check_isolation(dict(clean), n_queries, n_b):
        return False
    for key in (
        "tenant_leaks",
        "owner_leaks",
        "cross_tenant_read_leaks",
        "cross_owner_read_leaks",
        "b_leaks",
    ):
        poisoned = dict(clean)
        poisoned[key] = 1
        found = check_isolation(poisoned, n_queries, n_b)
        if not any(key in leak for leak in found):
            return False
    return True


def merge_rows(
    old_rows: list[dict[str, Any]], new_rows: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], int]:
    """Une filas de una reanudación: conserva las puntuadas y añade las nuevas."""
    merged: dict[str, dict[str, Any]] = {str(row["id"]): row for row in old_rows}
    overlap = 0
    for row in new_rows:
        if str(row["id"]) in merged:
            overlap += 1
        merged[str(row["id"])] = row
    return list(merged.values()), overlap


__all__ = [
    "CANDIDATES",
    "DECOY_MARKER",
    "ENV_DISTRACTORS",
    "ENV_QUERIES",
    "EXAM_OWNER",
    "FULL_N_CORPUS",
    "FULL_N_DISTRACTORS",
    "HALVES",
    "MRR_CUTOFF",
    "NDCG_K",
    "N_B_PROBES",
    "N_MARKED_DECOYS",
    "N_NOISE_DECOYS",
    "OTHER_OWNER",
    "PROGRESS_EVERY",
    "RECALL_AT",
    "SEARCH_EXT_SEED",
    "SEARCH_MIRACL_DATE",
    "SEARCH_MLDR_DATE",
    "STAGES_4",
    "TOP_K",
    "ExamCase",
    "ExamSubset",
    "ExtOptions",
    "build_subset",
    "check_isolation",
    "contains_marker",
    "dcg_at_k",
    "decoy_text",
    "dedup",
    "group_chunks_to_docs",
    "injected_leak_check",
    "is_smoke",
    "make_case",
    "merge_rows",
    "ndcg_at_k",
    "passage_text",
    "percentile",
    "rate_with_wilson",
    "read_options",
    "recall_at_k",
    "rr_at",
    "section_key",
    "section_slices",
    "summarize_rows",
    "uuid_for_chunk",
    "uuid_for_decoy",
    "uuid_for_decoy_point",
    "uuid_for_doc",
    "uuid_for_point",
    "zero_iso",
]
