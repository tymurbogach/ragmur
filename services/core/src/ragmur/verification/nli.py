"""Verificación de citas con inferencia de lenguaje natural.

Clasifica pares (premisa, hipótesis) como entailment, neutral o contradiction.
La ejecución es local y reutiliza el modelo entre peticiones. Los umbrales se
calibran en desarrollo y se evalúan con datos reservados; este módulo solo
puntúa, no decide veredictos.

Un NLI (Natural Language Inference) es un modelo que, dada una premisa y una
hipótesis, dice si la premisa implica la hipótesis (entailment), la contradice
(contradiction) o no dice nada al respecto (neutral). Hay modelos binarios
(C4) que solo distinguen entailment de not_entailment: en ellos la
contradicción vale siempre 0,0 porque el modelo nunca contradice.
"""

import hashlib
import logging
from pathlib import Path
from typing import Final

import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

from ragmur.core.config import NliDtype, Settings, is_local_model

logger = logging.getLogger(__name__)

TORCH_DTYPES: Final[dict[NliDtype, torch.dtype]] = {
    "float32": torch.float32,
    "float16": torch.float16,
}


def _probabilities(logits: torch.Tensor) -> torch.Tensor:
    """Softmax en `float32`, sea cual sea la precisión del modelo.

    Con pesos en `float16` el softmax en media precisión redondea las
    probabilidades cerca de los umbrales; por eso se convierte antes.
    """
    return torch.softmax(logits.float(), dim=-1)


def _negated(label: str, name: str) -> bool:
    """Dice si `name` aparece negado dentro de `label`.

    `not_entailment` contiene `entail`, pero negado por el prefijo `not_`;
    sin esta guarda se confundiría con `entailment`.
    """
    position = label.find(name)
    prefix = label[:position] if position >= 0 else label
    return "not" in prefix or "non" in prefix


def _find_label_index(id2label: dict[int, str], names: tuple[str, ...]) -> int:
    """Localiza un índice de etiqueta sin suponer su orden.

    Primero busca una coincidencia no negada (`entailment` antes que
    `not_entailment`); si no hay ninguna, repite la búsqueda histórica por
    subcadena para no cambiar el comportamiento con modelos de 3 etiquetas.
    """
    normalized = {index: label.lower() for index, label in id2label.items()}
    for index, label in normalized.items():
        for name in names:
            if name in label and not _negated(label, name):
                return index
    for index, label in normalized.items():
        if any(name in label for name in names):
            return index
    raise RuntimeError(f"NLI label not found: {names}")


def check_local_weights(folder: Path, sha256: str) -> None:
    """Falla al arrancar si los pesos locales faltan o no son los fijados."""
    weights = folder / "model.safetensors"
    if not weights.is_file():
        raise FileNotFoundError(f"NLI weights not found: {weights}")
    digest = hashlib.sha256()
    with weights.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    if digest.hexdigest() != sha256:
        raise ValueError(f"NLI weights do not match NLI_REVISION: {weights}")


