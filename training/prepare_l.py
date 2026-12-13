"""Datos del ciclo L en `training/.data/l`.

- `practice`: la práctica de Q04 (vía `prepare_q.practice`) y los tres exámenes ya leídos
  en Q06 (esXNLI A, mFACE y construidos), que en L son práctica.
- `exam` (L04): la mitad B de esXNLI, sellada desde Q00, tras la pasada anti-fuga contra
  lo que vio B1 (`leak_check.Q_HAYSTACKS`) y contra XNLI-es entero (mDeBERTa vio XNLI).
  Mismo protocolo que Q06: la premisa y 4 rellenos de otros grupos.

Solo escribe recuentos; nunca texto de examen.
"""

from __future__ import annotations

import json
import logging
import shutil
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Final

import pyarrow.parquet as pq  # type: ignore[import-untyped]

from eval.external import esxnli, leak_check
from training import prepare_q, prepare_y, select_q

logger = logging.getLogger(__name__)

DATA: Final[Path] = Path("training/.data/l")
Q_DATA: Final[Path] = Path("training/.data/q")
XNLI: Final[Path] = Path.home() / ".local/share/ragmur/external-benchmarks/xnli_es/es"
XNLI_SPLITS: Final[tuple[str, ...]] = ("train", "validation", "test")
Q06_AS_PRACTICE: Final[tuple[str, ...]] = ("exam_esxnli_a", "exam_mface", "exam_constructed")
EXAM: Final[str] = "exam_esxnli_b"
EXAM_SOURCES: Final[Path] = Path("eval/results/l-2026-12-13/l04-fuentes.json")


def practice(data: Path = DATA) -> dict[str, Any]:
    counts: dict[str, Any] = dict(prepare_q.practice(data=data))
    for name in Q06_AS_PRACTICE:
        for suffix in (".jsonl", ".meta.json"):
            shutil.copyfile(Q_DATA / f"{name}{suffix}", data / f"{name}{suffix}")
        counts[name] = sum(1 for _ in (data / f"{name}.jsonl").open(encoding="utf-8"))
    counts["sha256"] = {
        p.name: select_q.sha256(p) for p in sorted(data.glob("*.jsonl")) if p.is_file()
    }
    return counts


def xnli_texts(folder: Path = XNLI) -> Iterator[tuple[str, str]]:
    """(fuente, texto) de premisas e hipótesis de XNLI-es, sin repetir textos."""
    seen: set[str] = set()
    for split in XNLI_SPLITS:
        table = pq.read_table(folder / f"{split}-00000-of-00001.parquet")
        for column in ("premise", "hypothesis"):
            for text in table.column(column).to_pylist():
                if text and text not in seen:
                    seen.add(text)
                    yield f"xnli_es:{split}", str(text)


def exam(data: Path = DATA, sources: Path = EXAM_SOURCES) -> dict[str, Any]:
    pairs = esxnli.reserve_pairs(allow_reserve=True)

    def seen() -> Iterator[tuple[str, str]]:
        for haystack in leak_check.Q_HAYSTACKS:
            yield from leak_check.iter_haystack(haystack)
        yield from xnli_texts()

    _, kept, report = leak_check.filter_exams([], pairs, seen())
    rows = prepare_y.with_fillers(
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
            for pair in kept
        ]
    )
    data.mkdir(parents=True, exist_ok=True)
    prepare_q.write(data, EXAM, rows)
    summary = {"pairs_in_half_b": len(pairs), "esxnli_b": report["esxnli_a"], "rows": len(rows)}
    summary["index"] = report["index"]
    summary["texts_scanned"] = report["texts_scanned"]
    sources.parent.mkdir(parents=True, exist_ok=True)
    sources.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if sys.argv[1:] == ["exam"]:
        found = exam()
        logger.info("examen preparado: %d filas (%s)", found["rows"], found["esxnli_b"]["kept"])
    else:
        logger.info("práctica preparada: %s", practice())


if __name__ == "__main__":
    main()
