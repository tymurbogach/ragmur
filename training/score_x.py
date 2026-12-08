"""X02/X03/X04: puntúa ficheros del ciclo X por el mismo camino que `/verify`.

Cada premisa se puntúa con la clase del servicio (ventanas incluidas) y de cada frase se
guarda el máximo de apoyo y el máximo de contradicción entre sus premisas, como hace la
ruta `/v1/verify`. La salida no contiene texto: id, etiqueta, grupo y cifras (los máximos
y las de cada premisa).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any, Final, Protocol

logger = logging.getLogger(__name__)

PAIRS_PER_CALL: Final[int] = 32


class Verifier(Protocol):
    """Lo que se usa de `NliVerifier` y `MiniCheckVerifier`."""

    def check_hypothesis(self, hypothesis: str) -> None: ...

    def score_pairs(
        self, premises: list[str], hypotheses: list[str], batch_size: int
    ) -> list[tuple[float, float]]: ...


def score_rows(
    verifier: Verifier, rows: list[dict[str, Any]], batch_size: int
) -> list[dict[str, Any]]:
    """Máximos de apoyo y contradicción por fila.

    `/verify` rechaza una frase que no cabe en el modelo. Esa fila queda con apoyo 0 (no
    se acepta) y marcada como `rejected`.
    """
    rejected: set[int] = set()
    for number, row in enumerate(rows):
        try:
            verifier.check_hypothesis(row["hypothesis"])
        except ValueError:
            rejected.add(number)
    flat = [
        (number, premise, row["hypothesis"])
        for number, row in enumerate(rows)
        if number not in rejected
        for premise in row["premises"]
    ]
    best = [[0.0, 0.0] for _ in rows]
    each: list[list[tuple[float, float]]] = [[] for _ in rows]
    for start in range(0, len(flat), PAIRS_PER_CALL):
        chunk = flat[start : start + PAIRS_PER_CALL]
        scores = verifier.score_pairs(
            [p for _, p, _ in chunk], [h for _, _, h in chunk], batch_size
        )
        for (number, _, _), (entailment, contradiction) in zip(chunk, scores, strict=True):
            each[number].append((entailment, contradiction))
            best[number][0] = max(best[number][0], entailment)
            best[number][1] = max(best[number][1], contradiction)
    return [
        {
            "id": row["id"],
            "label": row["label"],
            "group": row["group"],
            "entailment": entailment,
            "contradiction": contradiction,
            "rejected": number in rejected,
            "per_premise": each[number],
        }
        for number, (row, (entailment, contradiction)) in enumerate(zip(rows, best, strict=True))
    ]


def load_verifier(model: str | None, english: bool) -> tuple[Verifier, str]:
    """El verificador del servicio, o un punto guardado en una carpeta."""
    from ragmur.core.config import get_settings
    from ragmur.verification.minicheck import load_english_verifier
    from ragmur.verification.nli import NliVerifier

    settings = get_settings()
    if english:
        verifier = load_english_verifier(settings)
        if verifier is None:
            raise ValueError("el verificador en inglés está desactivado")
        return verifier, str(settings.nli_en_model)
    name = model or settings.nli_model
    return (
        NliVerifier(
            name,
            settings.nli_revision,
            settings.resolved_device,
            settings.model_cache_dir,
            max_windows=100_000,
        ),
        name,
    )


def main() -> None:
    """Puntúa cada fichero de entrada y escribe `<nombre>.scores.json`."""
    parser = argparse.ArgumentParser(description="Puntúa por el camino de /verify")
    parser.add_argument("inputs", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", default=None, help="carpeta de un punto guardado")
    parser.add_argument("--english", action="store_true", help="usa el verificador en inglés")
    parser.add_argument("--batch-size", type=int, default=16)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    verifier, name = load_verifier(args.model, args.english)
    args.output.mkdir(parents=True, exist_ok=True)
    for path in args.inputs:
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        started = time.monotonic()
        scored = score_rows(verifier, rows, args.batch_size)
        seconds = round(time.monotonic() - started, 1)
        (args.output / f"{path.stem}.scores.json").write_text(
            json.dumps({"model": name, "seconds": seconds, "rows": scored}), encoding="utf-8"
        )
        logger.info("%s: %d filas en %s s", path.stem, len(scored), seconds)
    sys.stdout.write("ok\n")


if __name__ == "__main__":
    main()