class NliVerifier:
    """Cross-encoder NLI cargado una vez y reutilizado entre peticiones."""

    def __init__(
        self,
        model_name: str,
        revision: str,
        device: str,
        cache_dir: Path,
        max_windows: int = 2000,
        tokenizer_name: str | None = None,
        tokenizer_revision: str | None = None,
        dtype: NliDtype = "float32",
    ) -> None:
        if dtype not in TORCH_DTYPES:
            raise ValueError(f"Unsupported NLI dtype: {dtype}")
        # Se comprueba antes de leer los pesos: en CPU, `float16` es lento o no
        # está implementado para todas las operaciones.
        if dtype == "float16" and not device.startswith("cuda"):
            raise ValueError(f"NLI_DTYPE=float16 requires a CUDA device, got {device!r}")
        torch_dtype = TORCH_DTYPES[dtype]
        if is_local_model(model_name):
            if tokenizer_name is not None:
                raise ValueError("a local NLI model must ship its own tokenizer")
            self._load_local(Path(model_name), revision, torch_dtype)
        else:
            self._load_hub(
                model_name, revision, cache_dir, tokenizer_name, tokenizer_revision, torch_dtype
            )
        self.dtype = dtype
        self.model.to(device)
        self.model.eval()
        self.device = device
        raw_labels: dict[int, str] = dict(self.model.config.id2label)
        self.entailment_index = _find_label_index(raw_labels, ("entail",))
        self.contradiction_index: int | None = None
        try:
            self.contradiction_index = _find_label_index(raw_labels, ("contradict", "contra"))
        except RuntimeError:
            labels = sorted(label.lower() for label in raw_labels.values())
            if labels != ["entailment", "not_entailment"]:
                raise
            # Modelo binario (C4): nunca contradice; la contradicción vale 0,0.
        if self.contradiction_index is None:
            self.label_kind = "binary"
        else:
            _find_label_index(raw_labels, ("neutral",))
            self.label_kind = "three-way"
        position_embeddings = getattr(self.model.config, "max_position_embeddings", 512)
        self.max_length = min(int(position_embeddings), 512)
        self.max_windows = max_windows

    def _load_local(self, folder: Path, sha256: str, dtype: torch.dtype) -> None:
        """Carga una carpeta del disco tras comprobar la huella de sus pesos.

        La huella cubre solo `model.safetensors`; `config.json` no queda cubierto.
        """
        check_local_weights(folder, sha256)
        self.tokenizer = AutoTokenizer.from_pretrained(
            str(folder), local_files_only=True, trust_remote_code=False
        )
        self.model = AutoModelForSequenceClassification.from_pretrained(
            str(folder),
            local_files_only=True,
            trust_remote_code=False,
            use_safetensors=True,
            dtype=dtype,
        )
        self.safetensors = True

    def _load_hub(
        self,
        model_name: str,
        revision: str,
        cache_dir: Path,
        tokenizer_name: str | None,
        tokenizer_revision: str | None,
        dtype: torch.dtype,
    ) -> None:
        """Carga un repositorio de Hugging Face con revisión fijada.

        `dtype` se pasa siempre: sin él, `transformers` 5 usa el `dtype` de
        `config.json` y algunos modelos (mDeBERTa `b5113eb`) se guardaron en
        `float16`.
        """
        tokenizer_repo = tokenizer_name or model_name
        tokenizer_rev = tokenizer_revision or revision
        self.tokenizer = AutoTokenizer.from_pretrained(
            tokenizer_repo,
            revision=tokenizer_rev,
            cache_dir=str(cache_dir / "hub"),
            trust_remote_code=False,
        )
        try:
            self.model = AutoModelForSequenceClassification.from_pretrained(
                model_name,
                revision=revision,
                cache_dir=str(cache_dir / "hub"),
                trust_remote_code=False,
                use_safetensors=True,
                dtype=dtype,
            )
            self.safetensors = True
        except OSError:
            # La base en caché puede no traer pesos `safetensors` (formato de
            # pesos seguro frente al clásico `pytorch_model.bin`): se carga sin
            # forzarlo y se anota, en lugar de fallar.
            logger.warning(
                "nli weights without safetensors, loading without forcing it: %s",
                model_name,
            )
            self.model = AutoModelForSequenceClassification.from_pretrained(
                model_name,
                revision=revision,
                cache_dir=str(cache_dir / "hub"),
                trust_remote_code=False,
                dtype=dtype,
            )
            self.safetensors = False

    def check_hypothesis(self, hypothesis: str) -> None:
        """Rechaza hipótesis que no caben con los tokens especiales."""
        if not hypothesis.strip():
            raise ValueError("Hypothesis must not be blank")
        tokens = self.tokenizer(hypothesis, add_special_tokens=False)["input_ids"]
        special = self.tokenizer.num_special_tokens_to_add(pair=True)
        if len(tokens) + special >= self.max_length:
            raise ValueError("Hypothesis exceeds the model context")

    def score_pairs(
        self, premises: list[str], hypotheses: list[str], batch_size: int
    ) -> list[tuple[float, float]]:
        """Puntúa pares por lotes y devuelve máximos por par original.

        Cada par puede generar varias ventanas sobre la premisa; se conserva el
        máximo de entailment y de contradiction por separado. La hipótesis nunca
        se trunca: si no cabe, se rechaza en lugar de puntuar solo una parte.
        """
        if len(premises) != len(hypotheses):
            raise ValueError("Premises and hypotheses must align")
        if not premises:
            return []
        for hypothesis in hypotheses:
            self.check_hypothesis(hypothesis)
        special = self.tokenizer.num_special_tokens_to_add(pair=True)
        budgets = [
            self.max_length
            - special
            - len(self.tokenizer(h, add_special_tokens=False)["input_ids"])
            for h in hypotheses
        ]
        stride = min(50, min(budgets) - 1)
        windows = 0
        for premise, budget in zip(premises, budgets, strict=True):
            length = len(self.tokenizer(premise, add_special_tokens=False)["input_ids"])
            windows += 1 + max(0, (length - budget + budget - stride - 1) // (budget - stride))
            if windows > self.max_windows:
                raise ValueError("Too many verification windows")
        encoding = self.tokenizer(
            premises,
            hypotheses,
            truncation="only_first",
            max_length=self.max_length,
            stride=stride,
            return_overflowing_tokens=True,
            padding=True,
            return_tensors="pt",
        )
        mapping: list[int] = encoding["overflow_to_sample_mapping"].tolist()
        input_ids = encoding["input_ids"]
        attention_mask = encoding["attention_mask"]
        window_ents: list[float] = []
        window_contras: list[float] = []
        with torch.no_grad():
            for start in range(0, len(input_ids), batch_size):
                batch_ids = input_ids[start : start + batch_size].to(self.device)
                batch_mask = attention_mask[start : start + batch_size].to(self.device)
                logits = self.model(input_ids=batch_ids, attention_mask=batch_mask).logits
                probs = _probabilities(logits).cpu().tolist()
                for row in probs:
                    window_ents.append(float(row[self.entailment_index]))
                    if self.contradiction_index is None:
                        window_contras.append(0.0)
                    else:
                        window_contras.append(float(row[self.contradiction_index]))
        best: dict[int, list[float]] = {}
        for sample, ent, contra in zip(mapping, window_ents, window_contras, strict=True):
            current = best.get(sample)
            if current is None:
                best[sample] = [ent, contra]
            else:
                current[0] = max(current[0], ent)
                current[1] = max(current[1], contra)
        return [(best[index][0], best[index][1]) for index in range(len(premises))]


def load_verifier(settings: Settings) -> NliVerifier:
    """Carga el modelo NLI una vez al arrancar."""
    logger.info(
        "cargando verificador NLI",
        extra={"nli_model": settings.nli_model, "nli_dtype": settings.nli_dtype},
    )
    return NliVerifier(
        settings.nli_model,
        settings.nli_revision,
        settings.resolved_device,
        settings.model_cache_dir,
        settings.verify_max_windows,
        settings.nli_tokenizer,
        settings.nli_tokenizer_revision,
        settings.nli_dtype,
    )
