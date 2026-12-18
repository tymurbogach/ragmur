"""Ciclo P: techo de la búsqueda, sin LLM.

Dónde queda el párrafo bueno, antes y después del reordenador.

Plan y puertas, escritos antes de medir: ``eval/results/p-2026-12-18/plan.md``.

    python -m eval.phase1.ceiling prepare --lang es
    python -m eval.phase1.ceiling retrieve --lang es --set dev --tag base  # necesita el buscador
    python -m eval.phase1.ceiling report --lang es --set dev --tags base nostem
    python -m eval.phase1.ceiling misses --lang es --set dev --tag base

Dos exámenes de preguntas de MLQA, ninguno leído por un redactor:

- ``dev``: todas las preguntas de MLQA ``dev``. Sirve para ajustar.
- ``confirm``: 1.500 de MLQA ``test`` que no están en el marcador del ciclo F ni en el examen
  nuevo en español, elegidas por semilla. Se lee una vez por palanca.
"""

from __future__ import annotations

import argparse
import gzip
import json
import logging
import random
import statistics
import sys
import time
from collections.abc import Mapping, Sequence
from typing import Any, Final

import httpx

from eval.phase1 import final, topk
from eval.phase1 import final_score as scoring
from eval.phase1 import router_remote as remote

logger = logging.getLogger(__name__)

SEED: Final = 20261218
CONFIRM_SIZE: Final = 1500
SETS: Final = ("dev", "confirm", "reserve", "reserve2")
KS: Final = (1, 5, 10, 30, 100)
RESULTS: Final = scoring.RESULTS.parent / "p-2026-12-18"


def position(gold: str, docids: Sequence[str]) -> int | None:
    """Posición (desde 1) del primer fragmento del párrafo bueno, o ``None`` si no está."""
    for number, docid in enumerate(docids, start=1):
        if docid == gold:
            return number
    return None


def hit_rate(positions: Sequence[int | None], k: int) -> float:
    return 100 * sum(p is not None and p <= k for p in positions) / len(positions)


def mrr(positions: Sequence[int | None], k: int = 10) -> float:
    return statistics.fmean(1 / p if p is not None and p <= k else 0.0 for p in positions)


def questions_path(lang: str, which: str) -> Any:
    return final.folder(lang) / f"questions.{which}.json"


def prepare(lang: str) -> None:
    source = final.BENCH / f"mlqa_{lang}"
    dev, _ = final.read_mlqa(json.loads((source / "dev.json").read_text("utf-8")))
    test, _ = final.read_mlqa(json.loads((source / "test.json").read_text("utf-8")))
    taken = {
        q["id"] for q in json.loads((final.folder(lang) / "questions.json").read_text("utf-8"))
    }
    fresh = final.folder(lang).parent / "fresh-es" / "cases.jsonl"
    if lang == "es" and fresh.is_file():
        taken |= {row["id"] for row in final.read_jsonl(fresh)}
    free = sorted((q for q in test if q["id"] not in taken), key=lambda q: str(q["id"]))
    random.Random(SEED).shuffle(free)
    chosen = {
        "dev": sorted(dev, key=lambda q: str(q["id"])),
        "confirm": free[:CONFIRM_SIZE],
        "reserve": free[CONFIRM_SIZE : 2 * CONFIRM_SIZE],
        "reserve2": free[2 * CONFIRM_SIZE : 3 * CONFIRM_SIZE],
    }
    for which, rows in chosen.items():
        if not rows:
            continue
        questions_path(lang, which).write_text(json.dumps(rows, ensure_ascii=False), "utf-8")
        sys.stdout.write(f"{lang} {which}: {len(rows)} preguntas\n")


def post(client: httpx.Client, payload: Mapping[str, Any]) -> dict[str, Any]:
    """Una búsqueda, con tres intentos si el buscador corta la conexión."""
    for attempt in range(3):
        try:
            response = client.post(topk.SEARCH_URL, json=payload)
            response.raise_for_status()
            return dict(response.json())
        except httpx.TransportError:
            if attempt == 2:
                raise
            time.sleep(10)
    raise AssertionError("unreachable")


def retrieve(lang: str, which: str, tag: str, candidates: int = 30) -> None:
    questions = json.loads(questions_path(lang, which).read_text("utf-8"))
    target = final.folder(lang) / f"ceiling.{which}.{tag}.jsonl"
    done = {row["id"] for row in final.read_jsonl(target)}
    final.wait_http(f"http://127.0.0.1:{remote.SEARCH_PORT}/health", "el buscador")
    with httpx.Client(timeout=300) as client, target.open("a", encoding="utf-8") as out:
        for number, question in enumerate(questions, start=1):
            if question["id"] in done:
                continue
            views = {}
            milliseconds = {}
            for name, body in (
                ("rrf", {"top_k": 100, "candidates": 100, "rerank": False}),
                ("prod", {"top_k": candidates, "candidates": candidates, "rerank": True}),
            ):
                data = post(client, {"query": question["question"], **body})
                if data["foreign"]:
                    raise SystemExit("la búsqueda devolvió fragmentos de otro tenant o dueño")
                views[name] = [hit["docid"] for hit in data["results"]]
                milliseconds[name] = data["ms"]
            row = {
                "id": question["id"],
                "gold": question["docid"],
                "rrf": position(question["docid"], views["rrf"]),
                "prod": position(question["docid"], views["prod"]),
                "top1": views["prod"][:1],
                "ms": round(float(milliseconds["prod"]), 1),
            }
            out.write(json.dumps(row) + "\n")
            out.flush()
            if number % 300 == 0:
                logger.warning("buscadas %d de %d", number, len(questions))


