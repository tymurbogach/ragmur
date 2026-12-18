"""Embeddings léxicos BM25 con configuración explícita."""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
from typing import Any, Final, cast

from fastembed import SparseTextEmbedding
from huggingface_hub import snapshot_download

from ragmur.verification.language import detect_language

# Idioma que reconoce el detector -> nombre que usa FastEmbed.
_LANGUAGE_NAMES: Final = {"en": "english", "es": "spanish"}


@dataclass(frozen=True, slots=True)
class SparseVector:
    """Índices y pesos de un vector disperso."""

    indices: list[int]
    values: list[float]


class SparseEmbedder:
    """Carga BM25 con una revisión y una configuración reproducibles."""

    def __init__(
        self,
        model_name: str,
        revision: str,
        cache_dir: Path,
        language: str,
        disable_stemmer: bool,
        k: float,
        b: float,
        avg_len: float,
        extra_languages: Sequence[str] = (),
    ) -> None:
        model_path = snapshot_download(
            repo_id=model_name,
            revision=revision,
            cache_dir=str(cache_dir / "hub"),
        )

        def load(name: str) -> SparseTextEmbedding:
            return SparseTextEmbedding(
                model_name=model_name,
                cache_dir=str(cache_dir),
                specific_model_path=model_path,
                language=name,
                disable_stemmer=disable_stemmer,
                k=k,
                b=b,
                avg_len=avg_len,
            )

        self.model = load(language)
        # El primero es el idioma por defecto: sirve para los textos que el detector no reconoce.
        self._models: dict[str, SparseTextEmbedding] = {language: self.model}
        for extra in extra_languages:
            if extra not in self._models:
                self._models[extra] = load(extra)
        inner = cast(Any, self.model.model)
        words = "\n".join(sorted(inner.stopwords)).encode()
        self.metadata = {
            "model": model_name,
            "fastembed_version": version("fastembed"),
            "revision": revision,
            "language": language,
            "disable_stemmer": disable_stemmer,
            "stemmer": type(inner.stemmer).__name__ if inner.stemmer else None,
            "stopwords_sha256": hashlib.sha256(words).hexdigest(),
            "k": k,
            "b": b,
            "avg_len": avg_len,
            "token_max_length": inner.token_max_length,
        }

    def language_of(self, text: str) -> str | None:
        """Idioma de BM25 de un texto: el suyo si se carga, si no ``None``."""
        name = _LANGUAGE_NAMES.get(detect_language(text))
        return name if name in self._models else None

    def embed(self, texts: list[str], batch_size: int) -> list[SparseVector]:
        """Calcula pesos documentales BM25, cada texto con el reductor de su idioma."""
        groups: dict[str, list[int]] = {}
        for number, text in enumerate(texts):
            name = (len(self._models) > 1 and self.language_of(text)) or self.metadata["language"]
            groups.setdefault(name, []).append(number)
        vectors: list[SparseVector | None] = [None] * len(texts)
        for name, numbers in groups.items():
            found = self._models[name].embed([texts[i] for i in numbers], batch_size=batch_size)
            for number, vector in zip(numbers, found, strict=True):
                vectors[number] = SparseVector(vector.indices.tolist(), vector.values.tolist())
        return cast(list[SparseVector], vectors)

    def query_embed(self, text: str) -> SparseVector:
        """Pesos de una consulta BM25 con el reductor del idioma de la consulta.

        Si no se reconoce el idioma, usa la unión de las palabras reducidas de todos los idiomas.
        """
        known = self.language_of(text) if len(self._models) > 1 else None
        models = [self._models[known]] if known else list(self._models.values())
        merged: dict[int, float] = {}
        for model in models:
            vector = next(iter(model.query_embed(text)))
            for index, value in zip(vector.indices.tolist(), vector.values.tolist(), strict=True):
                merged[index] = max(value, merged.get(index, 0.0))
        return SparseVector(list(merged), list(merged.values()))
