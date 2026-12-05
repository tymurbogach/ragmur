"""Cálculo E01: modelos candidatos de comprobación de hechos en inglés.

Puntúa los pares preparados de `nli_ext` con un modelo candidato de la familia
MiniCheck (MIT) y guarda, por par, la probabilidad máxima de apoyo sobre los
trozos del documento. Es solo medición: ningún modelo entra en el servicio.

Receta de MiniCheck (EMNLP 2024, `minicheck/inference.py`): el documento se corta
en trozos de unos 400 tokens (500 palabras en Flan-T5) por frases, cada trozo
se une a la afirmación con el token de fin y el apoyo del documento es el
máximo de los trozos. Diferencias: el cortador de frases es una expresión
regular propia (sin `nltk`) y el cálculo va en bfloat16.

Se ejecuta dentro de un contenedor desechable de Skynet con la GPU.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

MODELS: dict[str, dict[str, Any]] = {
    "minicheck-deberta": {
        "repo": "lytang/MiniCheck-DeBERTa-v3-Large",
        "revision": "2f2d01a54fa022a7ffadb76260e1ea8bc88c82bb",
        "kind": "classifier",
        "max_length": 2048,
        "chunk": 400,
    },
    "minicheck-roberta": {
        "repo": "lytang/MiniCheck-RoBERTa-Large",
        "revision": "74c8919647e61ed0f71bc177d94f10930f090068",
        "kind": "classifier",
        "max_length": 512,
        "chunk": 400,
    },
    "minicheck-t5": {
        "repo": "lytang/MiniCheck-Flan-T5-Large",
        "revision": "96eafd01cee2d16cf81aaa2fb226b14f422a37b3",
        "kind": "t5",
        "max_length": 2048,
        "chunk": 500,
    },
}


def build_parser() -> argparse.ArgumentParser:
    """Define la línea de órdenes del cálculo."""
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.nli_en_compute")
    parser.add_argument("--model", choices=sorted(MODELS), required=True)
    parser.add_argument("--prepared-dir", type=Path, required=True)
    parser.add_argument("--groups", nargs="+", required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--limit", type=int, default=0, help="solo los N primeros pares (humo)")
    return parser


def split_chunks(sentences: list[str], limit: int, size_of: Callable[[str], int]) -> Iterator[str]:
    """Une frases en trozos de como mucho `limit` unidades (tokens o palabras).

    Una frase más larga que el límite forma un trozo propio. Nunca devuelve
    un trozo vacío.
    """
    current: list[str] = []
    count = 0
    for sentence in sentences:
        size = size_of(sentence)
        if current and count + size > limit:
            yield " ".join(current).strip()
            current, count = [sentence], size
        else:
            current.append(sentence)
            count += size
    if current:
        yield " ".join(current).strip()


_BOUNDARY = re.compile(r"(?<=[.!?])\s+(?=[\"'(\[A-Z0-9])")


def split_sentences(text: str) -> list[str]:
    """Corta por saltos de línea y por puntuación final seguida de mayúscula o cifra."""
    sentences: list[str] = []
    for block in text.split("\n"):
        sentences.extend(part for part in _BOUNDARY.split(block) if part.strip())
    return sentences


def document_chunks(document: str, limit: int, size_of: Callable[[str], int]) -> list[str]:
    """Trozos de un documento cortado por frases."""
    sentences = split_sentences(document) or [document]
    chunks = [chunk for chunk in split_chunks(sentences, limit, size_of) if chunk]
    return chunks or [document.strip() or " "]


def load_model(name: str, device: str) -> tuple[Any, Any, dict[str, Any]]:
    """Carga modelo y tokenizador del candidato (descarga dentro del contenedor)."""
    import torch
    from transformers import (
        AutoModelForSeq2SeqLM,
        AutoModelForSequenceClassification,
        AutoTokenizer,
    )

    spec = MODELS[name]
    repo, revision = str(spec["repo"]), str(spec["revision"])
    tokenizer = AutoTokenizer.from_pretrained(repo, revision=revision)
    if spec["kind"] == "t5":
        model = AutoModelForSeq2SeqLM.from_pretrained(
            repo, revision=revision, torch_dtype=torch.bfloat16
        )
    else:
        model = AutoModelForSequenceClassification.from_pretrained(
            repo, revision=revision, num_labels=2, torch_dtype=torch.bfloat16
        )
    model.to(device).eval()
    return model, tokenizer, spec


def score_chunks(
    model: Any,
    tokenizer: Any,
    spec: dict[str, Any],
    texts: list[str],
    batch_size: int,
    device: str,
) -> list[float]:
    """Probabilidad de apoyo de cada texto (trozo + fin + afirmación)."""
    import torch

    order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
    out = [0.0] * len(texts)
    for start in range(0, len(order), batch_size):
        idx = order[start : start + batch_size]
        batch = [("predict: " + texts[i]) if spec["kind"] == "t5" else texts[i] for i in idx]
        enc = tokenizer(
            batch,
            max_length=int(spec["max_length"]),
            truncation=True,
            padding=True,
            return_tensors="pt",
        ).to(device)
        with torch.no_grad():
            if spec["kind"] == "t5":
                decoder = torch.zeros(
                    (enc["input_ids"].size(0), 1), dtype=torch.long, device=device
                )
                logits = model(
                    input_ids=enc["input_ids"],
                    attention_mask=enc["attention_mask"],
                    decoder_input_ids=decoder,
                ).logits.squeeze(1)
                probs = torch.softmax(logits[:, [3, 209]].float(), dim=-1)
            else:
                probs = torch.softmax(model(**enc).logits.float(), dim=-1)
        for position, value in zip(idx, probs[:, 1].tolist(), strict=True):
            out[position] = float(value)
    return out


def run_group(
    group: str,
    args: argparse.Namespace,
    model: Any,
    tokenizer: Any,
    spec: dict[str, Any],
    device: str,
) -> dict[str, Any]:
    """Puntúa un grupo y escribe su salida (punto de control)."""
    pairs = json.loads((args.prepared_dir / f"nli_ext-{group}.json").read_text(encoding="utf-8"))
    if args.limit:
        pairs = pairs[: args.limit]
    if spec["kind"] == "t5":

        def size_of(text: str) -> int:
            return len(text.split())
    else:

        def size_of(text: str) -> int:
            return len(
                tokenizer(text, add_special_tokens=False, truncation=True, max_length=4096)[
                    "input_ids"
                ]
            )

    eos = (
        tokenizer.eos_token if spec["kind"] == "t5" else tokenizer.sep_token or tokenizer.eos_token
    )
    flat: list[str] = []
    owner: list[int] = []
    for number, pair in enumerate(pairs):
        for chunk in document_chunks(str(pair["document"]), int(spec["chunk"]), size_of):
            flat.append(f"{chunk}{eos}{pair['claim']}")
            owner.append(number)
    started = time.time()
    scores = score_chunks(model, tokenizer, spec, flat, args.batch_size, device)
    best = [0.0] * len(pairs)
    count = [0] * len(pairs)
    for number, value in zip(owner, scores, strict=True):
        best[number] = max(best[number], value)
        count[number] += 1
    rows = [
        {"id": str(pair["id"]), "p": round(best[i], 5), "n_chunks": count[i]}
        for i, pair in enumerate(pairs)
    ]
    payload = {
        "group": group,
        "model": args.model,
        "n_pairs": len(pairs),
        "n_chunks": len(flat),
        "elapsed_s": round(time.time() - started, 1),
        "rows": rows,
    }
    args.out_dir.mkdir(parents=True, exist_ok=True)
    target = args.out_dir / f"{args.model}-{group}.json"
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    tmp.replace(target)
    logger.warning(
        "%s %s: %d pares, %d trozos, %.0f s",
        args.model,
        group,
        len(pairs),
        len(flat),
        payload["elapsed_s"],
    )
    return payload


def main(argv: list[str] | None = None) -> int:
    """Puntúa los grupos pedidos con el candidato elegido."""
    import torch

    logging.basicConfig(level=logging.WARNING)
    args = build_parser().parse_args(argv)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model, tokenizer, spec = load_model(args.model, device)
    for group in args.groups:
        run_group(group, args, model, tokenizer, spec, device)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
