"""Y02: entrena un brazo del ciclo Y y guarda los pesos de cada época.

Reglas fijas (ver `training/PLAN.md`):

- Las de recorte de X; además un `contradicted` de RAGTruth que no cabe se descarta.
- Topes por etiqueta de RAGTruth y dos `not_supported` de SEAHORSE por cada `supported`.
- A la mitad de las filas se les añade una copia con un fragmento de otro tema: `neutral`.
- Para un `not_supported`, se castiga «apoyada» y también alejarse del reparto
  neutral/contradicción que hacía el modelo original.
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

from ragmur.core.config import get_settings
from training import finetune, finetune_x
from training.filler import Pool, digest
from training.finetune_x import NOT_SUPPORTED

logger = logging.getLogger(__name__)

ARMS: Final[dict[str, frozenset[str]]] = {
    "Y1": frozenset({"seahorse", "inferes"}),
    "Y2": frozenset({"seahorse", "inferes", "ragtruth"}),
}
MEMORY_FRACTION: Final[float] = 0.85
LOG_EVERY: Final[int] = 200
RAGTRUTH_CAPS: Final[dict[str, int]] = {
    "supported": 8000,
    "unsupported": 4000,
    "contradicted": 4000,
}

Item = dict[str, Any]


def encode(
    tokenizer: Any, rows: list[Item], indices: dict[str, int], max_length: int
) -> list[Item]:
    """El recorte de X, y fuera también la contradicción de RAGTruth que no cabe."""

    def fits(row: Item) -> bool:
        if row["source"] != "ragtruth" or row["label"] != "contradicted":
            return True
        ids = tokenizer(row["premises"][0], row["hypothesis"], verbose=False)["input_ids"]
        return len(ids) <= max_length

    return finetune_x.encode(tokenizer, [r for r in rows if fits(r)], indices, max_length)


def cap_ragtruth(items: list[Item]) -> list[Item]:
    """Como mucho el tope de cada etiqueta de RAGTruth, elegido por hash del id."""
    dropped: set[str] = set()
    for label, cap in RAGTRUTH_CAPS.items():
        same = [i for i in items if i["source"] == "ragtruth" and i["label"] == label]
        dropped.update(i["id"] for i in sorted(same, key=lambda i: digest(i["id"]))[cap:])
    return [i for i in items if i["id"] not in dropped]


def filler_rows(rows: list[Item]) -> list[Item]:
    """Copias de la mitad de las filas contra un fragmento ajeno: la respuesta es neutral."""
    pools = {
        source: Pool([r for r in rows if r["source"] == source])
        for source in {r["source"] for r in rows}
    }
    return [
        row
        | {
            "id": f"{row['id']}#filler",
            "premises": pools[row["source"]].pick(row, 1),
            "label": "unsupported",
        }
        for row in rows
        if digest(str(row["id"])) % 2 == 0
    ]


def anchored_loss(
    logits: torch.Tensor, targets: torch.Tensor, split: torch.Tensor, entail: int
) -> torch.Tensor:
    """Entropía cruzada de 3 clases; para `not_supported`, la pérdida anclada.

    `split` es el reparto neutral/contradicción del modelo original (las dos clases que
    no son apoyo, en su orden). La pérdida suma «no es apoyo» y la distancia a ese
    reparto, así que un «No» ya no empuja hacia contradicción.
    """
    log_probs = torch.log_softmax(logits, dim=-1)
    others = [index for index in range(logits.shape[-1]) if index != entail]
    binary = -torch.logsumexp(log_probs[:, others], dim=-1)
    anchor = -(split * torch.log_softmax(logits[:, others], dim=-1)).sum(dim=-1)
    three_way = -log_probs.gather(1, targets.clamp(min=0).unsqueeze(1)).squeeze(1)
    return torch.where(targets == NOT_SUPPORTED, binary + anchor, three_way).mean()


def _batch(items: list[Item], pad_id: int, device: str) -> dict[str, torch.Tensor]:
    out = finetune_x.collate(items, pad_id)
    out["split"] = torch.tensor([item.get("split", [0.0, 0.0]) for item in items])
    return {key: value.to(device) for key, value in out.items()}


def _forward(model: Any, batch: dict[str, torch.Tensor], device: str) -> torch.Tensor:
    inputs = {k: batch[k] for k in ("input_ids", "attention_mask")}
    with torch.autocast(device_type="cuda", dtype=torch.bfloat16, enabled=device == "cuda"):
        logits: torch.Tensor = model(**inputs).logits
    return logits.float()


def add_teacher_split(
    model: Any, items: list[Item], entail: int, pad_id: int, batch_size: int, device: str
) -> None:
    """Guarda en cada `not_supported` el reparto del modelo antes de entrenarlo."""
    pending = [item for item in items if item["target"] == NOT_SUPPORTED]
    others = [index for index in range(3) if index != entail]
    model.eval()
    with torch.no_grad():
        for start in range(0, len(pending), batch_size):
            chunk = pending[start : start + batch_size]
            logits = _forward(model, _batch(chunk, pad_id, device), device)
            for item, split in zip(
                chunk, torch.softmax(logits[:, others], dim=-1).cpu().tolist(), strict=True
            ):
                item["split"] = split


def train_step(
    model: Any, chosen: list[Item], entail: int, pad_id: int, micro: int, device: str
) -> float:
    """Acumula el gradiente de un lote en trozos y devuelve su pérdida media.

    El resultado es el del lote entero; solo cambia cuánta memoria hace falta a la vez.
    """
    total = 0.0
    for start in range(0, len(chosen), micro):
        part = chosen[start : start + micro]
        batch = _batch(part, pad_id, device)
        loss = anchored_loss(
            _forward(model, batch, device), batch["labels"], batch["split"], entail
        )
        weighted = loss * (len(part) / len(chosen))
        weighted.backward()  # type: ignore[no-untyped-call]
        total += weighted.item()
    return total


def run(args: argparse.Namespace) -> dict[str, Any]:
    """Entrena un brazo y devuelve el informe."""
    settings = get_settings()
    sources = ARMS[args.arm]
    device = "cuda" if torch.cuda.is_available() else "cpu"
    finetune.seed_everything(args.seed)
    if device == "cuda":
        # En Windows, pasarse de la memoria de la GPU no falla: se va a la RAM y todo
        # tarda cien veces más. Con un tope, PyTorch libera su caché o falla pronto.
        torch.cuda.set_per_process_memory_fraction(MEMORY_FRACTION)
    base = {
        "revision": settings.nli_revision,
        "cache_dir": str(settings.model_cache_dir / "hub"),
    }
    tokenizer = AutoTokenizer.from_pretrained(settings.nli_model, **base)
    model = AutoModelForSequenceClassification.from_pretrained(
        settings.nli_model, dtype=torch.float32, **base
    ).to(device)
    indices = finetune.label_indices(dict(model.config.id2label))
    entail = indices["supported"]
    pad_id = int(tokenizer.pad_token_id)

    rows = finetune_x.read_train(args.train, sources)
    kept = cap_ragtruth(finetune_x.cap_negatives(encode(tokenizer, rows, indices, args.max_length)))
    ids = {item["id"] for item in kept}
    fillers = filler_rows([row for row in rows if row["id"] in ids])
    data = kept + encode(tokenizer, fillers, indices, args.max_length)
    if args.max_pairs:
        data = sorted(data, key=lambda item: digest(item["id"]))[: args.max_pairs]
    counts = dict(sorted(Counter(f"{i['source']}:{i['label']}" for i in data).items()))
    filled = sum(i["id"].endswith("#filler") for i in data)
    logger.info("%s: %d pares (%d de relleno) %s", args.arm, len(data), filled, counts)
    add_teacher_split(model, data, entail, pad_id, args.batch_size, device)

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
            mean = train_step(model, chosen, entail, pad_id, args.micro_batch, device)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            scheduler.step()
            optimizer.zero_grad(set_to_none=True)
            running += mean * len(chosen)
            step = start // args.batch_size + 1
            if step % LOG_EVERY == 0:
                logger.info(
                    "%s época %d: paso %d de %d", args.arm, epoch, step, steps // args.epochs
                )
        losses.append(running / len(data))
        logger.info("%s época %d: pérdida %.4f", args.arm, epoch, losses[-1])
        # Copia en float16, el mismo tipo con el que `/verify` carga el modelo actual.
        folder = args.output / args.arm / f"epoch{epoch}"
        state = {
            key: value.detach().cpu().half() if value.is_floating_point() else value.cpu()
            for key, value in model.state_dict().items()
        }
        model.save_pretrained(folder, state_dict=state, safe_serialization=True)
        tokenizer.save_pretrained(folder)
    return {
        "arm": args.arm,
        "sources": sorted(sources),
        "pairs": len(data),
        "filler_pairs": filled,
        "counts": counts,
        "epochs": args.epochs,
        "lr": args.lr,
        "batch_size": args.batch_size,
        "micro_batch": args.micro_batch,
        "max_length": args.max_length,
        "seed": args.seed,
        "train_loss": losses,
        "seconds": round(time.monotonic() - started, 1),
        "base_model": settings.nli_model,
        "base_revision": settings.nli_revision,
        "torch": torch.__version__,
    }


def main() -> None:
    """Entrena el brazo pedido y escribe su informe."""
    parser = argparse.ArgumentParser(description="Y02: entrena un brazo")
    parser.add_argument("--arm", choices=sorted(ARMS), required=True)
    parser.add_argument("--train", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--lr", type=float, default=1e-5)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--micro-batch", type=int, default=8)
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
