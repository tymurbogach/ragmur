"""Segunda opinión de un LLM sobre los veredictos del verificador en español.

No ejecuta modelos. Lee las filas que ya escriben `eval.phase1.nli_compute` (el
verificador actual) y `eval.phase1.llm_verify` (el LLM) y calcula, con el mismo
programa de puntuación, qué pasa si se combinan. Las reglas de paso están fijadas
en `eval/results/second-opinion-2026-12-07.md` antes de medir.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any, Final

from eval.phase1 import nli_select

# Umbral de respaldo del servicio (`DECISIONS.md` §3.35).
BASE_THRESHOLD: Final[float] = 0.90
MAX_FALSE_SUPPORT: Final[float] = 0.05
GATE_SPLITS: Final[tuple[str, ...]] = ("confirmation", "eu")
POLICIES: Final[tuple[str, ...]] = ("base", "llm", "either", "both")


def policy_verdict(policy: str, base: str, llm: str) -> str:
    """Veredicto final: `either` apoya si apoya alguno; `both`, solo si apoyan los dos."""
    if policy == "base":
        return base
    if policy == "llm":
        return llm
    if policy == "either":
        return "supported" if "supported" in (base, llm) else base
    if policy == "both":
        return nli_select.combine_verdict(base, llm)
    raise ValueError(f"política desconocida: {policy}")


def table(
    nli: dict[str, Any], llm_rows: list[dict[str, Any]]
) -> dict[str, dict[str, nli_select.Figures]]:
    """FS y recall por mitad y política; falla si los pares no coinciden."""
    halves = nli_select.split_inferes(nli["rows"])
    splits = {
        "selection": (halves["selection"], "inferes"),
        "confirmation": (halves["confirmation"], "inferes"),
        "eu": (nli["eu_rows"], "eu"),
    }
    for source, base_rows in (("inferes", halves["global"]), ("eu", nli["eu_rows"])):
        llm_source = [row for row in llm_rows if row["set"] == source]
        nli_select.check_same_ids(base_rows, llm_source, source)
    by_key = {(row["set"], str(row["id"])): row for row in llm_rows}
    result: dict[str, dict[str, nli_select.Figures]] = {}
    for split, (rows, source) in splits.items():
        pairs: dict[str, list[tuple[str, str]]] = {policy: [] for policy in POLICIES}
        for row in rows:
            other = by_key[(source, str(row["id"]))]
            if other["y"] != row["y"]:
                raise ValueError(f"etiqueta distinta en {source} {row['id']}")
            base = nli_select.verdict_at(float(row["e"]), float(row["c"]), BASE_THRESHOLD)
            for policy in POLICIES:
                pairs[policy].append((str(row["y"]), policy_verdict(policy, base, str(other["v"]))))
        result[split] = {policy: nli_select.figures(pairs[policy]) for policy in POLICIES}
    return result


def passes(figures: dict[str, dict[str, nli_select.Figures]], policy: str) -> bool:
    """Pasa si en confirmación y en EU hay FS <= 5 % y más recall que la base."""
    return all(
        figures[split][policy].fs <= MAX_FALSE_SUPPORT
        and figures[split][policy].recall > figures[split]["base"].recall
        for split in GATE_SPLITS
    )


def main(argv: list[str] | None = None) -> int:
    """Escribe el JSON con las cifras y el resultado de la puerta."""
    parser = argparse.ArgumentParser(prog="python -m eval.second_opinion")
    parser.add_argument("--nli", type=Path, required=True, help="nli-rows.json de la base")
    parser.add_argument("--llm", type=Path, required=True, help="llm-rows.jsonl del LLM")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    nli = nli_select.load_nli_file(args.nli)
    figures = table(nli, nli_select.load_llm_file(args.llm))
    payload = {
        "base_model": nli["model"],
        "base_threshold": BASE_THRESHOLD,
        "figures": {
            split: {policy: asdict(value) for policy, value in row.items()}
            for split, row in figures.items()
        },
        "passes": {policy: passes(figures, policy) for policy in ("llm", "either", "both")},
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    sys.stdout.write(json.dumps(payload, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
