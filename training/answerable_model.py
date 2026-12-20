"""Ciclo N: ajuste fino puntual del reordenador y notas por fragmento.

Fichero autónomo: solo importa ``torch`` y ``transformers``, para correr en la imagen de
la API en Skynet sin el resto del repositorio. Lo prepara y lo lee
``eval.phase1.answerable``. Receta fijada antes de entrenar en
``eval/results/n-2026-12-20/plan.md``.

``all`` hace los pasos en orden: entrena, elige la época por el área bajo la curva en
validación, puntúa unos casos de control con el modelo base y puntúa los casos con la
época elegida. Los modelos se guardan en float32; las notas se calculan en float32.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import random
import sys
import time
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, Final

logger = logging.getLogger(__name__)

BASE: Final = "BAAI/bge-reranker-v2-m3"
BASE_REVISION: Final = "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
EPOCHS: Final = 2
LEARNING_RATE: Final = 1e-5
WEIGHT_DECAY: Final = 0.01
WARMUP: Final = 0.1
BATCH: Final = 16
MAX_LENGTH: Final = 512
SEED: Final = 13
SCORE_BATCH: Final = 32


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def auc(scores: Sequence[float], labels: Sequence[int]) -> float:
    """Área bajo la curva ROC: probabilidad de que un relevante puntúe más que uno que no.

    Los empates cuentan medio. Es la cuenta de Mann-Whitney con rangos medios.
    """
    order = sorted(range(len(scores)), key=lambda i: scores[i])
    ranks = [0.0] * len(scores)
    start = 0
    while start < len(order):
        end = start
        while end + 1 < len(order) and scores[order[end + 1]] == scores[order[start]]:
            end += 1
        for k in range(start, end + 1):
            ranks[order[k]] = (start + end) / 2 + 1
        start = end + 1
    positives = sum(1 for label in labels if label)
    negatives = len(labels) - positives
    if not positives or not negatives:
        raise ValueError("hacen falta las dos etiquetas")
    total = sum(rank for rank, label in zip(ranks, labels, strict=True) if label)
    return (total - positives * (positives + 1) / 2) / (positives * negatives)


def batches(rows: Sequence[dict[str, Any]], size: int) -> Iterator[Sequence[dict[str, Any]]]:
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


class Scorer:
    """Un modelo cargado una vez en float32; devuelve la nota sin normalizar de cada par."""

    def __init__(self, source: str) -> None:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        self.torch = torch
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        revision = BASE_REVISION if source == BASE else None
        self.tokenizer = AutoTokenizer.from_pretrained(source, revision=revision)
        model = AutoModelForSequenceClassification.from_pretrained(source, revision=revision)
        self.model = model.float().to(self.device)
        self.model.eval()

    def score(self, question: str, texts: Sequence[str]) -> list[float]:
        out: list[float] = []
        for start in range(0, len(texts), SCORE_BATCH):
            part = list(texts[start : start + SCORE_BATCH])
            encoded = self.tokenizer(
                [question] * len(part),
                part,
                truncation="only_second",
                max_length=MAX_LENGTH,
                padding=True,
                return_tensors="pt",
            ).to(self.device)
            with self.torch.inference_mode():
                logits = self.model(**encoded).logits.squeeze(-1)
            out += [float(value) for value in logits.float().cpu().tolist()]
        return out

    def close(self) -> None:
        del self.model
        if self.device == "cuda":
            self.torch.cuda.empty_cache()


def train(data: Path, out: Path) -> dict[str, Any]:
    """Entrena con entropía cruzada binaria sobre la etiqueta humana de cada par."""
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    random.seed(SEED)
    torch.manual_seed(SEED)
    rows = read_jsonl(data)
    tokenizer = AutoTokenizer.from_pretrained(BASE, revision=BASE_REVISION)
    model = AutoModelForSequenceClassification.from_pretrained(BASE, revision=BASE_REVISION)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = model.float().to(device)
    # El vocabulario queda fijo: conserva los otros idiomas y ahorra memoria del optimizador.
    model.get_input_embeddings().weight.requires_grad_(False)
    trainable = [p for p in model.parameters() if p.requires_grad]
    optimizer = torch.optim.AdamW(trainable, lr=LEARNING_RATE, weight_decay=WEIGHT_DECAY)
    steps = EPOCHS * math.ceil(len(rows) / BATCH)
    warmup = max(1, round(WARMUP * steps))

    def factor(step: int) -> float:
        if step < warmup:
            return (step + 1) / warmup
        return max(0.0, (steps - step) / max(1, steps - warmup))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, factor)
    loss_fn = torch.nn.BCEWithLogitsLoss()
    report: dict[str, Any] = {
        "base": [BASE, BASE_REVISION],
        "pairs": len(rows),
        "positives": sum(int(row["label"]) for row in rows),
        "trainable_parameters": sum(p.numel() for p in trainable),
        "recipe": {
            "epochs": EPOCHS,
            "learning_rate": LEARNING_RATE,
            "weight_decay": WEIGHT_DECAY,
            "warmup": WARMUP,
            "batch": BATCH,
            "max_length": MAX_LENGTH,
            "seed": SEED,
            "frozen": "word embeddings",
            "autocast": "bfloat16",
        },
        "epochs": [],
    }
    started = time.monotonic()
    for epoch in range(1, EPOCHS + 1):
        model.train()
        order = list(rows)
        random.Random(SEED + epoch).shuffle(order)
        total, count = 0.0, 0
        for part in batches(order, BATCH):
            encoded = tokenizer(
                [str(row["question"]) for row in part],
                [str(row["text"]) for row in part],
                truncation="only_second",
                max_length=MAX_LENGTH,
                padding=True,
                return_tensors="pt",
            ).to(device)
            labels = torch.tensor([float(row["label"]) for row in part], device=device)
            with torch.autocast(device, dtype=torch.bfloat16, enabled=device == "cuda"):
                logits = model(**encoded).logits.squeeze(-1)
            loss = loss_fn(logits.float(), labels)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(trainable, 1.0)
            optimizer.step()
            scheduler.step()
            optimizer.zero_grad(set_to_none=True)
            total += float(loss.detach()) * len(part)
            count += len(part)
        target = out / f"epoch{epoch}"
        model.save_pretrained(target)
        tokenizer.save_pretrained(target)
        report["epochs"].append(
            {
                "epoch": epoch,
                "loss": round(total / count, 5),
                "minutes": round((time.monotonic() - started) / 60, 1),
            }
        )
        logger.info("época %s: pérdida %.4f", epoch, total / count)
    del model, optimizer
    if device == "cuda":
        torch.cuda.empty_cache()
    (out / "train.json").write_text(json.dumps(report, indent=2) + "\n", "utf-8")
    return report


def select(pairs: Path, out: Path) -> dict[str, Any]:
    """Área bajo la curva en validación del base y de cada época; elige la mejor época."""
    rows = read_jsonl(pairs)
    labels = [int(row["label"]) for row in rows]
    areas: dict[str, float] = {}
    for name in ("base", *(f"epoch{n}" for n in range(1, EPOCHS + 1))):
        scorer = Scorer(BASE if name == "base" else str(out / name))
        scores = [scorer.score(str(row["question"]), [str(row["text"])])[0] for row in rows]
        scorer.close()
        areas[name] = round(auc(scores, labels), 5)
        logger.info("%s: área %.4f", name, areas[name])
    epochs = [name for name in areas if name != "base"]
    chosen = max(epochs, key=lambda name: (areas[name], name))
    report = {"pairs": len(rows), "positives": sum(labels), "auc": areas, "chosen": chosen}
    (out / "select.json").write_text(json.dumps(report, indent=2) + "\n", "utf-8")
    return report


def score(source: str, prepared: Path, target: Path) -> int:
    """Nota de cada fragmento de cada caso. Retoma donde se quedó."""
    done: set[tuple[str, str]] = set()
    if target.exists():
        done = {(row["set"], row["id"]) for row in read_jsonl(target)}
    scorer = Scorer(source)
    count = 0
    with target.open("a", encoding="utf-8") as handle:
        for row in read_jsonl(prepared):
            key = (str(row["set"]), str(row["id"]))
            if key in done:
                continue
            scores = scorer.score(str(row["question"]), [str(t) for t in row["texts"]])
            handle.write(json.dumps({"set": key[0], "id": key[1], "scores": scores}) + "\n")
            count += 1
    scorer.close()
    return count


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    parser = argparse.ArgumentParser(prog="answerable_model.py")
    parser.add_argument("command", choices=("all", "score"))
    parser.add_argument("--work", type=Path, required=True, help="carpeta con los ficheros")
    parser.add_argument("--model", help="para score: carpeta del modelo o el base")
    parser.add_argument("--prepared", type=Path, help="para score: casos que puntuar")
    parser.add_argument("--out", type=Path, help="para score: fichero de notas")
    args = parser.parse_args()
    work: Path = args.work
    out = work / "out"
    out.mkdir(parents=True, exist_ok=True)
    result: dict[str, Any]
    if args.command == "score":
        if args.model is None or args.prepared is None or args.out is None:
            parser.error("score pide --model, --prepared y --out")
        result = {"scored": score(args.model, args.prepared, args.out)}
    else:
        trained = train(work / "train.jsonl", out)
        chosen = select(work / "pairs.jsonl", out)
        checked = score(BASE, work / "check.jsonl", out / "check.scores.jsonl")
        scored = score(str(out / chosen["chosen"]), work / "cases.jsonl", out / "scores.jsonl")
        result = {"train": trained, "select": chosen, "checked": checked, "scored": scored}
    sys.stdout.write(json.dumps(result, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
