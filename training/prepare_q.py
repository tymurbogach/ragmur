"""Q04: prepara la práctica del ciclo Q en `training/.data/q`.

Copia los tres conjuntos de práctica de M y los construidos de práctica, tras comprobar la
huella SHA-256 que fija `training/PLAN.md`. Escribe además `practice_constructed.meta.json`
(id -> tipo, clase, subtipo y detalle), sin texto, para los desgloses de `select_q`.

`exam()` (Q06) escribe los cuatro exámenes con el protocolo de M06. Solo se llama justo
antes de la única lectura: esta carpeta viaja a Skynet en cada paso.
"""

from __future__ import annotations

import json
import logging
import shutil
import sys
from pathlib import Path
from typing import Any, Final

from eval.external import leak_check
from training import prepare_y, select_q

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


EXAM_BUILT: Final[str] = "q/constructed/exam.jsonl"
EXAM_RAGQUAS: Final[str] = "q/constructed/ragquas_exam.jsonl"
EXAM_ROWS: Final[dict[str, int]] = {
    "exam_mface": 626,
    "exam_esxnli_a": 1208,
    "exam_constructed": 4000,
    "exam_ragquas": 36,
}


def system_group(system: str) -> str:
    """Grupo de sistema de mFACE para el informe (humano, controlado, mejor ROUGE o NLI)."""
    if system == "human":
        return "human"
    if "controlled" in system:
        return "controlled"
    for group in ("best_rouge", "best_nli"):
        if system.endswith(group):
            return group
    raise ValueError(f"sistema de mFACE desconocido: {system!r}")


def write(data: Path, name: str, rows: list[dict[str, Any]]) -> None:
    """Escribe un conjunto y sus metadatos sin texto."""
    with (data / f"{name}.jsonl").open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    fields = {r["id"]: r.get("meta", {}) for r in rows}
    (data / f"{name}.meta.json").write_text(json.dumps(fields), encoding="utf-8")


def exam(data: Path = DATA, share: Path = SHARE) -> dict[str, int]:
    """Q06: mFACE-es, esXNLI A, construidos y RAGQuAS, listos para puntuar una vez.

    mFACE: artículo entero como premisa (el verificador lo parte en ventanas de 512 con
    solape 50) y el resumen entero como frase. esXNLI: la premisa. Los dos con 4 rellenos
    de otros grupos del mismo conjunto (`prepare_y.with_fillers`), como en M06.
    """
    exams = leak_check.q_exams()
    mface_rows = prepare_y.with_fillers(
        [
            {
                "id": pair.pair_id,
                "premises": [pair.article],
                "hypothesis": pair.summary,
                "label": pair.label,
                "group": pair.doc_id,
                "topic": pair.doc_id,
                "meta": {
                    "system_group": sorted({system_group(s) for s in pair.systems}),
                    "unanimous": pair.unanimous,
                },
            }
            for pair in exams.mface
        ]
    )
    esxnli_rows = prepare_y.with_fillers(
        [
            {
                "id": pair.pair_id,
                "premises": [pair.premise],
                "hypothesis": pair.hypothesis,
                "label": pair.label,
                "group": pair.prompt_id,
                "topic": pair.prompt_id,
                "meta": {"gold": pair.gold_label, "genre": pair.genre},
            }
            for pair in exams.esxnli_a
        ]
    )
    built: dict[str, list[dict[str, Any]]] = {}
    for name, key in (("exam_constructed", EXAM_BUILT), ("exam_ragquas", EXAM_RAGQUAS)):
        source = checked(share / key, key)
        rows = [json.loads(line) for line in source.read_text(encoding="utf-8").splitlines()]
        built[name] = [r | {"meta": metadata([r])[str(r["id"])]} for r in rows]
    sets = {"exam_mface": mface_rows, "exam_esxnli_a": esxnli_rows, **built}
    found = {name: len(rows) for name, rows in sets.items()}
    if found != EXAM_ROWS:
        raise ValueError(f"filas de examen {found} distintas de las preinscritas {EXAM_ROWS}")
    data.mkdir(parents=True, exist_ok=True)
    for name, rows in sets.items():
        write(data, name, rows)
    return {name: len(rows) for name, rows in sets.items()}


def main() -> None:
    """Prepara la práctica, o los exámenes con `exam`, y escribe solo recuentos."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if sys.argv[1:] == ["exam"]:
        logger.info("exámenes preparados: %s", exam())
    else:
        logger.info("práctica preparada: %s", practice())


if __name__ == "__main__":
    main()
