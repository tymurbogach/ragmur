"""Aplica las reglas congeladas del ciclo V a filas NLI/LLM por par (V01).

Lee las filas por par que mide el cálculo (``nli_compute``) o la medida LLM
(``llm_verify``), elige el umbral de cada candidato con el barrido
preregistrado y publica la tabla con la que se decide el ganador. No mide
nada ni usa ningún LLM: solo calcula sobre filas ya medidas y etiquetas
humanas del conjunto.

Vocabulario mínimo (ver ``DECISIONS.md``):

- **FS** (*respaldo falso*): fracción de pares no apoyados por el conjunto
  (etiquetas ``contradicted`` y ``unsupported``) que el verificador declara
  ``supported``. Cuanto más bajo, mejor.
- **recall de apoyo**: fracción de pares apoyados (``supported``) que el
  verificador declara ``supported``. Cuanto más alto, mejor.
- **Mitad de selección / confirmación**: reparto determinista de los pares
  por el hash de su id (``nli_data.half_of``). El umbral se elige en
  selección y se confirma en confirmación.
- **Intervalo de Wilson**: margen de incertidumbre del FS por el tamaño de
  la muestra; se publica, no decide.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Literal

from eval.phase1 import nli_data

THRESHOLDS: Final[tuple[float, ...]] = tuple(round(0.5 + 0.05 * i, 2) for i in range(10))
WEAK_THRESHOLD: Final[float] = 0.5
CONTRADICTION_THRESHOLD: Final[float] = 0.75
CONFLICT_MARGIN: Final[float] = 0.15

BASE_REF_FS: Final[float] = 0.0460
BASE_REF_RECALL: Final[float] = 0.4972
R1_STRICT_FS: Final[float] = 0.037
R1_LOOSE_FS: Final[float] = 0.047
R1_RECALL_FLOOR: Final[float] = 0.50
R1_RECALL_DELTA: Final[float] = 0.05
R2_RECALL_SLACK: Final[float] = 0.05
R3_MS_FACTOR: Final[float] = 3.0

HUMAN_LABELS: Final[frozenset[str]] = frozenset({"supported", "unsupported", "contradicted"})
LLM_SETS: Final[frozenset[str]] = frozenset({"inferes", "eu"})

Status = Literal["pass", "fail", "na", "missing"]


def r4(value: float) -> float:
    """Redondea a 4 decimales: toda comparación de reglas usa este redondeo."""
    return round(float(value), 4)


@dataclass(frozen=True, slots=True)
class Figures:
    """FS y recall de apoyo de un conjunto de pares con un veredicto fijo."""

    fs: float
    recall: float
    n: int
    n_supported: int
    fs_wilson_lo: float
    fs_wilson_hi: float


@dataclass(frozen=True, slots=True)
class SweepEntry:
    """Una fila del barrido: umbral con su FS y su recall (ya redondeados)."""

    threshold: float
    fs: float
    recall: float


@dataclass(frozen=True, slots=True)
class RuleResult:
    """Resultado de una regla R1/R2/R3: estado y motivo en español sencillo."""

    status: Status
    reason: str


@dataclass(frozen=True, slots=True)
class CandidateReport:
    """Todo lo que la tabla dice de un candidato con umbral (modelo NLI)."""

    name: str
    kind: str = "nli"
    threshold: float | None = None
    selection: Figures | None = None
    confirmation: Figures | None = None
    global_: Figures | None = None
    sweep_selection: tuple[SweepEntry, ...] = ()
    eu: Figures | None = None
    r1: RuleResult = field(default_factory=lambda: RuleResult("missing", "sin evaluar"))
    r2: RuleResult = field(default_factory=lambda: RuleResult("missing", "sin evaluar"))
    r3: RuleResult = field(default_factory=lambda: RuleResult("missing", "sin evaluar"))
    eligible: bool = False
    eligibility_reason: str = ""


@dataclass(frozen=True, slots=True)
class DiscreteReport:
    """Todo lo que la tabla dice de un candidato discreto (LLM: sin umbral)."""

    name: str
    kind: str = "llm"
    selection: Figures | None = None
    confirmation: Figures | None = None
    global_: Figures | None = None
    eu: Figures | None = None
    r1: RuleResult = field(default_factory=lambda: RuleResult("missing", "sin evaluar"))
    r2: RuleResult = field(default_factory=lambda: RuleResult("missing", "sin evaluar"))
    eligible: bool = False
    eligibility_reason: str = ""


@dataclass(frozen=True, slots=True)
class AndReport:
    """Combinación AND(base, X): apoyo solo si los dos apoyan."""

    name: str
    base_threshold: float | None
    other_threshold: float | None
    exploration: bool
    selection: Figures | None = None
    confirmation: Figures | None = None
    global_: Figures | None = None
    eu: Figures | None = None
    r1: RuleResult = field(default_factory=lambda: RuleResult("missing", "sin evaluar"))
    r2: RuleResult = field(default_factory=lambda: RuleResult("missing", "sin evaluar"))
    eligible: bool = False
    eligibility_reason: str = ""


def verdict_at(entailment: float, contradiction: float, threshold: float) -> nli_data.Verdict:
    """Veredicto del servicio con el umbral de respaldo dado y el resto fijo."""
    return nli_data.apply_verdict(
        entailment,
        contradiction,
        threshold,
        WEAK_THRESHOLD,
        CONTRADICTION_THRESHOLD,
        CONFLICT_MARGIN,
    )


def figures(pairs: list[tuple[str, str]]) -> Figures:
    """Calcula FS, recall e intervalo de Wilson sobre pares (etiqueta, veredicto)."""
    matrix = nli_data.confusion([{"y": human, "v": verdict} for human, verdict in pairs], "v")
    refs = nli_data.quality_refs(matrix)
    false_n = matrix["contradicted"]["supported"] + matrix["unsupported"]["supported"]
    false_d = sum(matrix["contradicted"].values()) + sum(matrix["unsupported"].values())
    lo, hi = nli_data.wilson(false_n, false_d)
    return Figures(
        fs=r4(refs["false_support"]),
        recall=r4(refs["recall_support"]),
        n=len(pairs),
        n_supported=sum(matrix["supported"].values()),
        fs_wilson_lo=r4(lo),
        fs_wilson_hi=r4(hi),
    )


def figures_at(rows: list[dict[str, Any]], threshold: float) -> Figures:
    """Calcula las cifras de unas filas NLI con un umbral de respaldo."""
    return figures(
        [(str(row["y"]), verdict_at(float(row["e"]), float(row["c"]), threshold)) for row in rows]
    )


def figures_discrete(rows: list[dict[str, Any]]) -> Figures:
    """Calcula las cifras de unas filas discretas (el veredicto ya viene dado)."""
    return figures([(str(row["y"]), str(row["v"])) for row in rows])


def sweep_selection(rows: list[dict[str, Any]]) -> tuple[float | None, tuple[SweepEntry, ...]]:
    """Barrido 0,50-0,95 en paso 0,05: menor FS con recall >= 0,50.

    Empate: mayor recall y después umbral menor. Si ningún umbral llega al
    suelo de recall, no hay umbral elegido (None) y el candidato no cumple R1.
    """
    table = [SweepEntry(t, *sweep_point(rows, t)) for t in THRESHOLDS]
    feasible = [entry for entry in table if entry.recall >= R1_RECALL_FLOOR]
    if not feasible:
        return None, tuple(table)
    best = min(feasible, key=lambda e: (e.fs, -e.recall, e.threshold))
    return best.threshold, tuple(table)


def sweep_point(rows: list[dict[str, Any]], threshold: float) -> tuple[float, float]:
    """FS y recall (redondeados) de unas filas con un umbral."""
    figs = figures_at(rows, threshold)
    return figs.fs, figs.recall


def split_inferes(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Reparte filas principales de InferES en selección, confirmación y global."""
    principal = [row for row in rows if row.get("kind") != "Automated"]
    halves: dict[str, list[dict[str, Any]]] = {"selection": [], "confirmation": []}
    for row in principal:
        halves[nli_data.half_of(str(row["id"]))].append(row)
    halves["global"] = principal
    return halves


