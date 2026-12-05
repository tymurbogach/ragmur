"""T02: mide el verificador en inglés del servicio y fija sus umbrales.

`score` corre dentro de un contenedor de Skynet con la GPU y usa la clase
`MiniCheckVerifier` del servicio (el mismo código que atiende `/v1/verify`),
sobre los pares preparados de `nli_ext`. `report` es análisis en CPU: elige los
umbrales en la mitad de selección de `dev`, los confirma en la de confirmación
y solo después mide `test`. Ningún LLM crea etiquetas.

Uso en el contenedor: `python eval/phase1/nli_en_service.py score --groups ...`.
Uso local: `uv run python -m eval.phase1.nli_en_service report`.
"""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

E02_DATE = "2026-12-05"
DEV_GROUPS = ("aggrefact-dev", "attribution-merged_dev")
TEST_GROUPS = ("aggrefact-test", "attribution-merged_test", "attribution-test_ood")
SUPPORT_FS = 0.05  # falso apoyo objetivo del umbral `supported` (igual que el español)
WEAK_FS = 0.25  # falso apoyo objetivo del umbral `weak`
ROWS_DIR = Path("eval/results/phase1/per_query/t02")


def score(args: argparse.Namespace) -> int:
    """Puntúa los grupos con el verificador del servicio (se ejecuta en el contenedor)."""
    import torch

    from ragmur.verification.minicheck import MiniCheckVerifier

    device = "cuda" if torch.cuda.is_available() else "cpu"
    verifier = MiniCheckVerifier(
        args.model,
        args.revision,
        device,
        Path(args.cache),
        max_windows=10_000_000,
        chunk_tokens=args.chunk_tokens,
    )
    args.out_dir.mkdir(parents=True, exist_ok=True)
    for group in args.groups:
        pairs = json.loads(
            (args.prepared_dir / f"nli_ext-{group}.json").read_text(encoding="utf-8")
        )
        if args.limit:
            pairs = pairs[: args.limit]
        started = time.time()
        rows: list[dict[str, Any]] = []
        for start in range(0, len(pairs), 8):
            batch = pairs[start : start + 8]
            try:
                values = verifier.score_pairs(
                    [str(p["document"]) for p in batch],
                    [str(p["claim"]) for p in batch],
                    args.batch_size,
                )
                rows.extend(
                    {"id": str(p["id"]), "p": round(v[0], 5)}
                    for p, v in zip(batch, values, strict=True)
                )
            except ValueError:
                for pair in batch:  # un par inválido no debe esconder el resto del lote
                    try:
                        value = verifier.score_pairs(
                            [str(pair["document"])], [str(pair["claim"])], args.batch_size
                        )[0][0]
                        rows.append({"id": str(pair["id"]), "p": round(value, 5)})
                    except ValueError:
                        rows.append({"id": str(pair["id"]), "p": None})
        payload = {
            "group": group,
            "model": args.model,
            "revision": args.revision,
            "device": device,
            "n_pairs": len(pairs),
            "n_rejected": sum(1 for r in rows if r["p"] is None),
            "elapsed_s": round(time.time() - started, 1),
            "rows": rows,
        }
        target = args.out_dir / f"service-{group}.json"
        target.with_suffix(".tmp").write_text(json.dumps(payload), encoding="utf-8")
        target.with_suffix(".tmp").replace(target)
        print(f"{group}: {len(pairs)} pares, {payload['elapsed_s']} s", flush=True)  # noqa: T201
    return 0


def load_scores(directory: Path, groups: tuple[str, ...]) -> tuple[dict[str, float], int]:
    """Lee las puntuaciones guardadas y cuenta los pares rechazados."""
    scores: dict[str, float] = {}
    rejected = 0
    for group in groups:
        path = directory / f"service-{group}.json"
        if not path.is_file():
            continue
        for row in json.loads(path.read_text(encoding="utf-8"))["rows"]:
            if row["p"] is None:
                rejected += 1
            else:
                scores[str(row["id"])] = float(row["p"])
    return scores, rejected


