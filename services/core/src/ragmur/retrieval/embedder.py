"""Embeddings densos BGE-M3 reutilizados entre peticiones."""

from pathlib import Path
from typing import Any, cast

from sentence_transformers import SentenceTransformer


class DenseEmbedder:
    """Carga una revisión concreta del modelo de embeddings."""

    def __init__(
        self,
        model_name: str,
        revision: str,
        device: str,
        cache_dir: Path,
        query_prompt_name: str | None = None,
    ) -> None:
        self.model = SentenceTransformer(
            model_name,
            revision=revision,
            device=device,
            cache_folder=str(cache_dir / "hub"),
            trust_remote_code=False,
        )
        dimension = self.model.get_embedding_dimension()
        if dimension != 1024:
            raise RuntimeError("The configured embedding model must produce 1024 dimensions")
        self.dimension: int = dimension
        self.query_prompt_name = query_prompt_name
        if query_prompt_name is not None and query_prompt_name not in self.model.prompts:
            raise RuntimeError(f"The embedding model has no prompt named {query_prompt_name!r}")

    def embed(self, texts: list[str], batch_size: int) -> list[list[float]]:
        """Calcula vectores densos normalizados en lotes (documentos, sin prompt)."""
        return self._encode(texts, batch_size, None)

    def embed_query(self, texts: list[str], batch_size: int) -> list[list[float]]:
        """Calcula vectores de consultas, con el prompt de consulta del modelo si lo hay."""
        return self._encode(texts, batch_size, self.query_prompt_name)

    def _encode(
        self, texts: list[str], batch_size: int, prompt_name: str | None
    ) -> list[list[float]]:
        if not texts:
            return []
        vectors = self.model.encode(
            texts,
            batch_size=batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
            prompt_name=prompt_name,
        )
        return cast(list[list[float]], cast(Any, vectors).tolist())
