"""P1: reparte InferES `train.csv` en entrenamiento, validación y examen nuevo.

Reglas (ver `training/PLAN.md`):

- Solo filas que no son `Automated`.
- Entrenamiento y validación salen de los temas 1 a 5. El reparto usa la mitad
  `selection` o `confirmation` del hash de la premisa (no del id), así una premisa
  con varias hipótesis nunca queda en las dos mitades.
- El examen nuevo son los temas 6 y 10. Este programa solo cuenta y calcula huellas
  de esas filas: nunca escribe su texto.
- Falla si una premisa del examen aparece en entrenamiento o validación.

Salida: `training/data/manifest.json` (conteos y huellas, sin texto) y, fuera de Git,
`training/.data/train.jsonl` y `training/.data/validation.jsonl`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any, Final

from eval.phase1.nli_data import half_of

from eval import inferes

TRAIN_TOPICS: Final[frozenset[str]] = frozenset({"1", "2", "3", "4", "5"})
EXAM_TOPICS: Final[frozenset[str]] = frozenset({"6", "10"})
DEFAULT_INPUT: Final[Path] = Path("eval/.datasets/inferes/train.csv")
MANIFEST: Final[Path] = Path("training/data/manifest.json")
DATA_DIR: Final[Path] = Path("training/.data")


def normalize(text: str) -> str:
    """Premisa normalizada: espacios colapsados y minúsculas."""
    return " ".join(text.split()).casefold()


def premise_key(text: str) -> str:
    """Huella de una premisa normalizada."""
    return hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()


def usable(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Filas con texto y sin `Automated`, en orden estable por hash del id."""
    kept = [
        row
        for row in rows
        if row["Anno_Type"] != "Automated" and row["Premise"].strip() and row["Hypothesis"].strip()
    ]
    return sorted(kept, key=lambda row: hashlib.sha256(row["ID"].encode()).digest())


def split(rows: list[dict[str, str]]) -> dict[str, list[dict[str, str]]]:
    """Entrenamiento, validación y examen según tema y mitad de la premisa."""
    parts: dict[str, list[dict[str, str]]] = {"train": [], "validation": [], "exam": []}
    for row in usable(rows):
        topic = row["Topic"]
        if topic in EXAM_TOPICS:
            parts["exam"].append(row)
        elif topic in TRAIN_TOPICS:
            half = half_of(premise_key(row["Premise"]))
            parts["train" if half == "selection" else "validation"].append(row)
    return parts


def check_disjoint(parts: dict[str, list[dict[str, str]]]) -> None:
    """Ninguna premisa del examen puede estar en entrenamiento ni validación."""
    exam = {premise_key(row["Premise"]) for row in parts["exam"]}
    for name in ("train", "validation"):
        shared = exam & {premise_key(row["Premise"]) for row in parts[name]}
        if shared:
            raise ValueError(f"{len(shared)} premisas del examen aparecen en {name}")
    shared = {premise_key(row["Premise"]) for row in parts["train"]} & {
        premise_key(row["Premise"]) for row in parts["validation"]
    }
    if shared:
        raise ValueError(f"{len(shared)} premisas están en entrenamiento y validación")


def describe(parts: dict[str, list[dict[str, str]]]) -> dict[str, Any]:
    """Conteos por etiqueta y huella de los ids de cada parte (sin texto)."""
    out: dict[str, Any] = {}
    for name, rows in parts.items():
        ids = sorted(row["ID"] for row in rows)
        out[name] = {
            "pairs": len(rows),
            "premises": len({premise_key(row["Premise"]) for row in rows}),
            "labels": dict(Counter(inferes.LABELS[row["Label"]] for row in rows)),
            "ids_sha256": hashlib.sha256("\n".join(ids).encode()).hexdigest(),
        }
    return out


def main() -> None:
    """Escribe el manifiesto y los ficheros de entrenamiento y validación."""
    parser = argparse.ArgumentParser(description="P1: datos del reentrenamiento")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    args = parser.parse_args()
    rows = inferes.load_rows(args.input, "train")
    parts = split(rows)
    check_disjoint(parts)
    manifest = {
        "source": "venelin/inferes train.csv",
        "source_sha256": hashlib.sha256(args.input.read_bytes()).hexdigest(),
        "parts": describe(parts),
    }
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    for name in ("train", "validation"):
        with (DATA_DIR / f"{name}.jsonl").open("w", encoding="utf-8") as handle:
            for row in parts[name]:
                record = {
                    "id": row["ID"],
                    "premise": row["Premise"],
                    "hypothesis": row["Hypothesis"],
                    "label": inferes.LABELS[row["Label"]],
                }
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
