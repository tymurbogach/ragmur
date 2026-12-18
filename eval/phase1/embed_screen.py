"""Ciclo P, P3: cribado de modelos de embedding, sin LLM y sin Qdrant.

Plan y puertas: ``eval/results/p-2026-12-18/plan.md``.

Cada modelo incrusta los mismos párrafos y las mismas preguntas de MLQA ``dev``, y se mide
cuántas veces el párrafo bueno queda entre los k primeros por similitud densa. Es una
medida relativa: lo que importa es la diferencia con ``bge-m3`` en las mismas condiciones.

    python -m eval.phase1.embed_screen push --lang es   # copia datos al contenedor desechable
    python -m eval.phase1.embed_screen compute --lang es --models bge-m3 harrier-0.6b  # dentro
    python -m eval.phase1.embed_screen pull --lang es
    python -m eval.phase1.embed_screen report --lang es
"""

from __future__ import annotations

import argparse
import gzip
import json
import logging
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final

logger = logging.getLogger(__name__)

# Cada modelo: id de Hugging Face, prompt de la consulta (nombre de ST o texto) y del documento.
MODELS: Final[Mapping[str, Mapping[str, Any]]] = {
    "bge-m3": {"id": "BAAI/bge-m3"},
    "harrier-0.6b": {"id": "microsoft/harrier-oss-v1-0.6b", "query_name": "web_search_query"},
    "harrier-270m": {"id": "microsoft/harrier-oss-v1-270m", "query_name": "web_search_query"},
    "qwen3-0.6b": {"id": "Qwen/Qwen3-Embedding-0.6B", "query_name": "query"},
    "qwen3-4b": {"id": "Qwen/Qwen3-Embedding-4B", "query_name": "query"},
    "e5-large-instruct": {
        "id": "intfloat/multilingual-e5-large-instruct",
        "query_prompt": "Instruct: Given a web search query, retrieve relevant passages that "
        "answer the query\nQuery: ",
    },
    "arctic-l-v2": {"id": "Snowflake/snowflake-arctic-embed-l-v2.0", "query_name": "query"},
}
MAX_LENGTH: Final = 512
REMOTE_DIR: Final = "/tmp/data"


def position(gold: str, docids: list[str]) -> int | None:
    """Posición (desde 1) del primer resultado igual a ``gold``. Igual que `ceiling.position`.

    Se repite aquí porque `ceiling` importa `final`, que necesita `pyarrow`, y el contenedor
    desechable no lo trae.
    """
    for number, docid in enumerate(docids, start=1):
        if docid == gold:
            return number
    return None


def passages(path: Path) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            title = str(row["title"]).strip()
            rows.append((row["docid"], f"{title}\n\n{row['text']}" if title else row["text"]))
    return rows


def compute(lang: str, names: list[str]) -> None:
    import torch
    from sentence_transformers import SentenceTransformer

    docs = passages(Path(REMOTE_DIR, "passages.jsonl.gz"))
    questions = json.loads(Path(REMOTE_DIR, "questions.dev.json").read_text("utf-8"))
    out_dir = Path(REMOTE_DIR, "screen")
    out_dir.mkdir(exist_ok=True)
    for name in names:
        spec = MODELS[name]
        target = out_dir / f"{lang}.{name}.json"
        if target.is_file():
            continue
        torch.cuda.reset_peak_memory_stats()
        started = time.perf_counter()
        model = SentenceTransformer(
            spec["id"], device="cuda", trust_remote_code=False, model_kwargs={"dtype": "float16"}
        )
        model.max_seq_length = MAX_LENGTH
        loaded = time.perf_counter()
        vectors = model.encode(
            [text for _, text in docs],
            batch_size=32,
            normalize_embeddings=True,
            convert_to_tensor=True,
            show_progress_bar=False,
        )
        kwargs: dict[str, Any] = {}
        if "query_name" in spec:
            kwargs["prompt_name"] = spec["query_name"]
        if "query_prompt" in spec:
            kwargs["prompt"] = spec["query_prompt"]
        queries = model.encode(
            [q["question"] for q in questions],
            batch_size=64,
            normalize_embeddings=True,
            convert_to_tensor=True,
            show_progress_bar=False,
            **kwargs,
        )
        top = torch.topk(queries @ vectors.T, k=100, dim=1).indices.cpu().tolist()
        ids = [docid for docid, _ in docs]
        ranks = {
            q["id"]: position(q["docid"], [ids[i] for i in row])
            for q, row in zip(questions, top, strict=True)
        }
        result = {
            "model": spec["id"],
            "dimensions": int(vectors.shape[1]),
            "seconds_load": round(loaded - started, 1),
            "seconds_total": round(time.perf_counter() - started, 1),
            "peak_vram_gb": round(torch.cuda.max_memory_allocated() / 1e9, 2),
            "ranks": ranks,
        }
        target.write_text(json.dumps(result), "utf-8")
        sys.stdout.write(f"{lang} {name}: listo en {result['seconds_total']} s\n")
        del model, vectors, queries
        torch.cuda.empty_cache()