def check_r1(confirmation: Figures | None) -> RuleResult:
    """R1: en confirmación, (recall >= 0,50 y FS <= 0,037)
    o (FS <= 0,047 y recall >= base + 0,05)."""
    if confirmation is None:
        return RuleResult("fail", "sin umbral elegido en selección")
    fs, recall = r4(confirmation.fs), r4(confirmation.recall)
    ok_strict = recall >= R1_RECALL_FLOOR and fs <= R1_STRICT_FS
    ok_catchup = fs <= R1_LOOSE_FS and recall >= r4(BASE_REF_RECALL + R1_RECALL_DELTA)
    if ok_strict or ok_catchup:
        return RuleResult(
            "pass",
            f"confirmación FS {confirmation.fs:.4f} recall {confirmation.recall:.4f} cumple R1",
        )
    return RuleResult(
        "fail",
        f"confirmación FS {confirmation.fs:.4f} recall {confirmation.recall:.4f} no cumple R1 "
        f"(base fija {BASE_REF_FS:.4f}/{BASE_REF_RECALL:.4f})",
    )


def check_r2(candidate_eu: Figures | None, base_eu: Figures | None) -> RuleResult:
    """R2: en EU dev, FS <= FS de la base y recall >= recall de la base - 0,05."""
    if base_eu is None:
        return RuleResult("missing", "sin cifras EU de la base (las mide V03)")
    if candidate_eu is None:
        return RuleResult("missing", "el candidato no trae filas EU")
    fs, recall = r4(candidate_eu.fs), r4(candidate_eu.recall)
    base_fs, base_recall = r4(base_eu.fs), r4(base_eu.recall)
    if fs <= base_fs and recall >= r4(base_recall - R2_RECALL_SLACK):
        return RuleResult(
            "pass",
            f"EU FS {candidate_eu.fs:.4f} recall {candidate_eu.recall:.4f} cumple R2",
        )
    return RuleResult(
        "fail",
        f"EU FS {candidate_eu.fs:.4f} recall {candidate_eu.recall:.4f} no cumple R2 "
        f"(base EU {base_eu.fs:.4f}/{base_eu.recall:.4f})",
    )


def check_r3(
    kind: str, ms_per_pair: float | None, base_ms: float | None, fits_with_service: bool | None
) -> RuleResult:
    """R3: un NLI solo cabe con los otros dos modelos y no pasa de 3x ms/par de la base.

    Un LLM o una combinación con LLM no se filtra por coste: se informa.
    """
    if kind != "nli":
        return RuleResult("na", "el coste de un LLM o combinación con LLM solo se informa")
    if ms_per_pair is None or base_ms is None or fits_with_service is None:
        return RuleResult("missing", "sin sonda de coste (la mide V03)")
    if not fits_with_service:
        return RuleResult("fail", "no cabe en VRAM junto a los otros dos modelos")
    if ms_per_pair <= R3_MS_FACTOR * base_ms:
        return RuleResult(
            "pass", f"{ms_per_pair:.2f} ms/par dentro de 3x la base ({base_ms:.2f} ms/par)"
        )
    return RuleResult("fail", f"{ms_per_pair:.2f} ms/par supera 3x la base ({base_ms:.2f} ms/par)")


