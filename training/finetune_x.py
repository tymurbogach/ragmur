"""X03: entrena un brazo del ciclo X y guarda los pesos de cada época.

La elección de época y brazo NO se hace aquí: cada punto guardado se puntúa después por el
camino de `/verify` (`training.score_x`) y se compara en `training.select_x`.

Reglas fijas (ver `training/PLAN.md`):

- Un «apoyada» cuyo texto no cabe en la longitud máxima se descarta; los demás se recortan.
- Como mucho dos `not_supported` de SEAHORSE por cada `supported` de SEAHORSE.
- `not_supported` solo castiga la probabilidad de apoyo.
- Destilación opcional: penaliza alejarse de las respuestas del modelo original.
"""

from __future__ import annotations

import argparse
import hashlib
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
from training import finetune

logger = logging.getLogger(__name__)

ARMS: Final[dict[str, tuple[frozenset[str], float]]] = {
    "X1": (frozenset({"seahorse", "inferes"}), 0.0),
    "X2": (frozenset({"seahorse", "inferes"}), 1.0),
    "X3": (frozenset({"seahorse", "inferes", "efe"}), 0.0),
    "X4": (frozenset({"seahorse", "inferes", "efe"}), 1.0),
}
NOT_SUPPORTED: Final[int] = -1
NEGATIVES_PER_POSITIVE: Final[int] = 2


