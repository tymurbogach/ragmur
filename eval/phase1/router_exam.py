"""Mediciones del ciclo J (router de recuperación), lanzadas desde el portátil.

Habla por túnel SSH con el buscador desechable y con un Ollama desechable en
Skynet. Importa la reescritura, el disparo y la fusión de `ragmur_answer`, así que
mide el código que se desplegaría. Cada consulta se cachea fuera de Git y una
ejecución cortada se reanuda.

Órdenes:
  probe                     aislamiento contra los señuelos
  base p1|p2 [--c100]       sistema actual (A) y, si se pide, el control C100
  rewrite p1|p2 --model M   reformulaciones y sus búsquedas
  score p1                  2 modelos x 3 variantes, reescribiendo siempre
  sweep p1                  elige modelo, variante y umbral
  confirm p2                sistema congelado sobre P2
  exam --allow-exam         examen, una lectura
"""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Sequence
from itertools import pairwise
from pathlib import Path
from typing import Any, Final, cast

import httpx

from eval.external.messirve import OUT_DIR, REPO_ROOT, Query, load_split
from eval.phase1 import router_metrics as metrics
from eval.phase1.router_remote import OLLAMA_PORT, SEARCH_PORT
from ragmur_answer.core.config import LLMSettings
from ragmur_answer.generation.fusion import DEPTH, Variant, fuse, should_trigger
from ragmur_answer.generation.rewrite import PROMPT_SHA256, rewrite_query
from ragmur_answer.llm.provider import LLMError

CACHE: Final = OUT_DIR / "cache"
RESULTS: Final = REPO_ROOT / "eval" / "results" / "j-2026-12-16"
FROZEN: Final = RESULTS / "frozen.json"
MODELS: Final = ("qwen3.5:4b", "qwen3.5:9b")
VARIANTS: Final[tuple[Variant, ...]] = ("v1", "v2", "v3")
SEARCH_URL: Final = f"http://127.0.0.1:{SEARCH_PORT}"

Hits = list[dict[str, Any]]

# Un solo bucle de eventos para toda la ejecución: LiteLLM guarda estado por bucle.
_RUNNER: Final = asyncio.Runner()


def search(
    http: httpx.Client, query: str, *, candidates: int = 30, space: str = "main"
) -> dict[str, Any]:
    started = time.perf_counter()
    response = http.post(
        f"{SEARCH_URL}/search",
        json={"query": query, "top_k": DEPTH, "candidates": candidates, "space": space},
    )
    response.raise_for_status()
    data: dict[str, Any] = response.json()
    data["wall_ms"] = (time.perf_counter() - started) * 1000
    return data


def llm_settings(model: str) -> LLMSettings:
    return LLMSettings(
        _env_file=None,
        llm_model=f"ollama_chat/{model}",
        llm_api_base=f"http://127.0.0.1:{OLLAMA_PORT}",
        llm_think=False,
        llm_timeout_seconds=30,
        llm_max_retries=0,
    )


