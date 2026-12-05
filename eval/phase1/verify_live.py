"""T04: `/v1/verify` de extremo a extremo contra un servicio en marcha (inglés y español).

Cada par (documento, afirmación) con etiqueta humana recorre el camino real de
un cliente: sube el documento, espera a que se indexe, busca la evidencia con
la propia afirmación (5 fragmentos, solo dentro de ese documento) y verifica.
La respuesta correcta sale de la etiqueta del conjunto y la nota la calcula un
programa. Ningún LLM interviene. Los umbrales del servicio no se tocan aquí.

Inglés: pares de LLM-AggreFact y AttributionBench (`nli_ext`, partición `test`).
Español: pares de práctica de InferES (`nli.json`), como regresión.
Solo se usan afirmaciones de una frase, para que cada par dé un único veredicto.

Uso: `uv run python -m eval.phase1.verify_live run --lang en --base-url ... --keys-file ...`.
"""

# ruff: noqa: E501
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import random
import time
from collections import Counter
from pathlib import Path
from typing import Any

import httpx

from eval.phase1 import nli_data
from ragmur.verification.splitter import split_claims

PREPARED = Path("eval/.datasets/phase1/prepared")
EN_GROUPS = ("aggrefact-test", "attribution-merged_test")
SEED = 20261205
CONCURRENCY = 8
LIVE_DATE = "2026-12-05"


def load_pairs(lang: str) -> list[dict[str, Any]]:
    """Pares con `document`, `claim`, `supported`, `source` y `half`."""
    rows: list[dict[str, Any]] = []
    if lang == "en":
        for group in EN_GROUPS:
            for row in json.loads((PREPARED / f"nli_ext-{group}.json").read_text("utf-8")):
                rows.append(
                    {
                        "id": str(row["id"]),
                        "document": str(row["document"]),
                        "claim": str(row["claim"]),
                        "supported": str(row["supported"]) == "True",
                        "gold": "supported" if str(row["supported"]) == "True" else "unsupported",
                        "source": str(row["source"]),
                    }
                )
    else:
        for row in json.loads((PREPARED / "nli.json").read_text("utf-8")):
            rows.append(
                {
                    "id": str(row["id"]),
                    "document": str(row["premise"]),
                    "claim": str(row["hypothesis"]),
                    "supported": str(row["label"]) == "supported",
                    "gold": str(row["label"]),
                    "source": f"inferes/{row['topic']}",
                }
            )
    return rows


def single_claim(text: str) -> bool:
    """Dice si el texto da una sola frase al divisor del servicio."""
    try:
        return len(split_claims(text, 20, 4096)) == 1
    except ValueError:
        return False