def combine_verdict(base: str, other: str) -> str:
    """AND(base, X): apoyo solo si los dos apoyan.

    Si no hay doble apoyo, manda el veredicto de la base (así AND(base, C4)
    conserva las contradicciones de la base); si la base apoyaba y la otra
    parte no, queda sin respaldo en lugar de apoyo.
    """
    if base == "supported" and other == "supported":
        return "supported"
    if base == "supported":
        return "unsupported"
    return base


def and_figures(
    base_rows: list[dict[str, Any]],
    other_rows: list[dict[str, Any]],
    base_threshold: float,
    other_threshold: float | None,
) -> Figures:
    """Cifras AND con umbral de la base y, si hay, umbral de la otra parte.

    Con ``other_threshold=None`` la otra parte es discreta (LLM): su
    veredicto es su etiqueta.
    """
    by_other = {str(row["id"]): row for row in other_rows}
    pairs: list[tuple[str, str]] = []
    for brow in base_rows:
        orow = by_other[str(brow["id"])]
        base_v = verdict_at(float(brow["e"]), float(brow["c"]), base_threshold)
        if other_threshold is None:
            other_v = str(orow["v"])
        else:
            other_v = verdict_at(float(orow["e"]), float(orow["c"]), other_threshold)
        pairs.append((str(brow["y"]), combine_verdict(base_v, other_v)))
    return figures(pairs)


def and_grid(
    base_rows: list[dict[str, Any]], other_rows: list[dict[str, Any]]
) -> tuple[tuple[float, float] | None, Figures | None]:
    """Rejilla 10x10 de umbrales en selección con la misma regla del barrido."""
    sel_base = [r for r in base_rows if nli_data.half_of(str(r["id"])) == "selection"]
    sel_other = [r for r in other_rows if nli_data.half_of(str(r["id"])) == "selection"]
    best: tuple[float, float] | None = None
    best_key: tuple[float, float, float, float] | None = None
    best_figs: Figures | None = None
    for tb in THRESHOLDS:
        for tx in THRESHOLDS:
            figs = and_figures(sel_base, sel_other, tb, tx)
            if figs.recall < R1_RECALL_FLOOR:
                continue
            key = (figs.fs, -figs.recall, tb, tx)
            if best_key is None or key < best_key:
                best_key = key
                best = (tb, tx)
                best_figs = figs
    return best, best_figs


def and_grid_llm(
    base_rows: list[dict[str, Any]], llm_rows: list[dict[str, Any]]
) -> tuple[float | None, Figures | None, bool]:
    """AND(base, LLM): el umbral de la base se elige en selección si el LLM la midió.

    Devuelve (umbral, cifras en selección, exploración). Sin filas LLM en
    selección no hay elección: se publica como exploración, no elegible.

    El LLM solo mide pares principales; la base trae además `Automated`,
    que aquí se aparta (reparación heredada V01 en V06).
    """
    base_rows = [r for r in base_rows if r.get("kind") != "Automated"]
    sel_base = [r for r in base_rows if nli_data.half_of(str(r["id"])) == "selection"]
    sel_llm = [r for r in llm_rows if nli_data.half_of(str(r["id"])) == "selection"]
    if not sel_llm:
        return None, None, True
    best: float | None = None
    best_key: tuple[float, float, float] | None = None
    best_figs: Figures | None = None
    for tb in THRESHOLDS:
        figs = and_figures(sel_base, sel_llm, tb, None)
        if figs.recall < R1_RECALL_FLOOR:
            continue
        key = (figs.fs, -figs.recall, tb)
        if best_key is None or key < best_key:
            best_key = key
            best = tb
            best_figs = figs
    return best, best_figs, False


def eligible_nli(
    name: str,
    is_binary: bool,
    r1: RuleResult,
    r2: RuleResult,
    r3: RuleResult,
) -> tuple[bool, str]:
    """Elegibilidad de un NLI solo: C4 solo nunca (no da contradicciones)."""
    if is_binary:
        return False, f"{name} solo no es elegible: modelo binario, nunca contradice"
    if r2.status == "missing":
        return False, "sin cifras EU de la base (R2 sin base)"
    if r1.status != "pass" or r2.status != "pass":
        return False, "no cumple R1 y R2"
    if r3.status != "pass":
        return False, "sin R3 superado (coste)"
    return True, "elegible: cumple R1, R2 y R3"


def eligible_discrete(
    name: str, unstable_format: bool, r1: RuleResult, r2: RuleResult
) -> tuple[bool, str]:
    """Elegibilidad de un LLM: confirmación y EU completas
    (las valida la carga) y formato estable."""
    if unstable_format:
        return False, f"{name} no es elegible: formato inestable en el piloto"
    if r2.status == "missing":
        return False, "sin cifras EU de la base (R2 sin base)"
    if r1.status != "pass" or r2.status != "pass":
        return False, "no cumple R1 y R2"
    return True, "elegible: cumple R1 y R2"


