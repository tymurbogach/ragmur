"""Verificador de hechos en inglés (MiniCheck-RoBERTa-Large, licencia MIT).

MiniCheck (Tang et al., EMNLP 2024) es un modelo binario: dice si un texto de
referencia apoya una afirmación, pero no distingue contradicción de neutral.
Por eso su salida de contradicción vale siempre 0,0, igual que la de los
modelos binarios de `nli.py`.

Receta del artículo: el documento se corta por frases en trozos de unos 400
tokens, cada trozo se une a la afirmación con el token de separación y el apoyo
del documento es el máximo de los trozos. La afirmación nunca se trunca: el
trozo se acorta para que las dos partes quepan en el contexto del modelo.
"""

import logging
import re
from collections.abc import Callable, Iterator
from pathlib import Path

import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

from ragmur.core.config import Settings

logger = logging.getLogger(__name__)

MIN_CHUNK_TOKENS = 64
_BOUNDARY = re.compile(r"(?<=[.!?])\s+(?=[\"'(\[A-Z0-9])")


def split_sentences(text: str) -> list[str]:
    """Corta por saltos de línea y por punto final seguido de mayúscula o cifra."""
    sentences: list[str] = []
    for block in text.split("\n"):
        sentences.extend(part for part in _BOUNDARY.split(block) if part.strip())
    return sentences


def split_chunks(sentences: list[str], sizes: list[int], limit: int) -> Iterator[list[int]]:
    """Agrupa índices de frases en trozos de como mucho `limit` tokens.

    Una frase más larga que el límite forma un trozo propio; el llamador la
    parte por tokens. Nunca devuelve un trozo vacío.
    """
    current: list[int] = []
    count = 0
    for index in range(len(sentences)):
        size = sizes[index]
        if current and count + size > limit:
            yield current
            current, count = [index], size
        else:
            current.append(index)
            count += size
    if current:
        yield current


class MiniCheckVerifier:
    """Clasificador binario de apoyo, cargado una vez y reutilizado entre peticiones."""

    label_kind = "binary"

    def __init__(
        self,
        model_name: str,
        revision: str,
        device: str,
        cache_dir: Path,
        max_windows: int = 2000,
        chunk_tokens: int = 400,
    ) -> None:
        self.tokenizer = AutoTokenizer.from_pretrained(
            model_name,
            revision=revision,
            cache_dir=str(cache_dir / "hub"),
            trust_remote_code=False,
        )
        # `num_labels=2`: la etiqueta 1 es «apoyado», como en el repositorio original.
        self.model = AutoModelForSequenceClassification.from_pretrained(
            model_name,
            revision=revision,
            cache_dir=str(cache_dir / "hub"),
            trust_remote_code=False,
            num_labels=2,
        )
        self.model.to(device)
        self.model.eval()
        self.device = device
        position_embeddings = getattr(self.model.config, "max_position_embeddings", 514)
        # RoBERTa reserva 2 posiciones: el contexto útil es `max_position_embeddings - 2`.
        self.max_length = min(int(position_embeddings) - 2, 512)
        self.max_windows = max_windows
        self.chunk_tokens = chunk_tokens
        self.separator = self.tokenizer.sep_token or self.tokenizer.eos_token
        self.special = self.tokenizer.num_special_tokens_to_add(pair=False) + len(
            self.tokenizer(self.separator, add_special_tokens=False)["input_ids"]
        )

    def _claim_tokens(self, hypothesis: str) -> int:
        return len(self.tokenizer(hypothesis, add_special_tokens=False)["input_ids"])

    def check_hypothesis(self, hypothesis: str) -> None:
        """Rechaza afirmaciones que dejan menos de `MIN_CHUNK_TOKENS` para el texto."""
        if not hypothesis.strip():
            raise ValueError("Hypothesis must not be blank")
        if self._claim_tokens(hypothesis) + self.special + MIN_CHUNK_TOKENS > self.max_length:
            raise ValueError("Hypothesis exceeds the model context")

    def _token_slices(self, text: str, limit: int) -> list[str]:
        """Parte un texto sin frases cortables en trozos de `limit` tokens."""
        ids = self.tokenizer(text, add_special_tokens=False)["input_ids"]
        return [
            str(self.tokenizer.decode(ids[start : start + limit])).strip()
            for start in range(0, len(ids), limit)
        ]

    def premise_chunks(self, premise: str, limit: int) -> list[str]:
        """Trozos de la premisa que caben en `limit` tokens, cortados por frases."""
        sentences = split_sentences(premise) or [premise]
        sizes = [
            len(ids) for ids in self.tokenizer(sentences, add_special_tokens=False)["input_ids"]
        ]
        chunks: list[str] = []
        for group in split_chunks(sentences, sizes, limit):
            text = " ".join(sentences[i] for i in group).strip()
            if sum(sizes[i] for i in group) > limit:
                chunks.extend(piece for piece in self._token_slices(text, limit) if piece)
            elif text:
                chunks.append(text)
        return chunks or [" "]

    def score_pairs(
        self, premises: list[str], hypotheses: list[str], batch_size: int
    ) -> list[tuple[float, float]]:
        """Devuelve `(apoyo, 0.0)` por par: el máximo de apoyo sobre los trozos de la premisa."""
        if len(premises) != len(hypotheses):
            raise ValueError("Premises and hypotheses must align")
        if not premises:
            return []
        for hypothesis in hypotheses:
            self.check_hypothesis(hypothesis)
        texts: list[str] = []
        owner: list[int] = []
        size_of: Callable[[str], int] = self._claim_tokens
        for number, (premise, hypothesis) in enumerate(zip(premises, hypotheses, strict=True)):
            limit = min(self.chunk_tokens, self.max_length - self.special - size_of(hypothesis))
            for chunk in self.premise_chunks(premise, limit):
                texts.append(f"{chunk}{self.separator}{hypothesis}")
                owner.append(number)
            if len(texts) > self.max_windows:
                raise ValueError("Too many verification windows")
        best = [0.0] * len(premises)
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        with torch.no_grad():
            for start in range(0, len(order), batch_size):
                idx = order[start : start + batch_size]
                encoded = self.tokenizer(
                    [texts[i] for i in idx],
                    max_length=self.max_length,
                    truncation=True,
                    padding=True,
                    return_tensors="pt",
                ).to(self.device)
                probs = torch.softmax(self.model(**encoded).logits.float(), dim=-1)
                for position, value in zip(idx, probs[:, 1].tolist(), strict=True):
                    best[owner[position]] = max(best[owner[position]], float(value))
        return [(value, 0.0) for value in best]


def load_english_verifier(settings: Settings) -> MiniCheckVerifier | None:
    """Carga el verificador en inglés si está configurado; `None` si se desactiva."""
    if settings.nli_en_model is None:
        return None
    return MiniCheckVerifier(
        settings.nli_en_model,
        settings.nli_en_revision,
        settings.resolved_device,
        settings.model_cache_dir,
        settings.verify_max_windows,
        settings.nli_en_chunk_tokens,
    )