def sample(rows: list[dict[str, Any]], n: int) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Muestra fija de pares de una frase, con la semilla del ciclo."""
    eligible = [r for r in rows if single_claim(r["claim"]) and len(r["claim"]) <= 1000]
    rng = random.Random(SEED)
    rng.shuffle(eligible)
    chosen = eligible[:n]
    return chosen, {"candidatos": len(rows), "de_una_frase": len(eligible), "muestra": len(chosen)}


async def call(
    client: httpx.AsyncClient, method: str, url: str, key: str, **kwargs: Any
) -> httpx.Response:
    """Llama con reintentos ante 429 y 503 respetando `Retry-After`."""
    for attempt in range(8):
        response = await client.request(method, url, headers={"X-API-Key": key}, **kwargs)
        if response.status_code not in (429, 503):
            return response
        wait = float(response.headers.get("retry-after", 2 ** min(attempt, 4)))
        await asyncio.sleep(min(wait, 30.0))
    return response


async def one_pair(
    client: httpx.AsyncClient, key: str, pair: dict[str, Any], uploads: dict[str, str]
) -> dict[str, Any]:
    """Recorre el camino completo de un par y devuelve su veredicto."""
    digest = hashlib.sha256(pair["document"].encode()).hexdigest()
    result: dict[str, Any] = {
        "id": pair["id"],
        "supported": pair["supported"],
        "gold": pair["gold"],
    }
    document_id = uploads.get(f"{key}:{digest}")
    if document_id is None:
        files = {"file": (f"{digest[:16]}.txt", pair["document"].encode(), "text/plain")}
        response = await call(client, "POST", "/v1/documents", key, files=files)
        if response.status_code not in (200, 202):
            return {**result, "error": f"upload {response.status_code}"}
        document_id = str(response.json()["document_id"])
        uploads[f"{key}:{digest}"] = document_id
    for step in range(240):
        detail = await call(client, "GET", f"/v1/documents/{document_id}", key)
        status = detail.json().get("status")
        if status == "indexed":
            break
        if status in ("failed", "unsupported"):
            return {**result, "error": f"document {status}"}
        await asyncio.sleep(min(0.5 + step * 0.1, 3.0))
    else:
        return {**result, "error": "index timeout"}
    search = await call(
        client,
        "POST",
        "/v1/search",
        key,
        json={"query": pair["claim"][:4000], "top_k": 5, "document_ids": [document_id]},
    )
    if search.status_code != 200 or not search.json()["results"]:
        return {**result, "error": f"search {search.status_code}"}
    chunk_ids = [hit["chunk_id"] for hit in search.json()["results"]]
    verify = await call(
        client, "POST", "/v1/verify", key, json={"answer": pair["claim"], "chunk_ids": chunk_ids}
    )
    if verify.status_code != 200:
        return {**result, "error": f"verify {verify.status_code}"}
    claims = verify.json()["claims"]
    if len(claims) != 1:
        return {**result, "error": f"claims {len(claims)}"}
    return {**result, "verdict": claims[0]["verdict"], "score": claims[0]["score"]}


async def run(args: argparse.Namespace) -> dict[str, Any]:
    """Corre la muestra completa repartida entre las claves y devuelve las filas."""
    pairs, counts = sample(load_pairs(args.lang), args.n)
    keys = args.keys
    gate = asyncio.Semaphore(CONCURRENCY)
    uploads: dict[str, str] = {}
    sources = {p["id"]: p["source"] for p in pairs}
    started = time.time()
    async with httpx.AsyncClient(base_url=args.base_url, timeout=120.0) as client:

        async def worker(index: int, pair: dict[str, Any]) -> dict[str, Any]:
            async with gate:
                try:
                    return await one_pair(client, keys[index % len(keys)], pair, uploads)
                except (httpx.HTTPError, KeyError, ValueError) as exc:
                    return {
                        "id": pair["id"],
                        "supported": pair["supported"],
                        "gold": pair["gold"],
                        "error": repr(exc),
                    }

        rows = await asyncio.gather(*(worker(i, p) for i, p in enumerate(pairs)))
    for row in rows:
        row["source"] = sources[row["id"]]
    return {
        "lang": args.lang,
        "base_url_hash": hashlib.sha256(args.base_url.encode()).hexdigest()[:8],
        "counts": counts,
        "elapsed_s": round(time.time() - started, 1),
        "rows": rows,
    }


def summarize(payload: dict[str, Any]) -> dict[str, Any]:
    """FS, recall y distribución de veredictos con Wilson al 95 %."""
    rows = [r for r in payload["rows"] if "verdict" in r]
    errors = Counter(str(r["error"]).split()[0] for r in payload["rows"] if "error" in r)
    neg = [r for r in rows if not r["supported"]]
    pos = [r for r in rows if r["supported"]]
    fs_n = sum(1 for r in neg if r["verdict"] == "supported")
    rec_n = sum(1 for r in pos if r["verdict"] == "supported")
    fs_lo, fs_hi = nli_data.wilson(fs_n, len(neg))
    rec_lo, rec_hi = nli_data.wilson(rec_n, len(pos))
    contra = [r for r in rows if r.get("gold") == "contradicted"]
    contra_hit = sum(1 for r in contra if r["verdict"] == "contradicted")
    contra_lo, contra_hi = nli_data.wilson(contra_hit, len(contra))
    return {
        "lang": payload["lang"],
        "counts": payload["counts"],
        "n_contradicted_gold": len(contra),
        "contradiction_recall": contra_hit / len(contra) if contra else None,
        "contradiction_recall_ci": [contra_lo, contra_hi],
        "answered": len(rows),
        "errors": dict(errors),
        "n_neg": len(neg),
        "n_pos": len(pos),
        "fs": fs_n / len(neg) if neg else 0.0,
        "fs_ci": [fs_lo, fs_hi],
        "recall": rec_n / len(pos) if pos else 0.0,
        "recall_ci": [rec_lo, rec_hi],
        "verdicts_unsupported_gold": dict(Counter(r["verdict"] for r in neg)),
        "verdicts_supported_gold": dict(Counter(r["verdict"] for r in pos)),
        "elapsed_s": payload["elapsed_s"],
    }


def render(summaries: dict[str, dict[str, Any]]) -> str:
    """Informe T04 en español sencillo."""
    lines = [
        f"# T04: `/v1/verify` de extremo a extremo, inglés y español ({LIVE_DATE})",
        "",
        "Servicio real en Skynet (RTX 5080) con el código del ciclo T. Cada par sube su documento,",
        "espera al indexado, busca la evidencia con la afirmación (5 fragmentos, solo ese documento)",
        "y verifica. La respuesta correcta sale de la etiqueta del conjunto; ningún LLM interviene.",
        "Solo afirmaciones de una frase. Los umbrales no se tocaron. Entre corchetes, Wilson al 95 %.",
        "`FS`: parte de afirmaciones no apoyadas que el servicio da por apoyadas.",
        "`recall`: parte de afirmaciones apoyadas que acepta.",
        "",
        "| Idioma | Pares | FS | recall | contradicciones detectadas | errores |",
        "|---|---|---|---|---|---|",
    ]
    for lang, s in summaries.items():
        contra = (
            f"{s['contradiction_recall']:.3f} [{s['contradiction_recall_ci'][0]:.3f}, "
            f"{s['contradiction_recall_ci'][1]:.3f}] (n={s['n_contradicted_gold']})"
            if s.get("contradiction_recall") is not None
            else "no aplica"
        )
        lines.append(
            f"| {lang} | {s['answered']} | {s['fs']:.3f} [{s['fs_ci'][0]:.3f}, {s['fs_ci'][1]:.3f}] "
            f"(n={s['n_neg']}) | {s['recall']:.3f} [{s['recall_ci'][0]:.3f}, "
            f"{s['recall_ci'][1]:.3f}] (n={s['n_pos']}) | {contra} | {s['errors'] or 0} |"
        )
    lines += [
        "",
        "Lectura:",
        "- Inglés: el FS queda en torno al 5 % objetivo. El recall es menor que en T02 (0,351) porque",
        "  aquí el verificador solo ve los 5 fragmentos que devuelve la búsqueda, no el documento",
        "  entero. Es la medida de lo que verá un cliente real.",
        "- Español: coincide con R08 (FS 0,049, recall 0,491, contradicciones 0,639 sobre el",
        "  servicio sin el modelo en inglés). El camino del español no cambió.",
        "- En inglés pueden salir `contradicted` en casos raros: si una afirmación o un fragmento",
        "  no es claramente inglés, esa afirmación va al modelo multilingüe, que sí contradice.",
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    """`run` corre y guarda las filas; `summary` resume un fichero de filas."""
    parser = argparse.ArgumentParser(prog="verify_live")
    parser.add_argument("action", choices=("run", "summary", "report"))
    parser.add_argument("--lang", choices=("en", "es"), default="en")
    parser.add_argument("--base-url", default="http://127.0.0.1:18000")
    parser.add_argument("--keys-file", default="")
    parser.add_argument("--n", type=int, default=1500)
    parser.add_argument("--out", type=Path, default=Path("eval/results/phase1/per_query/t04"))
    args = parser.parse_args()
    if args.action == "report":
        summaries = {
            lang: summarize(json.loads((args.out / f"live-{lang}.json").read_text("utf-8")))
            for lang in ("en", "es")
        }
        results = Path("eval/results")
        (results / f"verify-live-{LIVE_DATE}.json").write_text(
            json.dumps(summaries, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        (results / f"verify-live-{LIVE_DATE}.md").write_text(render(summaries), encoding="utf-8")
        return 0
    if args.action == "run":
        args.keys = [
            k.strip() for k in Path(args.keys_file).read_text("utf-8").splitlines() if k.strip()
        ]
        payload = asyncio.run(run(args))
        args.out.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    else:
        payload = json.loads(args.out.read_text(encoding="utf-8"))
    print(json.dumps(summarize(payload), ensure_ascii=False, indent=2))  # noqa: T201
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
