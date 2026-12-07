"""P2: ajuste fino ligero del verificador NLI con los pares de entrenamiento de InferES.

Entrada: `training/.data/train.jsonl` y `training/.data/validation.jsonl` (de `training.prepare`).
El examen nuevo (temas 6 y 10) no se lee en ningún momento.

Qué hace:

1. Mide el modelo base en validación con la misma métrica que usará cada época.
2. Entrena unas pocas épocas con tasa de aprendizaje baja y semilla fija.
3. Tras cada época mide la validación y guarda solo el mejor punto.

La métrica de elección es el recall de apoyo con falso apoyo <= 0,05, usando solo la
probabilidad de entailment. El umbral sale de la propia validación, igual para el
modelo base y para cada época, así que la comparación es justa pero optimista. La
medida con el camino real de `/verify` (regla D7) se hace en el paso P4.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import random
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import torch
import transformers
from torch.nn.utils.rnn import pad_sequence
from transformers import AutoModelForSequenceClassification, AutoTokenizer

from ragmur.core.config import get_settings

logger = logging.getLogger(__name__)

DATA_DIR: Final[Path] = Path("training/.data")
OUTPUT_DIR: Final[Path] = Path("training/.out")
# Etiqueta del proyecto -> fragmento del nombre de clase del modelo (en minúsculas).
LABEL_STEMS: Final[dict[str, str]] = {
    "supported": "entail",
    "unsupported": "neutral",
    "contradicted": "contra",
}
FALSE_SUPPORT_MAX: Final[float] = 0.05


@dataclass(frozen=True, slots=True)
class Example:
    """Un par premisa-hipótesis con su etiqueta del proyecto."""

    id: str
    premise: str
    hypothesis: str
    label: str


def read_jsonl(path: Path, limit: int | None = None) -> list[Example]:
    """Lee los pares de un `.jsonl` en el orden del fichero."""
    examples: list[Example] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            record = json.loads(line)
            if record["label"] not in LABEL_STEMS:
                raise ValueError(f"etiqueta inválida en {record['id']!r}: {record['label']!r}")
            examples.append(
                Example(record["id"], record["premise"], record["hypothesis"], record["label"])
            )
    if limit is not None:
        examples = examples[:limit]
    if not examples:
        raise ValueError(f"{path} no tiene pares")
    return examples


def label_indices(id2label: dict[int, str]) -> dict[str, int]:
    """Índice de cada etiqueta del proyecto en la cabeza de clasificación del modelo.

    Falla si el modelo no tiene exactamente una clase por etiqueta: un modelo binario
    no sirve para este entrenamiento.
    """
    indices: dict[str, int] = {}
    for label, stem in LABEL_STEMS.items():
        found = [index for index, name in id2label.items() if name.lower().startswith(stem)]
        if len(found) != 1:
            raise ValueError(f"el modelo no tiene una clase única para {label!r}: {id2label}")
        indices[label] = found[0]
    return indices


def recall_at_fs(
    scores: list[float], labels: list[str], max_false_support: float = FALSE_SUPPORT_MAX
) -> dict[str, float]:
    """Recall de apoyo con el umbral más bajo cuyo falso apoyo no pasa de `max_false_support`.

    `scores` es la probabilidad de entailment. Una afirmación se acepta si su puntuación
    es mayor que el umbral. Los negativos son `unsupported` y `contradicted`.
    """
    pairs = list(zip(scores, labels, strict=True))
    negatives = sorted((score for score, label in pairs if label != "supported"), reverse=True)
    positives = [score for score, label in pairs if label == "supported"]
    if not negatives or not positives:
        raise ValueError("hacen falta positivos y negativos para medir el recall")
    allowed = math.floor(max_false_support * len(negatives))
    threshold = negatives[allowed] if allowed < len(negatives) else -1.0
    accepted = sum(1 for s in positives if s > threshold)
    false_accepted = sum(1 for s in negatives if s > threshold)
    return {
        "threshold": threshold,
        "recall": accepted / len(positives),
        "false_support": false_accepted / len(negatives),
    }


def balanced_class_weights(labels: list[str], indices: dict[str, int]) -> list[float]:
    """Peso de cada clase, inverso a su frecuencia, en el orden de la cabeza del modelo.

    Con las tres clases igual de frecuentes todos los pesos valen 1. Una clase rara pesa
    más de 1: fallarla cuesta más durante el entrenamiento.
    """
    weights = [0.0] * len(indices)
    for label, index in indices.items():
        count = labels.count(label)
        if count == 0:
            raise ValueError(f"no hay pares de la clase {label!r}")
        weights[index] = len(labels) / (len(indices) * count)
    return weights


def encode(
    tokenizer: Any, examples: list[Example], indices: dict[str, int], max_length: int
) -> list[dict[str, Any]]:
    """Tokeniza los pares. La premisa se recorta si no cabe; la hipótesis nunca."""
    encoded = tokenizer(
        [e.premise for e in examples],
        [e.hypothesis for e in examples],
        truncation="only_first",
        max_length=max_length,
    )
    return [
        {"input_ids": ids, "label": indices[example.label]}
        for ids, example in zip(encoded["input_ids"], examples, strict=True)
    ]


def collate(batch: list[dict[str, Any]], pad_id: int) -> dict[str, torch.Tensor]:
    """Junta ejemplos en un lote con relleno y máscara de atención."""
    ids = pad_sequence(
        [torch.tensor(item["input_ids"]) for item in batch], batch_first=True, padding_value=pad_id
    )
    return {
        "input_ids": ids,
        "attention_mask": (ids != pad_id).long(),
        "labels": torch.tensor([item["label"] for item in batch]),
    }


@torch.no_grad()
def evaluate(
    model: Any,
    data: list[dict[str, Any]],
    labels: list[str],
    entail_index: int,
    pad_id: int,
    device: str,
    batch_size: int = 64,
) -> dict[str, float]:
    """Pérdida, exactitud y recall con falso apoyo <= 0,05 sobre un conjunto."""
    model.eval()
    scores: list[float] = []
    total_loss = 0.0
    correct = 0
    for start in range(0, len(data), batch_size):
        batch = {
            key: value.to(device)
            for key, value in collate(data[start : start + batch_size], pad_id).items()
        }
        logits = model(input_ids=batch["input_ids"], attention_mask=batch["attention_mask"]).logits
        logits = logits.float()
        total_loss += torch.nn.functional.cross_entropy(
            logits, batch["labels"], reduction="sum"
        ).item()
        correct += int((logits.argmax(dim=-1) == batch["labels"]).sum().item())
        scores.extend(torch.softmax(logits, dim=-1)[:, entail_index].tolist())
    return {
        "loss": total_loss / len(data),
        "accuracy": correct / len(data),
        **recall_at_fs(scores, labels),
    }


def linear_schedule(warmup_steps: int, total_steps: int) -> Callable[[int], float]:
    """Factor de la tasa de aprendizaje: sube lineal en el calentamiento y baja lineal a 0."""

    def factor(step: int) -> float:
        if step < warmup_steps:
            return (step + 1) / max(1, warmup_steps)
        return max(0.0, (total_steps - step) / max(1, total_steps - warmup_steps))

    return factor


def seed_everything(seed: int) -> None:
    """Fija las semillas de Python y PyTorch."""
    random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)


def run(args: argparse.Namespace) -> dict[str, Any]:
    """Entrena, mide cada época y guarda el mejor punto. Devuelve el informe."""
    settings = get_settings()
    model_name = args.model or settings.nli_model
    revision = args.revision or settings.nli_revision
    device = args.device or ("cuda" if torch.cuda.is_available() else "cpu")
    seed_everything(args.seed)
    cache = str(settings.model_cache_dir / "hub")
    tokenizer = AutoTokenizer.from_pretrained(model_name, revision=revision, cache_dir=cache)
    # El punto de control declara float16: para entrenar hace falta float32.
    model = AutoModelForSequenceClassification.from_pretrained(
        model_name, revision=revision, cache_dir=cache, dtype=torch.float32
    ).to(device)
    indices = label_indices(dict(model.config.id2label))
    train = read_jsonl(args.train, args.max_pairs)
    validation = read_jsonl(args.validation, args.max_pairs)
    train_data = encode(tokenizer, train, indices, args.max_length)
    validation_data = encode(tokenizer, validation, indices, args.max_length)
    validation_labels = [e.label for e in validation]
    pad_id = int(tokenizer.pad_token_id)
    entail = indices["supported"]

    def measure() -> dict[str, float]:
        return evaluate(model, validation_data, validation_labels, entail, pad_id, device)

    weights = (
        balanced_class_weights([e.label for e in train], indices)
        if args.class_weights == "balanced"
        else None
    )
    weight_tensor = None if weights is None else torch.tensor(weights, device=device)
    baseline = measure()
    logger.info("base: %s", baseline)
    steps_per_epoch = math.ceil(len(train_data) / args.batch_size)
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.01)
    total_steps = steps_per_epoch * args.epochs
    scheduler = torch.optim.lr_scheduler.LambdaLR(
        optimizer, linear_schedule(int(0.1 * total_steps), total_steps)
    )
    best = {"epoch": 0, **baseline}
    history: list[dict[str, float]] = []
    use_bf16 = device.startswith("cuda")
    generator = random.Random(args.seed)
    started = time.monotonic()
    for epoch in range(1, args.epochs + 1):
        model.train()
        order = list(range(len(train_data)))
        generator.shuffle(order)
        running = 0.0
        for start in range(0, len(order), args.batch_size):
            batch = {
                key: value.to(device)
                for key, value in collate(
                    [train_data[i] for i in order[start : start + args.batch_size]], pad_id
                ).items()
            }
            with torch.autocast(device_type="cuda", dtype=torch.bfloat16, enabled=use_bf16):
                logits = model(
                    input_ids=batch["input_ids"], attention_mask=batch["attention_mask"]
                ).logits
            loss = torch.nn.functional.cross_entropy(
                logits.float(), batch["labels"], weight=weight_tensor
            )
            loss.backward()  # type: ignore[no-untyped-call]
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            scheduler.step()
            optimizer.zero_grad(set_to_none=True)
            running += loss.item() * len(batch["labels"])
        metrics = {"epoch": epoch, "train_loss": running / len(train_data), **measure()}
        history.append(metrics)
        logger.info("época %d: %s", epoch, metrics)
        better = (metrics["recall"], -metrics["loss"]) > (best["recall"], -best["loss"])
        if better and not args.no_save:
            model.save_pretrained(args.output / "best", safe_serialization=True)
            tokenizer.save_pretrained(args.output / "best")
        if better:
            best = {"epoch": epoch, **{k: metrics[k] for k in baseline}}
    return {
        "base_model": model_name,
        "base_revision": revision,
        "device": device,
        "torch": torch.__version__,
        "transformers": transformers.__version__,
        "seed": args.seed,
        "epochs": args.epochs,
        "lr": args.lr,
        "batch_size": args.batch_size,
        "max_length": args.max_length,
        "class_weights": weights,
        "train_pairs": len(train),
        "validation_pairs": len(validation),
        "seconds": round(time.monotonic() - started, 1),
        "baseline": baseline,
        "history": history,
        "best": best,
        "saved": not args.no_save and best["epoch"] > 0,
    }


def main() -> None:
    """Punto de entrada: entrena y escribe `metrics.json` en la carpeta de salida."""
    parser = argparse.ArgumentParser(description="P2: ajuste fino del verificador en español")
    parser.add_argument("--train", type=Path, default=DATA_DIR / "train.jsonl")
    parser.add_argument("--validation", type=Path, default=DATA_DIR / "validation.jsonl")
    parser.add_argument("--output", type=Path, default=OUTPUT_DIR)
    parser.add_argument(
        "--model", default=None, help="por defecto, `nli_model` de la configuración"
    )
    parser.add_argument("--revision", default=None)
    parser.add_argument("--device", default=None)
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--lr", type=float, default=1e-5)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--max-length", type=int, default=256)
    parser.add_argument("--seed", type=int, default=13)
    parser.add_argument(
        "--class-weights",
        choices=["none", "balanced"],
        default="none",
        help="`balanced` pondera la pérdida por la inversa de la frecuencia de cada clase",
    )
    parser.add_argument("--max-pairs", type=int, default=None, help="solo para la prueba pequeña")
    parser.add_argument("--no-save", action="store_true", help="no guarda pesos (prueba pequeña)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    report = run(args)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "metrics.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    sys.stdout.write(json.dumps({"baseline": report["baseline"], "best": report["best"]}) + "\n")


if __name__ == "__main__":
    main()