def push(lang: str) -> None:
    from eval.phase1 import final
    from eval.phase1 import router_remote as remote

    for name in ("passages.jsonl.gz", "questions.dev.json"):
        remote.put(final.folder(lang) / name, f"{REMOTE_DIR}/{name}")


def pull(lang: str) -> None:
    from eval.phase1 import final
    from eval.phase1 import router_remote as remote

    local = final.DATA / "embed-screen"
    local.mkdir(parents=True, exist_ok=True)
    listing = remote.docker("exec", remote.API, "ls", f"{REMOTE_DIR}/screen").split()
    for name in listing:
        if name.startswith(f"{lang}."):
            text = remote.docker("exec", remote.API, "cat", f"{REMOTE_DIR}/screen/{name}")
            (local / name).write_text(text, "utf-8")


def report(lang: str) -> None:
    from eval.phase1 import ceiling, final
    from eval.phase1 import final_score as scoring

    local = final.DATA / "embed-screen"
    results = {
        p.name.split(".", 1)[1].removesuffix(".json"): json.loads(p.read_text("utf-8"))
        for p in sorted(local.glob(f"{lang}.*.json"))
    }
    base = results["bge-m3"]["ranks"]
    out: dict[str, Any] = {"lang": lang, "set": "dev", "models": {}}
    for name, found in results.items():
        positions = [found["ranks"][i] for i in base]
        row: dict[str, Any] = {
            "model": found["model"],
            "dimensions": found["dimensions"],
            "peak_vram_gb": found["peak_vram_gb"],
            "seconds_total": found["seconds_total"],
            "n": len(positions),
            "dense_hit": {f"@{k}": round(ceiling.hit_rate(positions, k), 1) for k in ceiling.KS},
            "dense_mrr10": round(ceiling.mrr(positions), 4),
        }
        if name != "bge-m3":
            flags = {
                tag: {i: {"kind": "q", "hit30": r[i] is not None and r[i] <= 30} for i in base}
                for tag, r in (("a", base), ("b", found["ranks"]))
            }
            row["vs_bge_m3_hit30"] = scoring.paired_flag(
                flags["a"], flags["b"], "hit30", sorted(base)
            )
        out["models"][name] = row
    text = json.dumps(out, indent=2) + "\n"
    ceiling.RESULTS.mkdir(parents=True, exist_ok=True)
    (ceiling.RESULTS / f"embed-screen-{lang}.json").write_text(text, "utf-8")
    sys.stdout.write(text)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.embed_screen")
    parser.add_argument("command", choices=["push", "compute", "pull", "report"])
    parser.add_argument("--lang", choices=("es", "en"), default="es")
    parser.add_argument("--models", nargs="*", default=["bge-m3"], choices=sorted(MODELS))
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s")
    if args.command == "push":
        push(args.lang)
    elif args.command == "compute":
        compute(args.lang, args.models)
    elif args.command == "pull":
        pull(args.lang)
    else:
        report(args.lang)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
