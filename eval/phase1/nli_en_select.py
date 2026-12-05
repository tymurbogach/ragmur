"""E01: elige y confirma un verificador en inglés con los puntajes ya calculados.

Disciplina: el umbral se elige solo en la mitad de selección de los grupos `dev`,
se confirma en la mitad de confirmación de `dev` y solo después se mide en los
grupos `test` oficiales. Nada se ajusta con `test`. Es análisis en CPU: no
abre sellados ni llama a ningún LLM.

Entrada: los preparados de `nli_ext` (etiqueta humana, fuente, mitad), las filas
del verificador actual (`e`, de Z01) y los puntajes de cada candidato (`p`).
"""

from __future__ import annotations

import bisect
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from eval.phase1 import nli_data

DEV_GROUPS = ("aggrefact-dev", "attribution-merged_dev")
TEST_GROUPS = ("aggrefact-test", "attribution-merged_test", "attribution-test_ood")
TARGET_FS = (0.05, 0.10)


@dataclass(frozen=True, slots=True)
class Item:
    """Un par con su etiqueta humana."""

    id: str
    gold: bool
    source: str
    half: str
    official_test: bool


def load_items(prepared_dir: Path, groups: Iterable[str]) -> dict[str, Item]:
    """Lee los preparados de `nli_ext` y deja solo lo necesario de cada par."""
    items: dict[str, Item] = {}
    for group in groups:
        path = prepared_dir / f"nli_ext-{group}.json"
        for row in json.loads(path.read_text(encoding="utf-8")):
            items[str(row["id"])] = Item(
                id=str(row["id"]),
                gold=str(row["supported"]) == "True",
                source=str(row["source"]),
                half=str(row["half"]),
                official_test=str(row["official_test"]) == "True",
            )
    return items


def auc(scores: Sequence[tuple[bool, float]]) -> float:
    """Área bajo la curva ROC (probabilidad de que un apoyado puntúe más que un no apoyado)."""
    negatives = sorted(score for gold, score in scores if not gold)
    positives = [score for gold, score in scores if gold]
    if not negatives or not positives:
        return float("nan")
    total = 0.0
    for score in positives:
        low = bisect.bisect_left(negatives, score)
        high = bisect.bisect_right(negatives, score)
        total += low + 0.5 * (high - low)
    return total / (len(positives) * len(negatives))


def rates(scores: Sequence[tuple[bool, float]], threshold: float) -> dict[str, float | int]:
    """FS, recall y tamaños con el umbral dado (acepta si el puntaje llega al umbral)."""
    positives = [score for gold, score in scores if gold]
    negatives = [score for gold, score in scores if not gold]
    accepted_neg = sum(1 for score in negatives if score >= threshold)
    accepted_pos = sum(1 for score in positives if score >= threshold)
    low, high = nli_data.wilson(accepted_neg, len(negatives))
    return {
        "threshold": threshold,
        "fs": accepted_neg / len(negatives) if negatives else 0.0,
        "fs_lo": low,
        "fs_hi": high,
        "recall": accepted_pos / len(positives) if positives else 0.0,
        "n_pos": len(positives),
        "n_neg": len(negatives),
    }


def threshold_for_fs(scores: Sequence[tuple[bool, float]], target: float) -> float:
    """Umbral más bajo cuyo FS no supera `target` en estos pares.

    Devuelve un valor que realmente separa (el siguiente puntaje distinto por
    encima), de modo que `score >= umbral` acepta como mucho `target` de los
    no apoyados.
    """
    negatives = sorted((score for gold, score in scores if not gold), reverse=True)
    if not negatives:
        return 1.0
    allowed = int(target * len(negatives))
    cutoff = negatives[allowed] if allowed < len(negatives) else 0.0
    above = [score for score in {s for _, s in scores} if score > cutoff]
    return min(above) if above else 1.0


def subset(
    items: Mapping[str, Item],
    scores: Mapping[str, float],
    *,
    test: bool,
    half: str | None = None,
    source: str | None = None,
) -> list[tuple[bool, float]]:
    """Pares (etiqueta, puntaje) de dev o test, por mitad y fuente si se pide."""
    out: list[tuple[bool, float]] = []
    for key, value in scores.items():
        item = items.get(key)
        if item is None or item.official_test != test:
            continue
        if half is not None and item.half != half:
            continue
        if source is not None and item.source != source:
            continue
        out.append((item.gold, value))
    return out


def evaluate_model(
    name: str,
    items: Mapping[str, Item],
    scores: Mapping[str, float],
    *,
    with_test: bool,
) -> dict[str, Any]:
    """Evalúa un modelo: AUC, umbral elegido en selección y confirmación (y test si se pide)."""
    selection = subset(items, scores, test=False, half="selection")
    confirmation = subset(items, scores, test=False, half="confirmation")
    result: dict[str, Any] = {
        "model": name,
        "auc_selection": auc(selection),
        "auc_confirmation": auc(confirmation),
        "targets": {},
    }
    if with_test:
        result["auc_test"] = auc(subset(items, scores, test=True))
    for target in TARGET_FS:
        threshold = threshold_for_fs(selection, target)
        entry: dict[str, Any] = {
            "threshold": threshold,
            "selection": rates(selection, threshold),
            "confirmation": rates(confirmation, threshold),
        }
        if with_test:
            entry["test"] = rates(subset(items, scores, test=True), threshold)
        result["targets"][f"{target:.2f}"] = entry
    return result


def by_source(
    items: Mapping[str, Item], scores: Mapping[str, float], threshold: float, *, test: bool
) -> list[dict[str, Any]]:
    """FS y recall por fuente con un umbral fijo."""
    names = sorted({items[key].source for key in scores if key in items})
    rows: list[dict[str, Any]] = []
    for source in names:
        data = subset(items, scores, test=test, source=source)
        if data:
            rows.append({"source": source, **rates(data, threshold)})
    return rows