def cap_negatives(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Limita los `not_supported` de SEAHORSE, elegidos por hash del id."""
    positives = sum(1 for i in items if i["source"] == "seahorse" and i["label"] == "supported")
    negatives = sorted(
        (i for i in items if i["source"] == "seahorse" and i["label"] == "not_supported"),
        key=lambda i: hashlib.sha256(str(i["id"]).encode()).digest(),
    )
    dropped = {i["id"] for i in negatives[NEGATIVES_PER_POSITIVE * positives :]}
    return [i for i in items if i["id"] not in dropped]


def encode(
    tokenizer: Any, rows: list[dict[str, Any]], indices: dict[str, int], max_length: int
) -> list[dict[str, Any]]:
    """Tokeniza aplicando el recorte desigual: un «apoyada» largo se descarta."""
    special = tokenizer.num_special_tokens_to_add(pair=True)
    kept: list[dict[str, Any]] = []
    for row in rows:
        premise, hypothesis = row["premises"][0], row["hypothesis"]
        ids = tokenizer(premise, hypothesis, verbose=False)["input_ids"]
        if len(ids) > max_length:
            claim = tokenizer(hypothesis, add_special_tokens=False)["input_ids"]
            if row["label"] == "supported" or len(claim) + special >= max_length:
                continue
            ids = tokenizer(premise, hypothesis, truncation="only_first", max_length=max_length)[
                "input_ids"
            ]
        label = row["label"]
        kept.append(
            {
                "id": row["id"],
                "source": row["source"],
                "label": label,
                "input_ids": ids,
                "target": NOT_SUPPORTED if label == "not_supported" else indices[label],
            }
        )
    return kept


def mixed_loss(logits: torch.Tensor, targets: torch.Tensor, entail: int) -> torch.Tensor:
    """Entropía cruzada de 3 clases, y para `not_supported` solo «no es apoyo».

    La segunda parte es `-log(1 - p_apoyo)`: suma las dos clases que no son apoyo, así que
    el modelo es libre de elegir entre neutral y contradicción.
    """
    log_probs = torch.log_softmax(logits, dim=-1)
    others = [index for index in range(logits.shape[-1]) if index != entail]
    binary = -torch.logsumexp(log_probs[:, others], dim=-1)
    three_way = -log_probs.gather(1, targets.clamp(min=0).unsqueeze(1)).squeeze(1)
    return torch.where(targets == NOT_SUPPORTED, binary, three_way).mean()


def distillation_loss(student: torch.Tensor, teacher: torch.Tensor) -> torch.Tensor:
    """Divergencia KL: cuánto se aleja el modelo nuevo de las respuestas del original."""
    return torch.nn.functional.kl_div(
        torch.log_softmax(student, dim=-1),
        torch.log_softmax(teacher, dim=-1),
        reduction="batchmean",
        log_target=True,
    )


def collate(batch: list[dict[str, Any]], pad_id: int) -> dict[str, torch.Tensor]:
    """Lote con relleno y máscara de atención."""
    out = finetune.collate(
        [{"input_ids": item["input_ids"], "label": item["target"]} for item in batch], pad_id
    )
    return out


def read_train(path: Path, sources: frozenset[str]) -> list[dict[str, Any]]:
    """Filas de entrenamiento de las fuentes de un brazo."""
    with path.open(encoding="utf-8") as handle:
        rows = [json.loads(line) for line in handle]
    return [row for row in rows if row["source"] in sources]


def run(args: argparse.Namespace) -> dict[str, Any]:
    """Entrena un brazo y devuelve el informe."""
    settings = get_settings()
    sources, distill_weight = ARMS[args.arm]
    device = "cuda" if torch.cuda.is_available() else "cpu"
    finetune.seed_everything(args.seed)
    cache = str(settings.model_cache_dir / "hub")
    base = {"revision": settings.nli_revision, "cache_dir": cache}
    tokenizer = AutoTokenizer.from_pretrained(settings.nli_model, **base)
    model = AutoModelForSequenceClassification.from_pretrained(
        settings.nli_model, dtype=torch.float32, **base
    ).to(device)
    teacher = None
    if distill_weight:
        teacher = (
            AutoModelForSequenceClassification.from_pretrained(
                settings.nli_model, dtype=torch.float32, **base
            )
            .to(device)
            .eval()
        )
    indices = finetune.label_indices(dict(model.config.id2label))
    entail = indices["supported"]
    encoded = encode(tokenizer, read_train(args.train, sources), indices, args.max_length)
    data = cap_negatives(encoded)
    if args.max_pairs:
        data = data[: args.max_pairs]
    counts = dict(sorted(Counter(f"{i['source']}:{i['label']}" for i in data).items()))
    logger.info("%s: %d pares %s", args.arm, len(data), counts)
    steps = math.ceil(len(data) / args.batch_size) * args.epochs
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.01)
    scheduler = torch.optim.lr_scheduler.LambdaLR(
        optimizer, finetune.linear_schedule(int(0.1 * steps), steps)
    )
    generator = random.Random(args.seed)
    pad_id = int(tokenizer.pad_token_id)
    use_bf16 = device == "cuda"
    losses: list[float] = []
    started = time.monotonic()
    for epoch in range(1, args.epochs + 1):
        model.train()
        order = list(range(len(data)))
        generator.shuffle(order)
        running = 0.0
        for start in range(0, len(order), args.batch_size):
            batch = {
                key: value.to(device)
                for key, value in collate(
                    [data[i] for i in order[start : start + args.batch_size]], pad_id
                ).items()
            }
            inputs = {k: batch[k] for k in ("input_ids", "attention_mask")}
            with torch.autocast(device_type="cuda", dtype=torch.bfloat16, enabled=use_bf16):
                logits = model(**inputs).logits
                with torch.no_grad():
                    reference = teacher(**inputs).logits if teacher is not None else None
            loss = mixed_loss(logits.float(), batch["labels"], entail)
            if reference is not None:
                loss = loss + distill_weight * distillation_loss(logits.float(), reference.float())
            loss.backward()  # type: ignore[no-untyped-call]
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            scheduler.step()
            optimizer.zero_grad(set_to_none=True)
            running += loss.item() * len(batch["labels"])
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
        "distillation": distill_weight,
        "pairs": len(data),
        "counts": counts,
        "dropped_too_long": len(read_train(args.train, sources)) - len(encoded),
        "epochs": args.epochs,
        "lr": args.lr,
        "batch_size": args.batch_size,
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
    parser = argparse.ArgumentParser(description="X03: entrena un brazo")
    parser.add_argument("--arm", choices=sorted(ARMS), required=True)
    parser.add_argument("--train", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--lr", type=float, default=1e-5)
    parser.add_argument("--batch-size", type=int, default=16)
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
