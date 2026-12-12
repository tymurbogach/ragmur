"""Cargador sellado de esXNLI-es (ciclo Q, Q00).

esXNLI (Artetxe et al., 2020) tiene 2.490 pares escritos de origen en español:
una premisa de la web y tres hipótesis por premisa, una por clase. Cada par
trae la etiqueta de quien lo escribió (un solo anotador).

Mapa a dos clases del verificador:

- `entailment` → apoyada (`supported`).
- `neutral` y `contradiction` → no apoyada (`unsupported`).

Se guarda la clase original, el género, `promptID` (grupo: la premisa) y
`pairID`.

Mitades A y B: por el hash SHA-256 de `HALF_SALT + promptID`, con la función
`eval.phase1.nli_data.half_of` (`selection` → A, `confirmation` → B). Las tres
hipótesis de una premisa caen siempre en la misma mitad. Solo la mitad A es
examen en el ciclo Q. La mitad B es reserva sellada: su lector exige
`allow_reserve=True` y nada del ciclo Q lo llama.

El fichero no declara licencia: solo evaluación privada, nunca en Git.
Acceso: el único accesor de las filas de examen es
`eval.external.leak_check.q_exams`. `_exam_pairs` es interna (filas antes del
filtro anti-fuga) y solo la usan `q_exams` y la pasada anti-fuga 2 (Q01).

Sellado: este módulo nunca imprime ni registra textos; solo recuentos.
"""

from __future__ import annotations

import csv
import logging
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

from eval.external.registry import default_root, ensure_file
from eval.phase1.nli_data import half_of

logger = logging.getLogger(__name__)

DATASET: Final[str] = "esxnli"
RELATIVE_PATH: Final[str] = "esxnli/esxnli.tsv"
LANGUAGE: Final[str] = "es"
# Sal del reparto en mitades. Cambiarla cambia las mitades: no se toca en el ciclo Q.
HALF_SALT: Final[str] = "ragmur-q-2026-12-12:esxnli:"
LABELS: Final[dict[str, Literal["supported", "unsupported"]]] = {
    "entailment": "supported",
    "neutral": "unsupported",
    "contradiction": "unsupported",
}

Half = Literal["A", "B"]


class SealedReserveError(RuntimeError):
    """Alguien pidió la mitad B sin `allow_reserve=True`."""


@dataclass(frozen=True, slots=True)
class EsxnliPair:
    """Un par de esXNLI-es con su etiqueta de dos clases y su clase original."""

    pair_id: str
    prompt_id: str
    premise: str
    hypothesis: str
    gold_label: str
    label: Literal["supported", "unsupported"]
    genre: str
    half: Half


def half_of_prompt(prompt_id: str) -> Half:
    """Mitad estable de una premisa por el hash de `HALF_SALT + promptID`."""
    return "A" if half_of(f"{HALF_SALT}{prompt_id}") == "selection" else "B"


def _iter_pairs(path: Path) -> Iterator[EsxnliPair]:
    """Filas en español del TSV, de una en una. Sin comillas: el TSV no las usa."""
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle, delimiter="\t", quoting=csv.QUOTE_NONE)
        header = next(reader)
        column = {name: index for index, name in enumerate(header)}
        for values in reader:
            if len(values) != len(header):
                raise ValueError(f"fila con {len(values)} columnas; se esperaban {len(header)}")
            if values[column["language"]] != LANGUAGE:
                continue
            gold = values[column["gold_label"]]
            if gold not in LABELS:
                raise ValueError(f"clase desconocida en esXNLI: {gold!r}")
            prompt_id = values[column["promptID"]]
            yield EsxnliPair(
                pair_id=f"esxnli-es-{values[column['pairID']]}",
                prompt_id=prompt_id,
                premise=values[column["sentence1"]],
                hypothesis=values[column["sentence2"]],
                gold_label=gold,
                label=LABELS[gold],
                genre=values[column["genre"]],
                half=half_of_prompt(prompt_id),
            )


def _path(root: Path | None) -> Path:
    return ensure_file(RELATIVE_PATH, root if root is not None else default_root())


def _exam_pairs(root: Path | None = None) -> list[EsxnliPair]:
    """Mitad A ANTES de la pasada anti-fuga: interna, no es el examen.

    El único acceso a las filas de examen es `eval.external.leak_check.q_exams`.
    Q06 no debe llamar aquí.
    """
    pairs = [pair for pair in _iter_pairs(_path(root)) if pair.half == "A"]
    logger.info("esxnli-es: %d pares en la mitad A", len(pairs))
    return pairs


def reserve_pairs(root: Path | None = None, *, allow_reserve: bool = False) -> list[EsxnliPair]:
    """Mitad B, reserva sellada. Falla salvo que se pida con `allow_reserve=True`."""
    if not allow_reserve:
        raise SealedReserveError("la mitad B de esXNLI es reserva sellada: no se lee en el ciclo Q")
    return [pair for pair in _iter_pairs(_path(root)) if pair.half == "B"]


def counts(root: Path | None = None) -> dict[str, dict[str, int]]:
    """Recuentos por mitad, clase original y género (nunca texto ni filas)."""
    by_half_class: Counter[tuple[str, str]] = Counter()
    by_half_genre: Counter[tuple[str, str]] = Counter()
    prompts: dict[str, set[str]] = {"A": set(), "B": set()}
    for pair in _iter_pairs(_path(root)):
        by_half_class[(pair.half, pair.gold_label)] += 1
        by_half_genre[(pair.half, pair.genre)] += 1
        prompts[pair.half].add(pair.prompt_id)
    result: dict[str, dict[str, int]] = {}
    for half in ("A", "B"):
        classes = {gold: by_half_class[(half, gold)] for gold in LABELS}
        genres = {g: n for (h, g), n in sorted(by_half_genre.items()) if h == half}
        result[half] = {
            **classes,
            "supported": classes["entailment"],
            "unsupported": classes["neutral"] + classes["contradiction"],
            "total": sum(classes.values()),
            "prompts": len(prompts[half]),
            **{f"genre:{genre}": number for genre, number in genres.items()},
        }
    return result
