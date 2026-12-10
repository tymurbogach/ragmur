"""M05: ajuste fino de bge-m3-zeroshot (dos clases) con la receta del ciclo Y.

Reglas fijas en `training/PLAN.md` («M05»). Reutiliza la preparación de Y: recorte
desigual, topes, relleno neutral. La pérdida es de dos clases: «apoya» o «no apoya».
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import random
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Final

import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

from training import finetune, finetune_x, finetune_y
from training.filler import digest
from training.finetune_x import NOT_SUPPORTED

logger = logging.getLogger(__name__)

ARMS: Final[dict[str, frozenset[str]]] = {
    "B1": finetune_y.ARMS["Y1"],
    "B2": finetune_y.ARMS["Y2"],
}
MEMORY_FRACTION: Final[float] = 0.85

Item = dict[str, Any]


def binary_indices(id2label: dict[int, str]) -> tuple[int, int]:
    """Índices de «apoya» y «no apoya» en un modelo de dos clases."""
    names = {index: label.lower() for index, label in id2label.items()}
    if sorted(names.values()) != ["entailment", "not_entailment"]:
        raise ValueError(f"no es un modelo de dos clases: {id2label}")
    entail = next(i for i, name in names.items() if name == "entailment")
    other = next(i for i, name in names.items() if name == "not_entailment")
    return entail, other


def to_binary(items: list[Item], entail: int, other: int) -> list[Item]:
    """Toda etiqueta que no es `supported` pasa a «no apoya»."""
    return [item | {"target": entail if item["label"] == "supported" else other} for item in items]


def encode(
    tokenizer: Any, rows: list[Item], entail: int, other: int, max_length: int
) -> list[Item]:
    """El recorte de Y con índices de dos clases."""
    indices = {"supported": entail, "unsupported": other, "contradicted": other}
    return to_binary(finetune_y.encode(tokenizer, rows, indices, max_length), entail, other)


def run(args: argparse.Namespace) -> dict[str, Any]:
    """Entrena un brazo y devuelve el informe."""
    sources = ARMS[args.arm]
    device = "cuda" if torch.cuda.is_available() else "cpu"
    finetune.seed_everything(args.seed)
    if device == "cuda":
        torch.cuda.set_per_process_memory_fraction(MEMORY_FRACTION)
    tokenizer = AutoTokenizer.from_pretrained(args.base)
    model = AutoModelForSequenceClassification.from_pretrained(args.base, dtype=torch.float32)
    model.gradient_checkpointing_enable()
    model.to(device)
    entail, other = binary_indices(dict(model.config.id2label))
    pad_id = int(tokenizer.pad_token_id)

    rows = finetune_x.read_train(args.train, sources)
    kept = finetune_y.cap_ragtruth(
        finetune_x.cap_negatives(encode(tokenizer, rows, entail, other, args.max_length))
    )
    ids = {item["id"] for item in kept}
    fillers = finetune_y.filler_rows([row for row in rows if row["id"] in ids])
    data = kept + encode(tokenizer, fillers, entail, other, args.max_length)
    if args.max_pairs:
        data = sorted(data, key=lambda item: digest(item["id"]))[: args.max_pairs]
    counts = dict(sorted(Counter(f"{i['source']}:{i['label']}" for i in data).items()))
    logger.info("%s: %d pares %s", args.arm, len(data), counts)
    if any(item["target"] == NOT_SUPPORTED for item in data):
        raise ValueError("queda una etiqueta sin pasar a dos clases")

    steps = math.ceil(len(data) / args.batch_size) * args.epochs
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.01)
    scheduler = torch.optim.lr_scheduler.LambdaLR(
        optimizer, finetune.linear_schedule(int(0.1 * steps), steps)
    )
    generator = random.Random(args.seed)
    losses: list[float] = []
    started = time.monotonic()
    for epoch in range(1, args.epochs + 1):
        model.train()
        order = list(range(len(data)))
        generator.shuffle(order)
        running = 0.0
        for start in range(0, len(order), args.batch_size):
            chosen = [data[i] for i in order[start : start + args.batch_size]]
            for part_start in range(0, len(chosen), args.micro_batch):
                part = chosen[part_start : part_start + args.micro_batch]
                batch = {k: v.to(device) for k, v in finetune_x.collate(part, pad_id).items()}
                with torch.autocast(
                    device_type="cuda", dtype=torch.bfloat16, enabled=device == "cuda"
                ):
                    logits = model(
                        input_ids=batch["input_ids"], attention_mask=batch["attention_mask"]
                    ).logits
                loss = torch.nn.functional.cross_entropy(logits.float(), batch["labels"])
                (loss * len(part) / len(chosen)).backward()  # type: ignore[no-untyped-call]
                running += loss.item() * len(part)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            scheduler.step()
            optimizer.zero_grad(set_to_none=True)
            step = start // args.batch_size + 1
            if step % 200 == 0:
                logger.info("%s época %d: paso %d", args.arm, epoch, step)
        losses.append(running / len(data))
        logger.info("%s época %d: pérdida %.4f", args.arm, epoch, losses[-1])
        folder = args.output / args.arm / f"epoch{epoch}"
        state = {
            key: value.detach().cpu().half() if value.is_floating_point() else value.cpu()
            for key, value in model.state_dict().items()
        }
        model.save_pretrained(folder, state_dict=state, safe_serialization=True)
        tokenizer.save_pretrained(folder)
    return {
        "arm": args.arm,
        "base": args.base,
        "sources": sorted(sources),
        "pairs": len(data),
        "counts": counts,
        "epochs": args.epochs,
        "lr": args.lr,
        "batch_size": args.batch_size,
        "micro_batch": args.micro_batch,
        "max_length": args.max_length,
        "seed": args.seed,
        "train_loss": losses,
        "seconds": round(time.monotonic() - started, 1),
        "torch": torch.__version__,
    }


def main() -> None:
    """Entrena el brazo pedido y escribe su informe."""
    parser = argparse.ArgumentParser(description="M05: ajuste fino de bge-m3")
    parser.add_argument("--arm", choices=sorted(ARMS), required=True)
    parser.add_argument("--base", required=True, help="carpeta de bge-m3-zeroshot")
    parser.add_argument("--train", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--lr", type=float, default=1e-5)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--micro-batch", type=int, default=4)
    parser.add_argument("--max-length", type=int, default=512)
    parser.add_argument("--seed", type=int, default=13)
    parser.add_argument("--max-pairs", type=int, default=None, help="solo para la prueba pequeña")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    report = run(args)
    (args.output / args.arm / "report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    sys.stdout.write(json.dumps(report) + "\n")


if __name__ == "__main__":
    main()