def analyse(directory: Path, prepared: Path) -> dict[str, Any]:
    """Elige umbrales en selección, confirma y mide `test`."""
    from eval.phase1 import nli_en_select as sel

    items = sel.load_items(prepared, (*DEV_GROUPS, *TEST_GROUPS))
    dev, rej_dev = load_scores(directory, DEV_GROUPS)
    test, rej_test = load_scores(directory, TEST_GROUPS)
    scores = {**dev, **test}
    selection = sel.subset(items, scores, test=False, half="selection")
    confirmation = sel.subset(items, scores, test=False, half="confirmation")
    official = sel.subset(items, scores, test=True)
    t_supported = sel.threshold_for_fs(selection, SUPPORT_FS)
    t_weak = sel.threshold_for_fs(selection, WEAK_FS)
    out: dict[str, Any] = {
        "date": E02_DATE,
        "auc": {
            "selection": sel.auc(selection),
            "confirmation": sel.auc(confirmation),
            "test": sel.auc(official),
        },
        "rejected": {"dev": rej_dev, "test": rej_test},
        "thresholds": {"supported": t_supported, "weak": t_weak},
        "bands": {},
    }
    for name, threshold in (("supported", t_supported), ("weak", t_weak)):
        out["bands"][name] = {
            "threshold": threshold,
            "selection": sel.rates(selection, threshold),
            "confirmation": sel.rates(confirmation, threshold),
            "test": sel.rates(official, threshold),
        }
    chosen = {k: v for k, v in scores.items() if k in items and items[k].half == "confirmation"}
    out["by_source_test"] = sel.by_source(items, test, t_supported, test=True)
    out["by_source_confirmation"] = sel.by_source(items, chosen, t_supported, test=False)
    return out


def render(result: Mapping[str, Any]) -> str:
    """Informe T02 en español sencillo."""
    lines = [
        f"# T02: verificador en inglés del servicio ({result['date']})",
        "",
        "Se mide `MiniCheckVerifier`, la clase que atiende `/v1/verify` (trozos de 400 tokens,",
        "máximo de apoyo, fp32, RTX 5080). Umbrales elegidos solo en la mitad de selección",
        "de `dev`, confirmados en la de confirmación y medidos en `test` sin tocar nada.",
        "`FS` es el falso apoyo: parte de afirmaciones no apoyadas que el verificador acepta.",
        "`recall`: parte de afirmaciones apoyadas que acepta. Entre corchetes, Wilson al 95 %.",
        "",
        f"AUC: selección {result['auc']['selection']:.3f}, confirmación "
        f"{result['auc']['confirmation']:.3f}, test {result['auc']['test']:.3f}.",
        f"Pares rechazados por tamaño: {result['rejected']}.",
        "",
        "| Umbral | Valor | Conjunto | FS | recall | no apoyados | apoyados |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, band in result["bands"].items():
        for part in ("selection", "confirmation", "test"):
            c = band[part]
            lines.append(
                f"| {name} | {band['threshold']:.4f} | {part} | {c['fs']:.3f} "
                f"[{c['fs_lo']:.3f}, {c['fs_hi']:.3f}] | {c['recall']:.3f} | "
                f"{c['n_neg']} | {c['n_pos']} |"
            )
    lines += [
        "",
        "## Por fuente en `test` (umbral `supported`)",
        "",
        "| Fuente | FS | recall | n |",
        "|---|---|---|---|",
    ]
    for row in result["by_source_test"]:
        lines.append(
            f"| {row['source']} | {row['fs']:.3f} | {row['recall']:.3f} | "
            f"{row['n_neg'] + row['n_pos']} |"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    """`score` (contenedor) o `report` (local)."""
    parser = argparse.ArgumentParser(prog="nli_en_service")
    sub = parser.add_subparsers(dest="action", required=True)
    s = sub.add_parser("score")
    s.add_argument("--model", default="lytang/MiniCheck-RoBERTa-Large")
    s.add_argument("--revision", default="74c8919647e61ed0f71bc177d94f10930f090068")
    s.add_argument("--cache", default="/tmp/hf")
    s.add_argument("--chunk-tokens", type=int, default=400)
    s.add_argument("--prepared-dir", type=Path, required=True)
    s.add_argument("--out-dir", type=Path, required=True)
    s.add_argument("--groups", nargs="+", required=True)
    s.add_argument("--batch-size", type=int, default=16)
    s.add_argument("--limit", type=int, default=0)
    sub.add_parser("report")
    args = parser.parse_args()
    if args.action == "score":
        return score(args)
    result = analyse(ROWS_DIR, Path("eval/.datasets/phase1/prepared"))
    results = Path("eval/results")
    (results / f"nli-en-service-{E02_DATE}.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (results / f"nli-en-service-{E02_DATE}.md").write_text(render(result), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