def eligible_and(exploration: bool, r1: RuleResult, r2: RuleResult) -> tuple[bool, str]:
    """Elegibilidad de una combinación: con umbral de exploración nunca."""
    if exploration:
        return False, "combinación con umbral de exploración: no elegible"
    if r2.status == "missing":
        return False, "sin cifras EU de la base (R2 sin base)"
    if r1.status != "pass" or r2.status != "pass":
        return False, "no cumple R1 y R2"
    return True, "elegible: cumple R1 y R2"


def pick_winner(
    scored: list[tuple[str, Figures, float | None]],
) -> str | None:
    """Ganador: menor FS en confirmación, después mayor recall, después menor coste."""
    if not scored:
        return None
    ordered = sorted(
        scored,
        key=lambda item: (
            item[1].fs,
            -item[1].recall,
            item[2] if item[2] is not None else float("inf"),
            item[0],
        ),
    )
    return ordered[0][0]


def _need(row: dict[str, Any], key: str, where: str) -> Any:
    if key not in row:
        raise ValueError(f"{where}: fila sin {key!r}: {row!r}"[:200])
    return row[key]


def validate_nli_rows(rows: Any, where: str) -> list[dict[str, Any]]:
    """Valida filas NLI ``id, y, kind, e, c`` y falla cerrado si están rotas."""
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"{where}: sin filas")
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError(f"{where}: fila ilegible: {row!r}"[:200])
        rid = str(_need(row, "id", where))
        if rid in seen:
            raise ValueError(f"{where}: id repetido: {rid!r}")
        seen.add(rid)
        if str(_need(row, "y", where)) not in HUMAN_LABELS:
            raise ValueError(f"{where}: etiqueta humana inválida en {rid!r}")
        _need(row, "kind", where)
        for key in ("e", "c"):
            try:
                value = float(_need(row, key, where))
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{where}: {key} no numérico en {rid!r}") from exc
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{where}: {key} fuera de [0,1] en {rid!r}")
    return rows


def validate_llm_rows(rows: Any, where: str) -> list[dict[str, Any]]:
    """Valida filas LLM ``id, y, kind, set, v`` y falla cerrado si están rotas."""
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"{where}: sin filas")
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError(f"{where}: fila ilegible: {row!r}"[:200])
        rid = str(_need(row, "id", where))
        if rid in seen:
            raise ValueError(f"{where}: id repetido: {rid!r}")
        seen.add(rid)
        if str(_need(row, "y", where)) not in HUMAN_LABELS:
            raise ValueError(f"{where}: etiqueta humana inválida en {rid!r}")
        _need(row, "kind", where)
        if str(_need(row, "set", where)) not in LLM_SETS:
            raise ValueError(f"{where}: conjunto inválido en {rid!r}")
        if str(_need(row, "v", where)) not in nli_data.VERDICTS:
            raise ValueError(f"{where}: veredicto inválido en {rid!r}")
    return rows


def check_halves(rows: list[dict[str, Any]], where: str) -> None:
    """Falla cerrado si alguna mitad queda vacía (reparto por ``half_of``)."""
    counts = {"selection": 0, "confirmation": 0}
    for row in rows:
        counts[nli_data.half_of(str(row["id"]))] += 1
    if counts["selection"] == 0 or counts["confirmation"] == 0:
        raise ValueError(f"{where}: mitades vacías: {counts}")


def load_nli_file(path: Path) -> dict[str, Any]:
    """Lee y valida un fichero de salida del cálculo NLI."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path}: no se pudo leer: {exc}") from exc
    if not isinstance(payload, dict) or "rows" not in payload:
        raise ValueError(f"{path}: sin clave 'rows'")
    rows = validate_nli_rows(payload["rows"], str(path))
    eu_rows = payload.get("eu_rows", [])
    if eu_rows:
        eu_rows = validate_nli_rows(eu_rows, f"{path}#eu")
    return {
        "model": str(payload.get("model", "?")),
        "revision": str(payload.get("revision", "?")),
        "rows": rows,
        "eu_rows": list(eu_rows),
    }


def load_llm_file(path: Path) -> list[dict[str, Any]]:
    """Lee y valida un ``llm-rows.jsonl`` de V05."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ValueError(f"{path}: no se pudo leer: {exc}") from exc
    rows: list[dict[str, Any]] = []
    for lineno, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except ValueError as exc:
            raise ValueError(f"{path}:{lineno}: línea ilegible: {exc}") from exc
    return validate_llm_rows(rows, str(path))


def check_same_ids(base: list[dict[str, Any]], other: list[dict[str, Any]], where: str) -> None:
    """Falla cerrado si al candidato le faltan ids de la base o le sobran."""
    base_ids = {str(r["id"]) for r in base}
    other_ids = {str(r["id"]) for r in other}
    if base_ids != other_ids:
        missing = sorted(base_ids - other_ids)[:5]
        extra = sorted(other_ids - base_ids)[:5]
        raise ValueError(f"{where}: ids distintos de la base (faltan {missing}, sobran {extra})")


def check_same_labels(base: list[dict[str, Any]], other: list[dict[str, Any]], where: str) -> None:
    """Falla cerrado si etiquetas o tipos difieren de la base (son del conjunto)."""
    by_base = {str(r["id"]): r for r in base}
    for row in other:
        ref = by_base[str(row["id"])]
        if str(row["y"]) != str(ref["y"]) or str(row.get("kind")) != str(ref.get("kind")):
            raise ValueError(f"{where}: etiqueta o tipo distinto de la base en {row['id']!r}")


@dataclass(frozen=True, slots=True)
class CostInfo:
    """Sonda de coste de un modelo NLI: ms/par y si cabe con los otros dos."""

    ms_per_pair: float | None = None
    fits_with_service: bool | None = None