def figures(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    rrf, prod = [r["rrf"] for r in rows], [r["prod"] for r in rows]
    return {
        "n": len(rows),
        "rrf_hit": {f"@{k}": round(hit_rate(rrf, k), 1) for k in KS},
        "prod_hit": {f"@{k}": round(hit_rate(prod, k), 1) for k in KS if k <= 30},
        "prod_mrr10": round(mrr(prod), 4),
        # Mediana de la búsqueda con reordenador, en milisegundos; solo si todas las filas la traen.
        "prod_ms_p50": round(statistics.median(r["ms"] for r in rows), 1)
        if rows and all("ms" in r for r in rows)
        else None,
        "rrf_mrr10": round(mrr(rrf), 4),
        # Lo que puede ganar solo el reordenador: está entre los 30 candidatos y no entre los 5.
        "reranker_ceiling": round(hit_rate(rrf, 30) - hit_rate(prod, 5), 1),
        # Lo que ninguna palanca de orden puede ganar: no llega a los 30 candidatos.
        "first_stage_gap": round(100 - hit_rate(rrf, 30), 1),
    }


def compare(
    base: Sequence[Mapping[str, Any]], other: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """Prueba pareada (McNemar exacto) del acierto en los 5 primeros tras reordenar."""

    def flags(rows: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
        return {
            r["id"]: {"kind": "q", "hit5": r["prod"] is not None and r["prod"] <= 5} for r in rows
        }

    a, b = flags(base), flags(other)
    ids = sorted(a.keys() & b.keys())
    return scoring.paired_flag(a, b, "hit5", ids)


def report(lang: str, which: str, tags: Sequence[str]) -> None:
    rows = {
        tag: final.read_jsonl(final.folder(lang) / f"ceiling.{which}.{tag}.jsonl") for tag in tags
    }
    out: dict[str, Any] = {
        "lang": lang,
        "set": which,
        "tags": {t: figures(r) for t, r in rows.items()},
    }
    for tag in tags[1:]:
        out.setdefault("vs_first", {})[tag] = compare(rows[tags[0]], rows[tag])
    text = json.dumps(out, indent=2) + "\n"
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"ceiling-{lang}-{which}.json").write_text(text, "utf-8")
    sys.stdout.write(text)


def misses(lang: str, which: str, tag: str, size: int = 40) -> None:
    """Texto de ``size`` fallos al azar, para leerlos a mano. No se versiona."""
    rows = final.read_jsonl(final.folder(lang) / f"ceiling.{which}.{tag}.jsonl")
    questions = {q["id"]: q for q in json.loads(questions_path(lang, which).read_text("utf-8"))}
    texts: dict[str, str] = {}
    with gzip.open(final.folder(lang) / "passages.jsonl.gz", "rt", encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            texts[row["docid"]] = row["text"]
    missed = [r for r in rows if r["prod"] is None or r["prod"] > 5]
    chosen = random.Random(SEED).sample(missed, min(size, len(missed)))
    lines = [f"# {lang} {which} {tag}: {len(missed)} fallos de {len(rows)}\n"]
    for r in chosen:
        q = questions[r["id"]]
        lines += [
            f"## {r['id']}  (posición RRF {r['rrf']}, tras reordenar {r['prod']})",
            f"Pregunta: {q['question']}",
            f"Respuesta humana: {q['golds']}",
            f"Párrafo bueno: {texts[r['gold']][:400]}",
            f"Primer resultado: {texts.get((r['top1'] or [''])[0], '')[:400]}",
            "",
        ]
    target = final.folder(lang) / f"misses.{which}.{tag}.md"
    target.write_text("\n".join(lines), "utf-8")
    sys.stdout.write(f"{target}\n")


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.ceiling")
    parser.add_argument("command", choices=["prepare", "retrieve", "report", "misses"])
    parser.add_argument("--lang", choices=final.LANGS, default="es")
    parser.add_argument("--set", choices=SETS, default="dev", dest="which")
    parser.add_argument("--tag", default="base")
    parser.add_argument(
        "--candidates", type=int, default=30, help="candidatos que ve el reordenador"
    )
    parser.add_argument("--tags", nargs="*", default=["base"])
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s")
    if args.command == "prepare":
        prepare(args.lang)
    elif args.command == "retrieve":
        retrieve(args.lang, args.which, args.tag, args.candidates)
    elif args.command == "report":
        report(args.lang, args.which, args.tags)
    else:
        misses(args.lang, args.which, args.tag)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
