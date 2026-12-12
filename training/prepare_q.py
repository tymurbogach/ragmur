"""Q04: prepara la práctica del ciclo Q en `training/.data/q`.

Copia los tres conjuntos de práctica de M y los construidos de práctica, tras comprobar la
huella SHA-256 que fija `training/PLAN.md`. Escribe además `practice_constructed.meta.json`
(id -> tipo, clase, subtipo y detalle), sin texto, para los desgloses de `select_q`.

Los exámenes no se preparan aquí: esta carpeta viaja a Skynet en cada paso de práctica.
"""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path
from typing import Final

from training import select_q

logger = logging.getLogger(__name__)

DATA: Final[Path] = Path("training/.data/q")
SHARE: Final[Path] = Path.home() / ".local/share/ragmur"
M_SETS: Final[dict[str, str]] = {
    "dev_seahorse": "training/.data/m/dev_seahorse.jsonl",
    "dev_inferes": "training/.data/m/dev_inferes.jsonl",
    "exam_memerag_es": "training/.data/m/exam_memerag_es.jsonl",
}
PRACTICE_BUILT: Final[str] = "q/constructed/practice.jsonl"
META_FIELDS: Final[tuple[str, ...]] = ("type", "class", "subtype", "detail")


def checked(path: Path, key: str) -> Path:
    """Devuelve la ruta si su SHA-256 coincide con la preinscrita; si no, falla."""
    found = select_q.sha256(path)
    if found != select_q.INPUT_SHA256[key]:
        raise ValueError(f"{path}: SHA-256 {found} no es el preinscrito")
    return path


def metadata(rows: list[dict[str, object]]) -> dict[str, dict[str, object]]:
    """Solo los campos de desglose de cada fila, nunca texto."""
    return {str(r["id"]): {k: r[k] for k in META_FIELDS if k in r} for r in rows}


def practice(data: Path = DATA, share: Path = SHARE) -> dict[str, int]:
    """Escribe los cuatro conjuntos de práctica y devuelve sus filas."""
    data.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    for name, key in M_SETS.items():
        source = checked(Path(key), key)
        shutil.copyfile(source, data / f"{name}.jsonl")
        counts[name] = sum(1 for _ in source.open(encoding="utf-8"))
    source = checked(share / PRACTICE_BUILT, PRACTICE_BUILT)
    rows = [json.loads(line) for line in source.read_text(encoding="utf-8").splitlines()]
    shutil.copyfile(source, data / "practice_constructed.jsonl")
    (data / "practice_constructed.meta.json").write_text(
        json.dumps(metadata(rows)), encoding="utf-8"
    )
    counts["practice_constructed"] = len(rows)
    return counts


def main() -> None:
    """Prepara la práctica y escribe los recuentos en el registro."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logger.info("práctica preparada: %s", practice())


if __name__ == "__main__":
    main()
