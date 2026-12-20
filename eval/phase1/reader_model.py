"""El lector de D6a, sin nada más: corre en el portátil o en un contenedor con GPU.

Solo importa ``torch`` y ``transformers`` para poder ejecutarse en la imagen de ``core``
con ``PYTHONPATH`` apuntando a una copia de ``eval/``. Lee un preparado (una línea por caso
con ``set``, ``id``, ``question`` y ``texts``) y escribe una línea por caso con sus notas.
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Final

logger = logging.getLogger(__name__)

MODEL: Final = "deepset/xlm-roberta-large-squad2"
REVISION: Final = "dafe59921a75cdffc06ed3ad6e45c581b22b85cc"
# El lector solo trae el vocabulario lento (pide ``sentencepiece``). La base tiene el
# mismo fichero de vocabulario (mismo SHA en Hugging Face) y además el rápido.
TOKENIZER: Final = "FacebookAI/xlm-roberta-large"
TOKENIZER_REVISION: Final = "c23d21b0620b635a76227c604d44e43a9f0ee389"
MAX_LENGTH: Final = 384
STRIDE: Final = 128
MAX_ANSWER: Final = 30
BATCH: Final = 32


class Reader:
    """El lector cargado una vez; puntúa pares pregunta-fragmento por lotes de ventanas."""

    def __init__(self) -> None:
        import torch
        from transformers import AutoModelForQuestionAnswering, AutoTokenizer

        self.torch = torch
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.tokenizer = AutoTokenizer.from_pretrained(TOKENIZER, revision=TOKENIZER_REVISION)
        model = AutoModelForQuestionAnswering.from_pretrained(MODEL, revision=REVISION)
        # float32 también en la GPU: las notas no dependen de dónde se calculen.
        self.model = model.to(self.device)
        self.model.eval()

    def score(self, question: str, texts: Sequence[str]) -> list[float]:
        """Por fragmento: mejor respuesta menos «sin respuesta», la mejor de sus ventanas."""
        torch = self.torch
        encoded = self.tokenizer(
            [question] * len(texts),
            list(texts),
            truncation="only_second",
            max_length=MAX_LENGTH,
            stride=STRIDE,
            return_overflowing_tokens=True,
            padding="longest",
            return_tensors="pt",
        )
        owner = encoded.pop("overflow_to_sample_mapping").tolist()
        inputs = {key: encoded[key] for key in ("input_ids", "attention_mask")}
        best = [float("-inf")] * len(texts)
        for start in range(0, len(owner), BATCH):
            batch = {
                key: value[start : start + BATCH].to(self.device) for key, value in inputs.items()
            }
            with torch.inference_mode():
                out = self.model(**batch)
            starts = out.start_logits.float().cpu()
            ends = out.end_logits.float().cpu()
            for row in range(starts.shape[0]):
                window = start + row
                context = torch.tensor(
                    [sid == 1 for sid in encoded.sequence_ids(window)], dtype=torch.bool
                )
                s, e = starts[row], ends[row]
                null = float(s[0] + e[0])
                pair = s[:, None] + e[None, :]
                length = torch.arange(len(s))[None, :] - torch.arange(len(s))[:, None]
                valid = (length >= 0) & (length < MAX_ANSWER) & context[:, None] & context[None, :]
                span = float(pair.masked_fill(~valid, float("-inf")).max())
                index = owner[window]
                best[index] = max(best[index], span - null)
        return best


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.reader_model")
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    reader = Reader()
    logger.info("reader on %s", reader.device)
    done = set()
    if args.out.exists():
        done = {json.loads(line)["id"] for line in args.out.read_text("utf-8").splitlines()}
    lines = args.prepared.read_text("utf-8").splitlines()
    began = time.monotonic()
    with args.out.open("a", encoding="utf-8") as handle:
        for number, line in enumerate(lines, 1):
            case = json.loads(line)
            if case["id"] in done:
                continue
            scores = reader.score(case["question"], case["texts"])
            handle.write(
                json.dumps({"set": case["set"], "id": case["id"], "scores": scores}) + "\n"
            )
            if number % 500 == 0:
                handle.flush()
                logger.info("%d/%d %.0fs", number, len(lines), time.monotonic() - began)
    logger.info("done %d in %.0fs", len(lines), time.monotonic() - began)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