def read_cache(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        return {}
    rows: dict[str, dict[str, Any]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        rows[row["id"]] = row
    return rows


def fill_cache(
    path: Path, queries: Sequence[Query], compute: Callable[[Query], dict[str, Any]], label: str
) -> dict[str, dict[str, Any]]:
    """Calcula las filas que faltan y las añade al fichero una a una."""
    rows = read_cache(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    with path.open("a", encoding="utf-8") as stream:
        for number, query in enumerate(queries, start=1):
            if query.id in rows:
                continue
            row = {"id": query.id, **compute(query)}
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
            stream.flush()
            rows[query.id] = row
            if number % 100 == 0:
                sys.stdout.write(
                    f"{label}: {number}/{len(queries)} ({time.time() - started:.0f} s)\n"
                )
                sys.stdout.flush()
    missing = [query.id for query in queries if query.id not in rows]
    if missing:
        raise RuntimeError(f"{label}: faltan {len(missing)} consultas")
    return rows


def docids(hits: Hits) -> list[str]:
    return [str(hit["docid"]) for hit in hits]


def fused(a: Hits, lists: Sequence[Hits], variant: Variant) -> list[str]:
    result = fuse(a, lists, variant, key=lambda hit: str(hit["chunk_id"]))
    return docids(result)


def triggers(a: Hits, threshold: float) -> bool:
    if not a:
        return should_trigger(None, None, threshold)
    return should_trigger(float(a[0]["score"]), str(a[0]["score_type"]), threshold)


def publish(name: str, payload: dict[str, Any]) -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    (RESULTS / f"{name}.json").write_text(text + "\n", encoding="utf-8")
    sys.stdout.write(text + "\n")


def run_base(split: str, c100: bool) -> None:
    queries = load_split(split)
    with httpx.Client(timeout=120) as http:

        def compute(query: Query) -> dict[str, Any]:
            row = {"a": search(http, query.query)}
            if c100:
                row["c100"] = search(http, query.query, candidates=100)
            return row

        rows = fill_cache(CACHE / split / "base.jsonl", queries, compute, f"base {split}")
    ordered = [(query, rows[query.id]) for query in queries]
    a = [(query.docid, docids(row["a"]["results"]), row["a"]) for query, row in ordered]
    misses = [(gold, full) for gold, hits, full in a if not metrics.article_hit(hits, gold)]
    in_candidates = sum(
        metrics.article_hit(full["candidates"], gold, k=999) for gold, full in misses
    )
    payload: dict[str, Any] = {
        "split": split,
        "n": len(queries),
        "article_hit5": metrics.rate([metrics.article_hit(h, g) for g, h, _ in a]),
        "paragraph_hit5": metrics.rate([metrics.paragraph_hit(h, g) for g, h, _ in a]),
        "paragraph_recall10": metrics.rate([metrics.paragraph_hit(h, g, k=10) for g, h, _ in a]),
        "article_hit10_C10": metrics.rate([metrics.article_hit(h, g, k=10) for g, h, _ in a]),
        "paragraph_recall30_candidates": metrics.rate(
            [g in full["candidates"] for g, _, full in a]
        ),
        "article_misses": {
            "total": len(misses),
            "article_in_30_candidates": in_candidates,
            "article_not_in_candidates": len(misses) - in_candidates,
        },
        "latency_ms_wall": metrics.percentiles([full["wall_ms"] for _, _, full in a]),
        "foreign_points": sum(
            row["a"]["foreign"] + (row["c100"]["foreign"] if c100 else 0) for _, row in ordered
        ),
    }
    if c100:
        outcomes = [
            metrics.outcome(
                docids(row["a"]["results"]), docids(row["c100"]["results"]), query.docid
            )
            for query, row in ordered
        ]
        payload["C100_vs_A"] = metrics.compare(outcomes)
    publish(f"base-{split}", payload)


def run_probe() -> None:
    queries = load_split("p1")[:100]
    counts = {
        space: {"queries": 0, "results": 0, "foreign": 0}
        for space in ("main", "tenant_b", "owner_o2")
    }
    with httpx.Client(timeout=120) as http:
        for query in queries:
            for space, entry in counts.items():
                data = search(http, query.query, space=space)
                entry["queries"] += 1
                entry["results"] += len(data["candidates"])
                entry["foreign"] += int(data["foreign"])
    publish("isolation", counts)
    if any(entry["foreign"] or not entry["results"] for entry in counts.values()):
        raise SystemExit("aislamiento: hay puntos ajenos o un espacio de control vacío")


def rewrite_row(http: httpx.Client, settings: LLMSettings, query: Query) -> dict[str, Any]:
    started = time.perf_counter()
    error: str | None = None
    rewrites: list[str] = []
    try:
        rewrites = _RUNNER.run(rewrite_query(query.query, settings=settings))
    except LLMError as exc:
        error = type(exc).__name__
    llm_ms = (time.perf_counter() - started) * 1000
    searches = [search(http, text) for text in rewrites]
    return {
        "rewrites": rewrites,
        "error": error,
        "llm_ms": llm_ms,
        "search_ms": sum(item["wall_ms"] for item in searches),
        "lists": [item["results"] for item in searches],
        "foreign": sum(int(item["foreign"]) for item in searches),
    }


def load_model(settings: LLMSettings) -> None:
    """Carga el modelo en la GPU antes de medir: la primera llamada tarda decenas de segundos."""
    patient = settings.model_copy(update={"llm_timeout_seconds": 240})
    _RUNNER.run(rewrite_query("hola", settings=patient))


def cache_name(model: str) -> str:
    return f"rewrite-{model.replace(':', '-')}-{PROMPT_SHA256[:12]}.jsonl"


def run_rewrite(split: str, model: str) -> None:
    queries = load_split(split)
    settings = llm_settings(model)
    load_model(settings)
    with httpx.Client(timeout=120) as http:
        rows = fill_cache(
            CACHE / split / cache_name(model),
            queries,
            lambda query: rewrite_row(http, settings, query),
            f"rewrite {split} {model}",
        )
    used = [rows[query.id] for query in queries]
    publish(
        f"rewrite-{split}-{model.replace(':', '-')}",
        {
            "split": split,
            "model": model,
            "prompt_sha256": PROMPT_SHA256,
            "n": len(used),
            "with_rewrites": sum(1 for row in used if row["rewrites"]),
            "errors": sum(1 for row in used if row["error"]),
            "llm_ms": metrics.percentiles([row["llm_ms"] for row in used]),
            "search_ms": metrics.percentiles([row["search_ms"] for row in used]),
            "foreign_points": sum(row["foreign"] for row in used),
        },
    )


def outcomes_for(
    queries: Sequence[Query],
    base: dict[str, dict[str, Any]],
    rewrites: dict[str, dict[str, Any]],
    variant: Variant,
    fire: Callable[[Query], bool],
) -> list[metrics.Outcome]:
    result = []
    for query in queries:
        a = base[query.id]["a"]["results"]
        r = fused(a, rewrites[query.id]["lists"], variant) if fire(query) else docids(a)
        result.append(metrics.outcome(docids(a), r, query.docid))
    return result


def run_score(split: str) -> None:
    queries = load_split(split)
    base = read_cache(CACHE / split / "base.jsonl")
    payload: dict[str, Any] = {"split": split, "combinations": {}}
    for model in MODELS:
        rewrites = read_cache(CACHE / split / cache_name(model))
        for variant in VARIANTS:
            always = outcomes_for(queries, base, rewrites, variant, lambda _query: True)

            def missed(query: Query) -> bool:
                return not metrics.article_hit(docids(base[query.id]["a"]["results"]), query.docid)

            perfect = outcomes_for(queries, base, rewrites, variant, missed)
            payload["combinations"][f"{model} {variant}"] = {
                "always": metrics.compare(always),
                "perfect_trigger_gain": metrics.compare(perfect)["gain"],
            }
    publish(f"score-{split}", payload)


def thresholds(scores: Iterable[float]) -> list[float]:
    """Umbrales a probar: uno justo por encima de cada puntuación observada."""
    ordered = sorted(set(scores))
    return [(low + high) / 2 for low, high in pairwise(ordered)]


def choose(
    queries: Sequence[Query],
    base: dict[str, dict[str, Any]],
    caches: dict[str, dict[str, dict[str, Any]]],
) -> dict[str, Any]:
    """Modelo, variante y umbral con más ganancia neta sin pasar del tope de disparos."""
    tops = {
        query.id: float(hits[0]["score"])
        for query in queries
        if (hits := base[query.id]["a"]["results"])
    }
    best: tuple[tuple[float, float, int], dict[str, Any]] | None = None
    for model_rank, model in enumerate(MODELS):
        for variant in VARIANTS:
            always = outcomes_for(queries, base, caches[model], variant, lambda _query: True)
            for threshold in thresholds(tops.values()):
                fired = [query.id not in tops or tops[query.id] < threshold for query in queries]
                share = sum(fired) / len(queries)
                if share > metrics.MAX_TRIGGER_RATE:
                    break
                net = sum(
                    int(o.article_r) - int(o.article_a)
                    for o, hit in zip(always, fired, strict=True)
                    if hit
                )
                key = (net / len(queries), -share, -model_rank)
                if best is None or key > best[0]:
                    best = (
                        key,
                        {
                            "model": model,
                            "variant": variant,
                            "threshold": threshold,
                            "trigger_rate": share,
                            "gain": net / len(queries),
                        },
                    )
    if best is None:
        raise SystemExit("ningún umbral respeta el tope de disparos")
    return best[1]


def run_sweep(split: str) -> None:
    queries = load_split(split)
    base = read_cache(CACHE / split / "base.jsonl")
    caches = {model: read_cache(CACHE / split / cache_name(model)) for model in MODELS}
    chosen = choose(queries, base, caches)
    publish(f"sweep-{split}", {"split": split, "prompt_sha256": PROMPT_SHA256, **chosen})


def read_frozen() -> dict[str, Any]:
    frozen = cast(dict[str, Any], json.loads(FROZEN.read_text(encoding="utf-8")))
    if frozen["prompt_sha256"] != PROMPT_SHA256:
        raise SystemExit("el prompt no es el congelado")
    return frozen


def run_confirm(split: str) -> None:
    frozen = read_frozen()
    queries = load_split(split)
    base = read_cache(CACHE / split / "base.jsonl")
    rewrites = read_cache(CACHE / split / cache_name(frozen["model"]))
    outcomes = outcomes_for(
        queries,
        base,
        rewrites,
        frozen["variant"],
        lambda query: triggers(base[query.id]["a"]["results"], frozen["threshold"]),
    )
    fired = [triggers(base[q.id]["a"]["results"], frozen["threshold"]) for q in queries]
    publish(
        f"confirm-{split}",
        {
            "split": split,
            "frozen": frozen,
            "trigger_rate": sum(fired) / len(fired),
            **metrics.compare(outcomes),
            "pass_probability": metrics.pass_probability(outcomes),
        },
    )


def assert_clean_tree() -> str:
    def git(*args: str) -> str:
        done = subprocess.run(
            ["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=True
        )
        return done.stdout.strip()

    if git("status", "--porcelain"):
        raise SystemExit("hay cambios sin commitear: el examen se corre sobre un commit")
    return git("rev-parse", "HEAD")


def run_exam(allow_exam: bool) -> None:
    frozen = read_frozen()
    path = CACHE / "exam" / "exam.jsonl"
    commit = assert_clean_tree() if not path.exists() else "reanudación"
    queries = load_split("exam", allow_exam=allow_exam)
    settings = llm_settings(frozen["model"])
    warmup = load_split("p1")[:10]
    load_model(settings)
    with httpx.Client(timeout=120) as http:
        for query in warmup:
            search(http, query.query)
            rewrite_row(http, settings, query)

        def compute(query: Query) -> dict[str, Any]:
            a = search(http, query.query)
            row: dict[str, Any] = {"a": a, "fired": triggers(a["results"], frozen["threshold"])}
            if row["fired"]:
                row["router"] = rewrite_row(http, settings, query)
            row["c100"] = search(http, query.query, candidates=100)
            return row

        rows = fill_cache(path, queries, compute, "examen")
    outcomes, c100, added = [], [], []
    missed_total = missed_rescued = errors = foreign = 0
    for query in queries:
        row = rows[query.id]
        a = row["a"]["results"]
        r = docids(a)
        foreign += int(row["a"]["foreign"]) + int(row["c100"]["foreign"])
        if row["fired"]:
            router = row["router"]
            started = time.perf_counter()
            r = fused(a, router["lists"], frozen["variant"])
            fusion_ms = (time.perf_counter() - started) * 1000
            added.append(router["llm_ms"] + router["search_ms"] + fusion_ms)
            errors += int(router["error"] is not None)
            foreign += int(router["foreign"])
        outcome = metrics.outcome(docids(a), r, query.docid)
        outcomes.append(outcome)
        c100.append(metrics.outcome(docids(a), docids(row["c100"]["results"]), query.docid))
        if not outcome.article_a:
            missed_total += 1
            missed_rescued += int(outcome.article_r)
    latency = metrics.percentiles(added)
    summary = metrics.compare(outcomes)
    passes = {
        **summary["passes"],
        "latency": len(added) >= 50 and latency["p95"] <= 6000,
        "isolation": foreign == 0,
    }
    publish(
        "exam",
        {
            "commit": commit,
            "frozen": frozen,
            "trigger_rate": len(added) / len(queries),
            **summary,
            "added_latency_ms": latency,
            "llm_errors": errors,
            "foreign_points": foreign,
            "misses_of_A": {"total": missed_total, "rescued": missed_rescued},
            "latency_ms_A": metrics.percentiles([rows[q.id]["a"]["wall_ms"] for q in queries]),
            "C100_vs_A": metrics.compare(c100),
            "passes": passes,
            "adopt": all(passes.values()),
        },
    )


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.router_exam")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("probe")
    base = commands.add_parser("base")
    base.add_argument("split", choices=["p1", "p2"])
    base.add_argument("--c100", action="store_true")
    rewrite = commands.add_parser("rewrite")
    rewrite.add_argument("split", choices=["p1", "p2"])
    rewrite.add_argument("--model", choices=MODELS, required=True)
    for name, split in (("score", "p1"), ("sweep", "p1"), ("confirm", "p2")):
        commands.add_parser(name).add_argument("split", choices=[split])
    exam = commands.add_parser("exam")
    exam.add_argument("--allow-exam", action="store_true")
    args = parser.parse_args()
    if args.command == "probe":
        run_probe()
    elif args.command == "base":
        run_base(args.split, args.c100)
    elif args.command == "rewrite":
        run_rewrite(args.split, args.model)
    elif args.command == "score":
        run_score(args.split)
    elif args.command == "sweep":
        run_sweep(args.split)
    elif args.command == "confirm":
        run_confirm(args.split)
    else:
        run_exam(args.allow_exam)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
