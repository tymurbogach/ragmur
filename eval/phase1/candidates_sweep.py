"""C01: ¿mejoran los resultados si el reordenador recibe más candidatos?

Corre el examen MLDR-es (el mismo de R04: 9.551 documentos, 200 consultas `dev` y
200 `test`) con el reordenador sobre 30, 50 y 100 candidatos de la fusión. Se
elige en la mitad de selección de `dev`, se confirma en la de confirmación de
`dev` y `test` solo se informa. `DECISIONS.md` §3.40 mantiene 30 salvo que la
confirmación muestre ganancia.

Uso: `uv run python -m eval.phase1.candidates_sweep run` (Skynet) y después
`uv run python -m eval.phase1.candidates_sweep report`.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from eval.phase1 import datasets, search_ext, search_mldr
from eval.phase1.runner import REPO_ROOT, write_json

SWEEP = (30, 50, 100)
ROWS_DIR = REPO_ROOT / "eval" / "results" / "phase1" / "per_query" / "c01"
C01_DATE = "2026-12-05"
MIN_GAIN = 0.015  # ganancia mínima de hit@5 en confirmación para cambiar de 30


def stage_key(candidates: int) -> str:
    """Clave de la fila para un número de candidatos (30 es la etapa `rerank`)."""
    return "rerank" if candidates == 30 else f"rerank_c{candidates}"


def dedup(ids: Sequence[str]) -> list[str]:
    """Quita repetidos conservando el orden."""
    seen: set[str] = set()
    out: list[str] = []
    for item in ids:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def case_scores(ranked: Sequence[str], relevant: set[str]) -> dict[str, float]:
    """hit@1, hit@5 y RR@10 de una consulta a nivel de documento."""
    docs = dedup(ranked)
    first = next((i for i, doc in enumerate(docs[:10], start=1) if doc in relevant), None)
    return {
        "hit1": 1.0 if relevant & set(docs[:1]) else 0.0,
        "hit5": 1.0 if relevant & set(docs[:5]) else 0.0,
        "rr10": 1.0 / first if first else 0.0,
    }


def aggregate(
    rows: Sequence[Mapping[str, Any]],
    cases: Mapping[str, Mapping[str, Any]],
    candidates: int,
    *,
    split: str,
    half: str | None,
) -> dict[str, float]:
    """Medias de hit@1, hit@5 y MRR@10 de una partición (y mitad, si se pide)."""
    totals = {"hit1": 0.0, "hit5": 0.0, "rr10": 0.0}
    count = 0
    for row in rows:
        case = cases[str(row["id"])]
        if case["split"] != split or (half is not None and case["half"] != half):
            continue
        scores = case_scores(row.get(stage_key(candidates), []), set(case["relevant_ids"]))
        for key, value in scores.items():
            totals[key] += value
        count += 1
    return {"n": float(count), **{k: v / count if count else 0.0 for k, v in totals.items()}}


def decide(
    rows: Sequence[Mapping[str, Any]], cases: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    """Elige en selección y confirma; devuelve tablas y la decisión."""
    table: dict[str, dict[str, dict[str, float]]] = {}
    for n in SWEEP:
        table[str(n)] = {
            "selection": aggregate(rows, cases, n, split="dev", half="selection"),
            "confirmation": aggregate(rows, cases, n, split="dev", half="confirmation"),
            "dev": aggregate(rows, cases, n, split="dev", half=None),
            "test": aggregate(rows, cases, n, split="test", half=None),
        }
    best = max(
        SWEEP,
        key=lambda n: (table[str(n)]["selection"]["hit5"], table[str(n)]["selection"]["rr10"], -n),
    )
    gain = table[str(best)]["confirmation"]["hit5"] - table["30"]["confirmation"]["hit5"]
    mrr_gain = table[str(best)]["confirmation"]["rr10"] - table["30"]["confirmation"]["rr10"]
    adopt = best != 30 and gain >= MIN_GAIN and mrr_gain >= 0
    return {
        "table": table,
        "best_in_selection": best,
        "confirmation_gain_hit5": gain,
        "confirmation_gain_mrr10": mrr_gain,
        "decision": best if adopt else 30,
    }


def load_cases() -> dict[str, dict[str, Any]]:
    """Casos del examen MLDR preparado, por id."""
    with gzip.open(
        datasets.PREPARED_DIR / search_mldr.MLDR_PREPARED_NAME, "rt", encoding="utf-8"
    ) as stream:
        prepared = json.load(stream)
    return {str(case["id"]): case for case in prepared["cases"]}


def render(result: Mapping[str, Any]) -> str:
    """Informe en español sencillo."""
    lines = [
        f"# C01: candidatos del reordenador ({C01_DATE})",
        "",
        "Pregunta: ¿mejora la búsqueda si el reordenador recibe 50 o 100 candidatos en vez de 30?",
        "Examen: MLDR-es completo (9.551 documentos), 200 consultas `dev` y 200 `test`. Nivel de documento.",  # noqa: E501
        "`hit@k`: parte de consultas con un documento relevante entre los k primeros. `MRR@10`: media",  # noqa: E501
        "de 1/posición del primer relevante (0 si no sale en los 10 primeros).",
        "",
        "Disciplina: se elige en la mitad de selección de `dev`, se confirma en la de confirmación y",  # noqa: E501
        "`test` solo se informa. Se cambia de 30 solo si la confirmación gana al menos 1,5 puntos de",  # noqa: E501
        "hit@5 sin perder MRR. Ningún LLM interviene. Hardware: RTX 5080 (Skynet).",
        "",
        "| Candidatos | Parte | n | hit@1 | hit@5 | MRR@10 |",
        "|---|---|---|---|---|---|",
    ]
    for n, parts in result["table"].items():
        for name in ("selection", "confirmation", "dev", "test"):
            cell = parts[name]
            lines.append(
                f"| {n} | {name} | {int(cell['n'])} | {cell['hit1']:.3f} | {cell['hit5']:.3f} | {cell['rr10']:.3f} |"  # noqa: E501
            )
    lines += [
        "",
        f"Mejor en selección: {result['best_in_selection']} candidatos.",
        f"Ganancia en confirmación frente a 30: hit@5 {result['confirmation_gain_hit5']:+.3f}, "
        f"MRR@10 {result['confirmation_gain_mrr10']:+.3f}.",
        f"**Decisión: {result['decision']} candidatos.**",
    ]
    return "\n".join(lines) + "\n"


def run_remote(directory: Path) -> list[dict[str, Any]]:
    """Corre el examen con el barrido activado y guarda las filas por consulta."""
    os.environ["RAGMUR_SEARCH_SWEEP"] = ",".join(str(n) for n in SWEEP if n != 30)
    directory.mkdir(parents=True, exist_ok=True)
    log_path = directory / "candidates_sweep.log"

    def log(message: str) -> None:
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(message + "\n")

    payload = search_ext.run_remote(
        "skynet-ts",
        directory.name,
        directory,
        log,
        log_path,
        time.time() + 10800.0,
        search_mldr.MLDR_PREPARED_NAME,
    )
    rows = payload.get("rows")
    if not isinstance(rows, list):
        raise ValueError("el cálculo no devolvió filas")
    ROWS_DIR.mkdir(parents=True, exist_ok=True)
    write_json(ROWS_DIR / "rows.json", {"rows": rows})
    return rows


def main() -> int:
    """`run` calcula en Skynet; `report` analiza las filas guardadas."""
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.candidates_sweep")
    parser.add_argument("action", choices=("run", "report"))
    args = parser.parse_args()
    if args.action == "run":
        run_remote(ROWS_DIR.parent / f"c01-{int(time.time())}")
    rows = json.loads((ROWS_DIR / "rows.json").read_text(encoding="utf-8"))["rows"]
    result = decide(rows, load_cases())
    results = REPO_ROOT / "eval" / "results"
    write_json(results / f"candidates-{C01_DATE}.json", {"date": C01_DATE, **result})
    (results / f"candidates-{C01_DATE}.md").write_text(render(result), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