def load_costs(path: Path | None) -> dict[str, CostInfo]:
    """Lee el JSON de costes (opcional): ``{nombre: {ms_per_pair, fits}}``."""
    if path is None:
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path}: costes ilegibles: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError(f"{path}: costes sin diccionario por modelo")
    costs: dict[str, CostInfo] = {}
    for name, entry in payload.items():
        if not isinstance(entry, dict):
            raise ValueError(f"{path}: coste ilegible para {name!r}")
        costs[str(name)] = CostInfo(
            ms_per_pair=float(entry["ms_per_pair"])
            if entry.get("ms_per_pair") is not None
            else None,
            fits_with_service=bool(entry["fits"]) if entry.get("fits") is not None else None,
        )
    return costs


def evaluate_nli(
    name: str,
    data: dict[str, Any],
    base_eu: Figures | None,
    base_ms: float | None,
    costs: dict[str, CostInfo],
    is_binary: bool,
) -> CandidateReport:
    """Evalúa un candidato NLI: barrido en selección y R1/R2/R3."""
    halves = split_inferes(data["rows"])
    check_halves(halves["global"], name)
    threshold, sweep = sweep_selection(halves["selection"])
    selection = figures_at(halves["selection"], threshold) if threshold is not None else None
    confirmation = figures_at(halves["confirmation"], threshold) if threshold is not None else None
    global_figs = figures_at(halves["global"], threshold) if threshold is not None else None
    eu = (
        figures_at(data["eu_rows"], threshold)
        if data["eu_rows"] and threshold is not None
        else None
    )
    r1 = check_r1(confirmation)
    r2 = check_r2(eu, base_eu)
    cost = costs.get(name, CostInfo())
    r3 = check_r3("nli", cost.ms_per_pair, base_ms, cost.fits_with_service)
    eligible, reason = eligible_nli(name, is_binary, r1, r2, r3)
    return CandidateReport(
        name=name,
        threshold=threshold,
        selection=selection,
        confirmation=confirmation,
        global_=global_figs,
        sweep_selection=sweep,
        eu=eu,
        r1=r1,
        r2=r2,
        r3=r3,
        eligible=eligible,
        eligibility_reason=reason,
    )


def evaluate_discrete(
    name: str,
    llm_rows: list[dict[str, Any]],
    base_principal: list[dict[str, Any]],
    base_eu_rows: list[dict[str, Any]],
    base_eu: Figures | None,
    unstable_format: bool,
) -> DiscreteReport:
    """Evalúa un candidato discreto (LLM): sin umbral, su veredicto es su etiqueta."""
    inferes = [r for r in llm_rows if r["set"] == "inferes"]
    eu = [r for r in llm_rows if r["set"] == "eu"]
    check_same_ids(base_principal, inferes, name)
    check_same_labels(base_principal, inferes, name)
    check_halves(inferes, name)
    if base_eu_rows:
        check_same_ids(base_eu_rows, eu, f"{name}#eu")
        check_same_labels(base_eu_rows, eu, f"{name}#eu")
    halves = split_inferes(inferes)
    selection = figures_discrete(halves["selection"])
    confirmation = figures_discrete(halves["confirmation"])
    global_figs = figures_discrete(halves["global"])
    eu_figs = figures_discrete(eu) if eu else None
    r1 = check_r1(confirmation)
    r2 = check_r2(eu_figs, base_eu)
    eligible, reason = eligible_discrete(name, unstable_format, r1, r2)
    return DiscreteReport(
        name=name,
        selection=selection,
        confirmation=confirmation,
        global_=global_figs,
        eu=eu_figs,
        r1=r1,
        r2=r2,
        eligible=eligible,
        eligibility_reason=reason,
    )


def evaluate_and_nli(
    base_rows: list[dict[str, Any]],
    other: CandidateReport,
    other_rows: list[dict[str, Any]],
    base_eu_rows: list[dict[str, Any]],
    other_eu_rows: list[dict[str, Any]],
    base_eu: Figures | None,
) -> list[AndReport]:
    """Evalúa AND(base, X): rejilla en selección; con exploración si X no eligió umbral."""
    check_same_ids(base_rows, other_rows, other.name)
    if other.threshold is None:
        return [
            AndReport(
                name=f"AND(base,{other.name})",
                base_threshold=None,
                other_threshold=None,
                exploration=False,
                r1=RuleResult("fail", "el candidato no eligió umbral en selección"),
                r2=RuleResult("missing", "sin combinar"),
                eligible=False,
                eligibility_reason="no cumple R1 y R2",
            )
        ]
    best, _ = and_grid(base_rows, other_rows)
    if best is None:
        return [
            AndReport(
                name=f"AND(base,{other.name})",
                base_threshold=None,
                other_threshold=None,
                exploration=False,
                r1=RuleResult("fail", "sin umbral en la rejilla (recall < 0,50 en selección)"),
                r2=RuleResult("missing", "sin combinar"),
                eligible=False,
                eligibility_reason="no cumple R1 y R2",
            )
        ]
    tb, tx = best
    halves = split_inferes(base_rows)
    by_other = {str(r["id"]): r for r in other_rows}
    others_by_half = {half: [by_other[str(r["id"])] for r in rows] for half, rows in halves.items()}
    selection = and_figures(halves["selection"], others_by_half["selection"], tb, tx)
    confirmation = and_figures(halves["confirmation"], others_by_half["confirmation"], tb, tx)
    global_figs = and_figures(halves["global"], others_by_half["global"], tb, tx)
    eu_figs: Figures | None = None
    if base_eu_rows and other_eu_rows:
        eu_figs = and_figures(base_eu_rows, other_eu_rows, tb, tx)
    r1 = check_r1(confirmation)
    r2 = check_r2(eu_figs, base_eu)
    eligible, reason = eligible_and(False, r1, r2)
    return [
        AndReport(
            name=f"AND(base,{other.name})",
            base_threshold=tb,
            other_threshold=tx,
            exploration=False,
            selection=selection,
            confirmation=confirmation,
            global_=global_figs,
            eu=eu_figs,
            r1=r1,
            r2=r2,
            eligible=eligible,
            eligibility_reason=reason,
        )
    ]


