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


E01_DATE = "2026-12-05"
CANDIDATES_LIST = ("minicheck-deberta", "minicheck-roberta", "minicheck-t5")
ROWS_DIR = Path("eval/results/phase1/per_query/e01")
PREPARED = Path("eval/.datasets/phase1/prepared")
ZERO_RUN_ROWS = Path("eval/results/phase1/per_query/20261204T165722-6042cdf4/nli-ext-rows.json")


def _load_candidate(model: str, groups: Iterable[str]) -> dict[str, float]:
    scores: dict[str, float] = {}
    for group in groups:
        path = ROWS_DIR / f"{model}-{group}.json"
        if path.is_file():
            for row in json.loads(path.read_text(encoding="utf-8"))["rows"]:
                scores[str(row["id"])] = float(row["p"])
    return scores


def _load_current(items: Mapping[str, Item]) -> dict[str, float]:
    data = json.loads(ZERO_RUN_ROWS.read_text(encoding="utf-8"))
    scores: dict[str, float] = {}
    for group in data["groups"].values():
        for row in group["rows"]:
            if not row.get("rejected") and row["id"] in items:
                scores[str(row["id"])] = float(row["e"])
    return scores


def _line(label: str, cell: Mapping[str, Any]) -> str:
    return (
        f"| {label} | {cell['threshold']:.4f} | {cell['fs']:.3f} "
        f"[{cell['fs_lo']:.3f}, {cell['fs_hi']:.3f}] | {cell['recall']:.3f} | "
        f"{cell['n_neg']} | {cell['n_pos']} |"
    )


def build(winner: str) -> dict[str, Any]:
    """Compara los candidatos en dev y mide `test` solo con el ganador."""
    items = load_items(PREPARED, (*DEV_GROUPS, *TEST_GROUPS))
    models: dict[str, dict[str, float]] = {"mdeberta-actual": _load_current(items)}
    for name in CANDIDATES_LIST:
        models[name] = _load_candidate(name, (*DEV_GROUPS, *TEST_GROUPS))
    table = {
        name: evaluate_model(name, items, scores, with_test=name in ("mdeberta-actual", winner))
        for name, scores in models.items()
    }
    chosen = table[winner]["targets"]["0.05"]["threshold"]
    detail = {
        "winner": winner,
        "dev_confirmation_by_source": by_source(
            items,
            {k: v for k, v in models[winner].items() if items[k].half == "confirmation"},
            chosen,
            test=False,
        ),
        "test_by_source": by_source(items, models[winner], chosen, test=True),
    }
    return {"date": E01_DATE, "models": table, "detail": detail}


def render(result: Mapping[str, Any]) -> str:
    """Informe E01 en español sencillo."""
    models = result["models"]
    winner = result["detail"]["winner"]
    lines = [
        f"# E01: verificador en inglés ({E01_DATE})",
        "",
        "Pregunta: el verificador actual deja pasar el 19 % de las afirmaciones falsas en inglés.",
        "¿Hay un modelo mejor que se pueda medir con la misma disciplina?",
        "",
        "Términos. `FS` (falso apoyo): parte de afirmaciones no apoyadas que el verificador acepta.",  # noqa: E501
        "`recall`: parte de afirmaciones apoyadas que acepta. `AUC`: qué bien separa apoyado de no",
        "apoyado en todos los umbrales (0,5 no separa nada; 1,0 separa todo). Entre corchetes, el",
        "intervalo de Wilson al 95 %.",
        "",
        "Disciplina: el umbral se elige solo en la mitad de selección de `dev`, se confirma en la",
        "mitad de confirmación de `dev` y `test` oficial se mide solo con el ganador. Ningún LLM",
        "crea etiquetas: salen de LLM-AggreFact y AttributionBench. Solo inglés. El español no",
        "cambia: el servicio sigue con su verificador y su umbral 0,90.",
        "",
        "Candidatos (MIT): `lytang/MiniCheck-DeBERTa-v3-Large`, `lytang/MiniCheck-RoBERTa-Large` y",
        "`lytang/MiniCheck-Flan-T5-Large`. Entrenados con ANLI y datos sintéticos propios; no vieron",  # noqa: E501
        "LLM-AggreFact. Receta de trozos de ~400 tokens y máximo de apoyo (diferencias: cortador de",  # noqa: E501
        "frases propio y cálculo en bfloat16).",
        "",
        "## Separación (AUC) y recall con FS fijado en dev",
        "",
        "| Modelo | AUC selección | AUC confirmación | Recall a FS 0,05 (confirm.) | Recall a FS 0,10 (confirm.) |",  # noqa: E501
        "|---|---|---|---|---|",
    ]
    for name, row in models.items():
        t05 = row["targets"]["0.05"]["confirmation"]
        t10 = row["targets"]["0.10"]["confirmation"]
        lines.append(
            f"| {name} | {row['auc_selection']:.3f} | {row['auc_confirmation']:.3f} | "
            f"{t05['recall']:.3f} (FS {t05['fs']:.3f}) | {t10['recall']:.3f} (FS {t10['fs']:.3f}) |"
        )
    lines += ["", f"Ganador por AUC y recall en selección: `{winner}`.", ""]
    for name in ("mdeberta-actual", winner):
        row = models[name]
        lines += [
            f"## {name}: umbral elegido en selección",
            "",
            "| Conjunto | Umbral | FS | Recall | no apoyados | apoyados |",
            "|---|---|---|---|---|---|",
        ]
        for target, entry in row["targets"].items():
            lines.append(_line(f"selección, FS<= {target}", {**entry["selection"]}))
            lines.append(_line(f"confirmación, FS<= {target}", {**entry["confirmation"]}))
            if "test" in entry:
                lines.append(_line(f"**test**, FS<= {target}", {**entry["test"]}))
        lines.append("")
    lines += [
        f"## {winner} por fuente en `test` (umbral de FS 0,05)",
        "",
        "| Fuente | FS | Recall | n |",
        "|---|---|---|---|",
    ]
    for row in result["detail"]["test_by_source"]:
        lines.append(
            f"| {row['source']} | {row['fs']:.3f} | {row['recall']:.3f} | {row['n_pos'] + row['n_neg']} |"  # noqa: E501
        )
    lines += [
        "",
        "## Límites",
        "",
        "- Mide el comprobador de hechos en inglés, no el servicio entero: el servicio usa otro modelo.",  # noqa: E501
        "- Adoptarlo exige un segundo modelo en memoria y detectar el idioma. Eso es decisión del usuario.",  # noqa: E501
        "- Los conjuntos son resúmenes y respuestas de LLM; el FS real sobre documentos de usuario puede variar.",  # noqa: E501
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    """Escribe `eval/results/nli-en-<fecha>.md` y `.json`."""
    import sys

    winner = sys.argv[1] if len(sys.argv) > 1 else "minicheck-roberta"
    result = build(winner)
    results = Path("eval/results")
    (results / f"nli-en-{E01_DATE}.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (results / f"nli-en-{E01_DATE}.md").write_text(render(result), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
