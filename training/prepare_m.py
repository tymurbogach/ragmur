"""M02: datos del ciclo M (ver `training/PLAN.md`, sección «Ciclo M»).

Reutiliza los ficheros del ciclo Y para el español y añade los del inglés. Salida fuera
de Git en `training/.data/m/`; en Git solo `training/data/manifest_m.json`, sin texto.

- `dev_aggrefact`: 3.000 filas de LLM-AggreFact `dev` sin su parte RAGTruth (práctica).
- `exam_memerag_en`: MEMERAG-en (examen en inglés).
- `exam_ragtruth`: RAGTruth `test` sin los ids de `info_ragtruth` (examen en inglés).

El examen de frases en español (temas 6 y 10 de InferES `train.csv`) solo se escribe
con `--exam-inferes`, en M06 (orden expresa del usuario del 2026-12-10, D2).
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any, Final

from eval import inferes
from training import prepare, prepare_x, prepare_y
from training.filler import digest

OUT_DIR: Final[Path] = Path("training/.data/m")
Y_DIR: Final[Path] = Path("training/.data/y")
MANIFEST: Final[Path] = Path("training/data/manifest_m.json")
Y_MANIFEST: Final[Path] = Path("training/data/manifest_y.json")
FROM_Y: Final[tuple[str, ...]] = (
    "dev_seahorse",
    "dev_inferes",
    "dev_ragtruth",
    "exam_seahorse",
    "exam_memerag_es",
    "guard_eu",
)
AGGREFACT_ROWS: Final[int] = 3000
RAGTRUTH_EXAM_ROWS: Final[int] = 4000

Row = dict[str, Any]


def aggrefact_rows(records: list[dict[str, Any]], count: int) -> list[Row]:
    """Muestra estable de LLM-AggreFact sin RAGTruth. Etiqueta 1 es «apoyada»."""
    rows = [
        {
            "id": f"agg-{record['dataset']}-{number}",
            "source": f"aggrefact/{record['dataset']}",
            "premises": [str(record["doc"])],
            "hypothesis": " ".join(str(record["claim"]).split()),
            "label": "supported" if int(record["label"]) == 1 else "not_supported",
            "group": prepare_x.text_key(str(record["doc"])),
            "topic": prepare_x.text_key(str(record["doc"])),
        }
        for number, record in enumerate(records)
        if record["dataset"] != "RAGTruth" and str(record["claim"]).strip()
    ]
    return sorted(rows, key=lambda row: digest(str(row["id"])))[:count]


def shared_premises(left: list[Row], right: list[Row]) -> int:
    """Cuántos textos de apoyo aparecen en los dos conjuntos."""
    keys = {prepare_x.text_key(p) for row in left for p in row["premises"]}
    return len(keys & {prepare_x.text_key(p) for row in right for p in row["premises"]})


def exam_inferes() -> dict[str, Any]:
    """M06: temas 6 y 10 de InferES `train.csv` con la misma forma que `dev_inferes`."""
    parts = prepare.split(inferes.load_rows(prepare_x.INFERES_CSV, "train"))
    prepare.check_disjoint(parts)
    rows = prepare_y.with_fillers(prepare_y.inferes_rows(parts["exam"]))
    seen = [
        *prepare_y.read_jsonl(Y_DIR / "train.jsonl"),
        *prepare_y.read_jsonl(OUT_DIR / "dev_inferes.jsonl"),
    ]
    leaks = shared_premises(rows, seen)
    if leaks:
        raise ValueError(f"{leaks} textos del examen InferES aparecen en entrenamiento o práctica")
    prepare_x.write_jsonl(OUT_DIR / "exam_inferes.jsonl", rows)
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    manifest["parts"]["exam_inferes"] = prepare_x.describe(rows)
    manifest["shared_premises"]["exam_inferes_vs_train_and_practice"] = leaks
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest["parts"]["exam_inferes"]  # type: ignore[no-any-return]


def main() -> None:
    """Copia los ficheros de Y, construye los del inglés y comprueba fugas."""
    import pyarrow.parquet as pq  # type: ignore[import-untyped]

    parser = argparse.ArgumentParser(description="M02: datos del ciclo M")
    parser.add_argument("--data-dir", type=Path, default=prepare_x.DEFAULT_DATA_DIR)
    parser.add_argument("--exam-inferes", action="store_true", help="solo en M06")
    args = parser.parse_args()
    if args.exam_inferes:
        sys.stdout.write(json.dumps(exam_inferes(), indent=2) + "\n")
        return
    data: Path = args.data_dir
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    y_parts = json.loads(Y_MANIFEST.read_text(encoding="utf-8"))["parts"]
    written: dict[str, list[Row]] = {}
    for name in FROM_Y:
        rows = prepare_y.read_jsonl(Y_DIR / f"{name}.jsonl")
        if prepare_x.describe(rows)["ids_sha256"] != y_parts[name]["ids_sha256"]:
            raise ValueError(f"{name} no coincide con el manifiesto del ciclo Y")
        shutil.copyfile(Y_DIR / f"{name}.jsonl", OUT_DIR / f"{name}.jsonl")
        written[name] = rows

    dev = next(data.glob("llm_aggrefact/**/dev-*.parquet"))
    written["dev_aggrefact"] = aggrefact_rows(pq.read_table(dev).to_pylist(), AGGREFACT_ROWS)
    written["exam_memerag_en"] = prepare_x.memerag_pairs(data / "memerag" / "en.jsonl")

    responses = prepare_y.read_jsonl(data / "ragtruth" / "response.jsonl")
    sources = {
        s["source_id"]: s for s in prepare_y.read_jsonl(data / "ragtruth" / "source_info.jsonl")
    }
    seen = {row["id"] for row in prepare_y.read_jsonl(Y_DIR / "info_ragtruth.jsonl")}
    test = [
        r
        for r in prepare_y.ragtruth_pairs(responses, sources, "test", set())
        if r["id"] not in seen
    ]
    exam = prepare_y.with_fillers(prepare_y.sample(test, RAGTRUTH_EXAM_ROWS))
    practice_keys = {
        prepare_x.text_key(p)
        for row in [*written["dev_aggrefact"], *written["dev_ragtruth"]]
        for p in row["premises"]
    }
    written["exam_ragtruth"] = [
        row
        for row in exam
        if not any(prepare_x.text_key(p) in practice_keys for p in row["premises"])
    ]
    dropped_exam_rows = len(exam) - len(written["exam_ragtruth"])

    for name in ("dev_aggrefact", "exam_memerag_en", "exam_ragtruth"):
        prepare_x.write_jsonl(OUT_DIR / f"{name}.jsonl", written[name])

    train = prepare_y.read_jsonl(Y_DIR / "train.jsonl")
    practice = [*written["dev_aggrefact"], *written["dev_ragtruth"]]
    exams = [*written["exam_memerag_en"], *written["exam_ragtruth"]]
    leaks = {
        "en_practice_vs_en_exam": shared_premises(practice, exams),
        "y_train_vs_en_exam": shared_premises(train, exams),
        "y_train_vs_en_practice": shared_premises(train, written["dev_aggrefact"]),
    }
    if leaks["en_practice_vs_en_exam"] or leaks["y_train_vs_en_exam"]:
        raise ValueError(f"textos compartidos con el examen: {leaks}")
    manifest = {
        "shared_premises": leaks,
        "exam_rows_dropped_for_practice_overlap": dropped_exam_rows,
        "parts": {name: prepare_x.describe(rows) for name, rows in written.items()},
    }
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    sys.stdout.write(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