def build_parser() -> argparse.ArgumentParser:
    """Define la línea de órdenes del análisis."""
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.nli_select")
    parser.add_argument("--base", type=Path, required=True, help="salida del cálculo de la base")
    parser.add_argument(
        "--candidate",
        action="append",
        default=[],
        metavar="NOMBRE=RUTA",
        help="candidato NLI (repetible)",
    )
    parser.add_argument(
        "--llm",
        action="append",
        default=[],
        metavar="NOMBRE=RUTA",
        help="llm-rows.jsonl de V05 (repetible)",
    )
    parser.add_argument(
        "--binary",
        action="append",
        default=[],
        metavar="NOMBRE",
        help="candidato binario (C4: nunca contradice, solo no elegible)",
    )
    parser.add_argument(
        "--llm-unstable",
        action="append",
        default=[],
        metavar="NOMBRE",
        help="LLM con formato inestable en el piloto (no elegible)",
    )
    parser.add_argument("--costs", type=Path, default=None, help="JSON de sondas de coste")
    parser.add_argument("--hardware", default="desconocido", help="hardware de las medidas")
    parser.add_argument("--out-md", type=Path, required=True)
    parser.add_argument("--out-json", type=Path, required=True)
    return parser


def _split_arg(values: list[str], what: str) -> dict[str, Path]:
    out: dict[str, Path] = {}
    for value in values:
        if "=" not in value:
            raise ValueError(f"--{what} sin NOMBRE=RUTA: {value!r}")
        name, path = value.split("=", 1)
        if not name or name in out:
            raise ValueError(f"--{what} con nombre vacío o repetido: {value!r}")
        out[name] = Path(path)
    return out


def figs_json(
    figs: Figures | None, split: str, hardware: str, dataset: str
) -> dict[str, Any] | None:
    """Una cifra con conjunto, mitad, n, hardware e intervalo de Wilson del FS."""
    if figs is None:
        return None
    return {
        "dataset": dataset,
        "split": split,
        "n": figs.n,
        "n_supported": figs.n_supported,
        "hardware": hardware,
        "fs": figs.fs,
        "recall": figs.recall,
        "fs_wilson": [figs.fs_wilson_lo, figs.fs_wilson_hi],
    }


def rule_json(rule: RuleResult) -> dict[str, str]:
    """Motivo de una regla en forma serializable."""
    return {"status": rule.status, "reason": rule.reason}


def fmt_figs(figs: Figures | None) -> str:
    """Una cifra en una celda Markdown: FS/recall con n y Wilson."""
    if figs is None:
        return "—"
    return (
        f"{figs.fs:.4f}/{figs.recall:.4f} (n={figs.n}, "
        f"Wilson [{figs.fs_wilson_lo:.4f}, {figs.fs_wilson_hi:.4f}])"
    )


def render_markdown(
    hardware: str,
    base: CandidateReport,
    base_meta: dict[str, str],
    candidates: list[CandidateReport],
    discretes: list[DiscreteReport],
    ands: list[AndReport],
    winner: str | None,
) -> str:
    """Tabla en español sencillo con cada candidato medido con las mismas reglas."""
    lines = [
        "# Selección del verificador (reglas congeladas del ciclo V)",
        "",
        f"Hardware: {hardware}. Base: {base_meta['model']} @ {base_meta['revision']}.",
        "Cada celda FS/recall lleva n e intervalo de Wilson del FS al 95 %.",
        "",
        "## Candidatos NLI (con umbral elegido en selección)",
        "",
        "| candidato | umbral | selección | confirmación | global "
        "| EU dev | R1 | R2 | R3 | elegible |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for cand in [base, *candidates]:
        threshold = f"{cand.threshold:.2f}" if cand.threshold is not None else "—"
        lines.append(
            f"| {cand.name} | {threshold} "
            f"| {fmt_figs(cand.selection)} | {fmt_figs(cand.confirmation)} "
            f"| {fmt_figs(cand.global_)} | {fmt_figs(cand.eu)} "
            f"| {cand.r1.status} | {cand.r2.status} | {cand.r3.status} "
            f"| {'sí' if cand.eligible else 'no'} |"
        )
    if discretes:
        lines += [
            "",
            "## Candidatos discretos LLM (sin umbral: su veredicto es su etiqueta)",
            "",
            "| candidato | selección | confirmación | global | EU dev | R1 | R2 | elegible |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for disc in discretes:
            lines.append(
                f"| {disc.name} | {fmt_figs(disc.selection)} | {fmt_figs(disc.confirmation)} "
                f"| {fmt_figs(disc.global_)} | {fmt_figs(disc.eu)} "
                f"| {disc.r1.status} | {disc.r2.status} | {'sí' if disc.eligible else 'no'} |"
            )
    if ands:
        lines += [
            "",
            "## Combinaciones AND(base, X): apoyo solo si los dos apoyan",
            "",
            "| combinación | umbrales (base; X) | selección | confirmación "
            "| EU dev | R1 | R2 | elegible |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for combo in ands:
            if combo.exploration:
                grid = "exploración"
            elif combo.base_threshold is None or combo.other_threshold is None:
                grid = "—"
            else:
                grid = f"{combo.base_threshold:.2f}; {combo.other_threshold:.2f}"
            lines.append(
                f"| {combo.name} | {grid} | {fmt_figs(combo.selection)} "
                f"| {fmt_figs(combo.confirmation)} | {fmt_figs(combo.eu)} "
                f"| {combo.r1.status} | {combo.r2.status} | {'sí' if combo.eligible else 'no'} |"
            )
    lines += [
        "",
        "## Ganador",
        "",
        (winner if winner is not None else "se mantiene el modelo actual"),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Aplica las reglas y escribe la tabla en Markdown y JSON."""
    args = build_parser().parse_args(argv)
    try:
        candidates = _split_arg(args.candidate, "candidate")
        llms = _split_arg(args.llm, "llm")
        base_data = load_nli_file(args.base)
        base_rows = base_data["rows"]
        base_principal = [r for r in base_rows if r.get("kind") != "Automated"]
        check_halves(base_principal, "base")
        base_eu_rows: list[dict[str, Any]] = base_data["eu_rows"]
        costs = load_costs(args.costs)
        base_cost = costs.get("base", CostInfo())

        halves = split_inferes(base_rows)
        base_threshold, base_sweep = sweep_selection(halves["selection"])
        base_eu = (
            figures_at(base_eu_rows, base_threshold)
            if base_eu_rows and base_threshold is not None
            else None
        )
        base_report = CandidateReport(
            name="base",
            threshold=base_threshold,
            selection=figures_at(halves["selection"], base_threshold)
            if base_threshold is not None
            else None,
            confirmation=figures_at(halves["confirmation"], base_threshold)
            if base_threshold is not None
            else None,
            global_=figures_at(halves["global"], base_threshold)
            if base_threshold is not None
            else None,
            sweep_selection=base_sweep,
            eu=base_eu,
            r1=check_r1(
                figures_at(halves["confirmation"], base_threshold)
                if base_threshold is not None
                else None
            ),
            r2=RuleResult("na", "la base es la referencia de R2"),
            r3=check_r3(
                "nli", base_cost.ms_per_pair, base_cost.ms_per_pair, base_cost.fits_with_service
            )
            if base_cost.ms_per_pair is not None
            else RuleResult("missing", "sin sonda de coste (la mide V03)"),
            eligible=False,
            eligibility_reason="la base es la referencia, no un candidato",
        )

        candidate_reports: list[CandidateReport] = []
        candidate_rows: dict[str, list[dict[str, Any]]] = {}
        candidate_eu_rows: dict[str, list[dict[str, Any]]] = {}
        for name, path in candidates.items():
            data = load_nli_file(path)
            check_same_ids(base_rows, data["rows"], name)
            check_same_labels(base_rows, data["rows"], name)
            if base_eu_rows:
                check_same_ids(base_eu_rows, data["eu_rows"], f"{name}#eu")
                check_same_labels(base_eu_rows, data["eu_rows"], f"{name}#eu")
            elif data["eu_rows"]:
                raise ValueError(f"{name}: trae filas EU sin filas EU de la base")
            cand_report = evaluate_nli(
                name, data, base_eu, base_cost.ms_per_pair, costs, name in set(args.binary)
            )
            candidate_reports.append(cand_report)
            candidate_rows[name] = data["rows"]
            candidate_eu_rows[name] = data["eu_rows"]

        discrete_reports: list[DiscreteReport] = []
        discrete_rows: dict[str, list[dict[str, Any]]] = {}
        for name, path in llms.items():
            rows = load_llm_file(path)
            disc_report = evaluate_discrete(
                name,
                rows,
                base_principal,
                base_eu_rows,
                base_eu,
                name in set(args.llm_unstable),
            )
            discrete_reports.append(disc_report)
            discrete_rows[name] = rows

        and_reports: list[AndReport] = []
        for cand_report in candidate_reports:
            and_reports.extend(
                evaluate_and_nli(
                    base_rows,
                    cand_report,
                    candidate_rows[cand_report.name],
                    base_eu_rows,
                    candidate_eu_rows[cand_report.name],
                    base_eu,
                )
            )
        for disc_report in discrete_reports:
            rows_all = discrete_rows[disc_report.name]
            inferes = [r for r in rows_all if r["set"] == "inferes"]
            llm_eu = [r for r in rows_all if r["set"] == "eu"]
            best, _, exploration = and_grid_llm(base_rows, inferes)
            if exploration:
                for tb in (0.75, 0.90):
                    and_reports.append(
                        AndReport(
                            name=f"AND(base,{disc_report.name})@{tb:.2f}",
                            base_threshold=tb,
                            other_threshold=None,
                            exploration=True,
                            eligible=False,
                            eligibility_reason="combinación con umbral de exploración: no elegible",
                        )
                    )
                continue
            assert best is not None
            halves_b = split_inferes(base_principal)
            by_llm = {str(r["id"]): r for r in inferes}
            llm_by_half = {
                half: [by_llm[str(r["id"])] for r in rows] for half, rows in halves_b.items()
            }
            selection = and_figures(halves_b["selection"], llm_by_half["selection"], best, None)
            confirmation = and_figures(
                halves_b["confirmation"], llm_by_half["confirmation"], best, None
            )
            global_figs = and_figures(halves_b["global"], llm_by_half["global"], best, None)
            r1 = check_r1(confirmation)
            eu_figs = (
                and_figures(base_eu_rows, llm_eu, best, None) if (base_eu_rows and llm_eu) else None
            )
            r2 = check_r2(eu_figs, base_eu)
            eligible, reason = eligible_and(False, r1, r2)
            and_reports.append(
                AndReport(
                    name=f"AND(base,{disc_report.name})",
                    base_threshold=best,
                    other_threshold=None,
                    exploration=False,
                    selection=selection,
                    confirmation=confirmation,
                    global_=global_figs,
                    eu=eu_figs,
                    r1=r1,
                    r2=r2,
                    eligible=eligible,
                    eligibility_reason=reason,
                )
            )

        contenders: list[tuple[str, Figures, float | None]] = []
        for cand_report in candidate_reports:
            if cand_report.eligible and cand_report.confirmation is not None:
                cost = costs.get(cand_report.name, CostInfo()).ms_per_pair
                contenders.append((cand_report.name, cand_report.confirmation, cost))
        for disc_report in discrete_reports:
            if disc_report.eligible and disc_report.confirmation is not None:
                contenders.append((disc_report.name, disc_report.confirmation, None))
        for combo_report in and_reports:
            if combo_report.eligible and combo_report.confirmation is not None:
                contenders.append((combo_report.name, combo_report.confirmation, None))
        winner = pick_winner(contenders)

        markdown = render_markdown(
            args.hardware,
            base_report,
            {"model": base_data["model"], "revision": base_data["revision"]},
            candidate_reports,
            discrete_reports,
            and_reports,
            winner,
        )
        payload = {
            "hardware": args.hardware,
            "rules": {
                "thresholds": list(THRESHOLDS),
                "service": {
                    "weak": WEAK_THRESHOLD,
                    "contradiction": CONTRADICTION_THRESHOLD,
                    "margin": CONFLICT_MARGIN,
                },
                "base_reference": {"fs": BASE_REF_FS, "recall": BASE_REF_RECALL},
            },
            "base": {
                "model": base_data["model"],
                "revision": base_data["revision"],
                "threshold": base_report.threshold,
                "selection": figs_json(
                    base_report.selection, "selection", args.hardware, "inferes"
                ),
                "confirmation": figs_json(
                    base_report.confirmation, "confirmation", args.hardware, "inferes"
                ),
                "global": figs_json(base_report.global_, "global", args.hardware, "inferes"),
                "eu": figs_json(base_report.eu, "global", args.hardware, "eu_dev"),
                "sweep_selection": [
                    {"threshold": e.threshold, "fs": e.fs, "recall": e.recall}
                    for e in base_report.sweep_selection
                ],
            },
            "candidates": [
                {
                    "name": r.name,
                    "threshold": r.threshold,
                    "selection": figs_json(r.selection, "selection", args.hardware, "inferes"),
                    "confirmation": figs_json(
                        r.confirmation, "confirmation", args.hardware, "inferes"
                    ),
                    "global": figs_json(r.global_, "global", args.hardware, "inferes"),
                    "eu": figs_json(r.eu, "global", args.hardware, "eu_dev"),
                    "sweep_selection": [
                        {"threshold": e.threshold, "fs": e.fs, "recall": e.recall}
                        for e in r.sweep_selection
                    ],
                    "r1": rule_json(r.r1),
                    "r2": rule_json(r.r2),
                    "r3": rule_json(r.r3),
                    "eligible": r.eligible,
                    "eligibility_reason": r.eligibility_reason,
                }
                for r in candidate_reports
            ],
            "discrete": [
                {
                    "name": r.name,
                    "selection": figs_json(r.selection, "selection", args.hardware, "inferes"),
                    "confirmation": figs_json(
                        r.confirmation, "confirmation", args.hardware, "inferes"
                    ),
                    "global": figs_json(r.global_, "global", args.hardware, "inferes"),
                    "eu": figs_json(r.eu, "global", args.hardware, "eu_dev"),
                    "r1": rule_json(r.r1),
                    "r2": rule_json(r.r2),
                    "eligible": r.eligible,
                    "eligibility_reason": r.eligibility_reason,
                }
                for r in discrete_reports
            ],
            "combinations": [
                {
                    "name": r.name,
                    "base_threshold": r.base_threshold,
                    "other_threshold": r.other_threshold,
                    "exploration": r.exploration,
                    "selection": figs_json(r.selection, "selection", args.hardware, "inferes"),
                    "confirmation": figs_json(
                        r.confirmation, "confirmation", args.hardware, "inferes"
                    ),
                    "global": figs_json(r.global_, "global", args.hardware, "inferes"),
                    "eu": figs_json(r.eu, "global", args.hardware, "eu_dev"),
                    "r1": rule_json(r.r1),
                    "r2": rule_json(r.r2),
                    "eligible": r.eligible,
                    "eligibility_reason": r.eligibility_reason,
                }
                for r in and_reports
            ],
            "winner": winner if winner is not None else "se mantiene el modelo actual",
        }
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(markdown, encoding="utf-8")
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except ValueError as exc:
        sys.stderr.write(f"nli_select: {exc}\n")
        return 2
    sys.stdout.write(
        f"nli_select: ganador: {winner if winner is not None else 'se mantiene el modelo actual'}\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
