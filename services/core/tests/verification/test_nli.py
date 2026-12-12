"""Verificador NLI con etiquetas leídas de la configuración."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
import torch
from pydantic import ValidationError

from ragmur.core.config import Settings
from ragmur.verification.nli import NliVerifier


def _verifier(monkeypatch: pytest.MonkeyPatch) -> NliVerifier:
    encoding = {
        "input_ids": torch.tensor([[1, 2, 3]]),
        "attention_mask": torch.tensor([[1, 1, 1]]),
        "overflow_to_sample_mapping": torch.tensor([0]),
    }

    def fake_tokenize(*args: object, **kwargs: object) -> dict[str, object]:
        if kwargs.get("add_special_tokens") is False:
            text = args[0]
            assert isinstance(text, str)
            return {"input_ids": [1] * min(len(text.split()), 10)}
        return encoding  # type: ignore[return-value]

    tokenizer = Mock()
    tokenizer.model_max_length = 512
    tokenizer.num_special_tokens_to_add.return_value = 3
    tokenizer.side_effect = fake_tokenize
    model = Mock()
    model.config = SimpleNamespace(
        id2label={0: "contradiction", 1: "entailment", 2: "neutral"},
        max_position_embeddings=512,
    )
    model.return_value = SimpleNamespace(logits=torch.tensor([[0.1, 2.0, 0.1]]))
    monkeypatch.setattr(
        "ragmur.verification.nli.AutoTokenizer.from_pretrained", Mock(return_value=tokenizer)
    )
    monkeypatch.setattr(
        "ragmur.verification.nli.AutoModelForSequenceClassification.from_pretrained",
        Mock(return_value=model),
    )
    verifier = NliVerifier("model", "rev", "cpu", Path("/tmp"))
    verifier.tokenizer = tokenizer
    verifier.model = model
    return verifier


def test_nli_reads_labels_and_scores_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    verifier = _verifier(monkeypatch)
    assert verifier.entailment_index == 1 and verifier.contradiction_index == 0
    scores = verifier.score_pairs(["premisa larga"], ["hipótesis"], batch_size=8)
    assert len(scores) == 1
    ent, contra = scores[0]
    assert ent > contra


def test_nli_rejects_blank_and_long_hypothesis(monkeypatch: pytest.MonkeyPatch) -> None:
    verifier = _verifier(monkeypatch)
    with pytest.raises(ValueError):
        verifier.check_hypothesis("   ")

    def fake_tokenize(*args: object, **kwargs: object) -> dict[str, object]:
        if kwargs.get("add_special_tokens") is False:
            return {"input_ids": [1] * 600}
        return {
            "input_ids": torch.tensor([[1, 2, 3]]),
            "attention_mask": torch.tensor([[1, 1, 1]]),
            "overflow_to_sample_mapping": torch.tensor([0]),
        }

    verifier.tokenizer.side_effect = fake_tokenize
    with pytest.raises(ValueError):
        verifier.check_hypothesis("hipótesis demasiado larga " * 100)
    with pytest.raises(ValueError):
        verifier.score_pairs(["a", "b"], ["solo una"], batch_size=8)
    assert verifier.score_pairs([], [], batch_size=8) == []


def test_nli_limits_windows_before_model_execution(monkeypatch: pytest.MonkeyPatch) -> None:
    verifier = _verifier(monkeypatch)
    verifier.max_windows = 1
    verifier.max_length = 5
    verifier.tokenizer.side_effect = lambda text, **kwargs: (
        {"input_ids": list(range(10))} if text == "premise" else {"input_ids": [1]}
    )
    with pytest.raises(ValueError, match="Too many verification windows"):
        verifier.score_pairs(["premise"], ["claim"], 8)
    verifier.model.assert_not_called()


def test_long_hypothesis_with_cached_tokenizer(monkeypatch: pytest.MonkeyPatch) -> None:
    from transformers import AutoTokenizer

    path = Path("models/huggingface/hub/models--MoritzLaurer--mDeBERTa-v3-base-xnli-")
    path = (
        path.with_name(path.name + "multilingual-nli-2mil7")
        / "snapshots"
        / ("b5113eb38ab63efdd7f280f8c144ea8b13f978ce")
    )
    if not path.is_dir():
        pytest.skip("Requires the cached NLI tokenizer")
    tokenizer = AutoTokenizer.from_pretrained(path, local_files_only=True)
    verifier = _verifier(monkeypatch)
    verifier.tokenizer = tokenizer
    verifier.model = Mock(
        side_effect=lambda input_ids, attention_mask: SimpleNamespace(
            logits=torch.zeros((len(input_ids), 3))
        )
    )
    hypothesis = "palabra " * 230
    assert len(verifier.tokenizer(hypothesis, add_special_tokens=False)["input_ids"]) == 460
    assert len(verifier.score_pairs(["texto de evidencia " * 100], [hypothesis], 8)) == 1


def _custom_verifier(
    monkeypatch: pytest.MonkeyPatch,
    id2label: dict[int, str],
    logits: list[list[float]],
    tokenizer_name: str | None = None,
    tokenizer_revision: str | None = None,
    model_name: str = "modelo/falso",
    revision: str = "rev-falsa",
) -> tuple[NliVerifier, Mock, Mock]:
    """Construye un verificador con etiquetas y logits a medida."""
    encoding = {
        "input_ids": torch.tensor([[1, 2, 3]]),
        "attention_mask": torch.tensor([[1, 1, 1]]),
        "overflow_to_sample_mapping": torch.tensor([0]),
    }

    def fake_tokenize(*args: object, **kwargs: object) -> dict[str, object]:
        if kwargs.get("add_special_tokens") is False:
            text = args[0]
            assert isinstance(text, str)
            return {"input_ids": [1] * min(len(text.split()), 10)}
        return encoding  # type: ignore[return-value]

    tokenizer = Mock()
    tokenizer.num_special_tokens_to_add.return_value = 3
    tokenizer.side_effect = fake_tokenize
    model = Mock()
    model.config = SimpleNamespace(id2label=id2label, max_position_embeddings=512)
    model.return_value = SimpleNamespace(logits=torch.tensor(logits))
    tok_mock = Mock(return_value=tokenizer)
    model_mock = Mock(return_value=model)
    monkeypatch.setattr("ragmur.verification.nli.AutoTokenizer.from_pretrained", tok_mock)
    monkeypatch.setattr(
        "ragmur.verification.nli.AutoModelForSequenceClassification.from_pretrained",
        model_mock,
    )
    verifier = NliVerifier(
        model_name,
        revision,
        "cpu",
        Path("/tmp"),
        tokenizer_name=tokenizer_name,
        tokenizer_revision=tokenizer_revision,
    )
    return verifier, tok_mock, model_mock


def test_nli_binary_labels_never_contradict(monkeypatch: pytest.MonkeyPatch) -> None:
    """Las etiquetas binarias (`entailment`, `not_entailment`) valen 0,0 contra."""
    verifier, _, _ = _custom_verifier(
        monkeypatch, {0: "entailment", 1: "not_entailment"}, [[3.0, 0.5]]
    )
    assert verifier.label_kind == "binary"
    assert verifier.contradiction_index is None
    (ent, contra) = verifier.score_pairs(["premisa"], ["hipótesis"], batch_size=8)[0]
    assert ent > 0.9
    assert contra == 0.0


def test_nli_does_not_confuse_not_entailment(monkeypatch: pytest.MonkeyPatch) -> None:
    """`not_entailment` no se toma por apoyo aunque vaya primero."""
    verifier, _, _ = _custom_verifier(
        monkeypatch, {0: "not_entailment", 1: "entailment"}, [[0.5, 3.0]]
    )
    assert verifier.entailment_index == 1
    (ent, _) = verifier.score_pairs(["premisa"], ["hipótesis"], batch_size=8)[0]
    assert ent > 0.9


def test_nli_loads_separate_tokenizer(monkeypatch: pytest.MonkeyPatch) -> None:
    """El tokenizador sale de `nli_tokenizer` cuando está definido."""
    _, tok_mock, model_mock = _custom_verifier(
        monkeypatch,
        {0: "contradiction", 1: "neutral", 2: "entailment"},
        [[0.1, 0.1, 2.0]],
        tokenizer_name="FacebookAI/xlm-roberta-large",
        tokenizer_revision="c23d21b",
    )
    assert tok_mock.call_args.args[0] == "FacebookAI/xlm-roberta-large"
    assert tok_mock.call_args.kwargs["revision"] == "c23d21b"
    assert tok_mock.call_args.kwargs["trust_remote_code"] is False
    assert model_mock.call_args.args[0] == "modelo/falso"
    assert model_mock.call_args.kwargs["use_safetensors"] is True
    assert model_mock.call_args.kwargs["trust_remote_code"] is False


def test_nli_default_loads_tokenizer_from_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sin tokenizador separado, el comportamiento es el actual."""
    _, tok_mock, _model_mock = _custom_verifier(
        monkeypatch,
        {0: "contradiction", 1: "entailment", 2: "neutral"},
        [[0.1, 2.0, 0.1]],
    )
    assert tok_mock.call_args.args[0] == "modelo/falso"
    assert tok_mock.call_args.kwargs["revision"] == "rev-falsa"
    assert tok_mock.call_args.kwargs["trust_remote_code"] is False


def test_nli_safetensors_fallback_is_annotated(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Sin `safetensors` en caché, carga sin forzarlo y lo anota."""
    tokenizer = Mock()
    tokenizer.num_special_tokens_to_add.return_value = 3
    monkeypatch.setattr(
        "ragmur.verification.nli.AutoTokenizer.from_pretrained",
        Mock(return_value=tokenizer),
    )
    model = Mock()
    model.config = SimpleNamespace(
        id2label={0: "contradiction", 1: "entailment", 2: "neutral"},
        max_position_embeddings=512,
    )
    model.return_value = SimpleNamespace(logits=torch.tensor([[0.1, 2.0, 0.1]]))
    from_pretrained = Mock(side_effect=[OSError("sin safetensors"), model])
    monkeypatch.setattr(
        "ragmur.verification.nli.AutoModelForSequenceClassification.from_pretrained",
        from_pretrained,
    )
    with caplog.at_level("WARNING", logger="ragmur.verification.nli"):
        verifier = NliVerifier("modelo/falso", "rev-falsa", "cpu", Path("/tmp"))
    assert verifier.safetensors is False
    assert "safetensors" in caplog.text
    assert from_pretrained.call_count == 2
    assert from_pretrained.call_args_list[0].kwargs["use_safetensors"] is True
    assert "use_safetensors" not in from_pretrained.call_args_list[1].kwargs


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "database_url": "postgresql+asyncpg://localhost/db",
        "api_key_hmac_secret": "test-secret",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_nli_tokenizer_defaults_to_model() -> None:
    """Sin tokenizador separado, sale del propio modelo."""
    settings = _settings()
    assert settings.nli_tokenizer is None
    assert settings.nli_tokenizer_revision is None


def test_nli_tokenizer_requires_revision() -> None:
    """Tokenizador y revisión viajan juntos o no viajan."""
    with pytest.raises(ValidationError):
        _settings(nli_tokenizer="FacebookAI/xlm-roberta-large")
    with pytest.raises(ValidationError):
        _settings(nli_tokenizer_revision="c23d21b")
    settings = _settings(
        nli_tokenizer="FacebookAI/xlm-roberta-large",
        nli_tokenizer_revision="c23d21b",
    )
    assert settings.nli_tokenizer == "FacebookAI/xlm-roberta-large"
    assert settings.nli_tokenizer_revision == "c23d21b"


def test_empty_nli_tokenizer_becomes_none() -> None:
    """Una variable vacía equivale a no definir el tokenizador."""
    settings = _settings(nli_tokenizer="", nli_tokenizer_revision="")
    assert settings.nli_tokenizer is None
    assert settings.nli_tokenizer_revision is None


def _local_folder(tmp_path: Path, content: bytes = b"pesos") -> tuple[Path, str]:
    import hashlib

    folder = tmp_path / "es-b1"
    folder.mkdir()
    (folder / "model.safetensors").write_bytes(content)
    return folder, hashlib.sha256(content).hexdigest()


def test_local_model_checks_hash_and_loads_offline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Una carpeta local se carga sin red y solo si su huella coincide."""
    folder, digest = _local_folder(tmp_path)
    _, tok_mock, model_mock = _custom_verifier(
        monkeypatch,
        {0: "entailment", 1: "not_entailment"},
        [[2.0, 0.1]],
        model_name=str(folder),
        revision=digest,
    )
    assert tok_mock.call_args.args[0] == str(folder)
    assert tok_mock.call_args.kwargs["local_files_only"] is True
    assert model_mock.call_args.kwargs["local_files_only"] is True
    assert model_mock.call_args.kwargs["use_safetensors"] is True
    assert "revision" not in model_mock.call_args.kwargs


def test_local_model_rejects_wrong_hash(tmp_path: Path) -> None:
    folder, _ = _local_folder(tmp_path)
    with pytest.raises(ValueError, match="do not match"):
        NliVerifier(str(folder), "0" * 64, "cpu", tmp_path)


def test_local_model_requires_weights(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        NliVerifier(str(tmp_path / "falta"), "0" * 64, "cpu", tmp_path)


def test_local_model_rejects_separate_tokenizer(tmp_path: Path) -> None:
    folder, digest = _local_folder(tmp_path)
    with pytest.raises(ValueError, match="own tokenizer"):
        NliVerifier(
            str(folder), digest, "cpu", tmp_path, tokenizer_name="x", tokenizer_revision="y"
        )


def test_local_model_needs_sha256_revision() -> None:
    """Una ruta exige la huella; un nombre de Hugging Face sigue igual."""
    with pytest.raises(ValidationError, match="SHA-256"):
        _settings(nli_model="./models/verifiers/x", nli_revision="main")
    assert _settings().nli_model == "./models/verifiers/es-b1-epoch1"
    revision = "b5113eb38ab63efdd7f280f8c144ea8b13f978ce"
    hub = _settings(nli_model="MoritzLaurer/x", nli_revision=revision)
    assert hub.nli_revision.startswith("b5113eb")


def test_nli_dtype_defaults_to_float32() -> None:
    """Sin `NLI_DTYPE`, el verificador sigue en `float32`."""
    assert _settings().nli_dtype == "float32"
    assert _settings(nli_dtype="float16").nli_dtype == "float16"


def test_nli_dtype_rejects_invalid_value(monkeypatch: pytest.MonkeyPatch) -> None:
    """Un valor no válido en el entorno falla al construir la configuración."""
    monkeypatch.setenv("NLI_DTYPE", "bfloat16")
    with pytest.raises(ValidationError, match="nli_dtype"):
        _settings()
    with pytest.raises(ValidationError):
        _settings(nli_dtype="half")


def test_nli_dtype_env_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NLI_DTYPE", "float16")
    assert _settings().nli_dtype == "float16"


def test_float16_on_cpu_fails_before_loading(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`float16` sin CUDA falla con un error claro antes de leer pesos."""
    tok_mock = Mock()
    model_mock = Mock()
    monkeypatch.setattr("ragmur.verification.nli.AutoTokenizer.from_pretrained", tok_mock)
    monkeypatch.setattr(
        "ragmur.verification.nli.AutoModelForSequenceClassification.from_pretrained",
        model_mock,
    )
    with pytest.raises(ValueError, match="float16 requires a CUDA device"):
        NliVerifier("modelo/falso", "rev-falsa", "cpu", tmp_path, dtype="float16")
    # Carpeta sin pesos: si comprobara la huella antes, el error sería otro.
    with pytest.raises(ValueError, match="float16 requires a CUDA device"):
        NliVerifier(str(tmp_path / "falta"), "0" * 64, "cpu", tmp_path, dtype="float16")
    tok_mock.assert_not_called()
    model_mock.assert_not_called()


def test_hub_load_forwards_dtype(monkeypatch: pytest.MonkeyPatch) -> None:
    """La precisión llega a `from_pretrained` en la carga desde Hugging Face."""
    _, _, model_mock = _custom_verifier(
        monkeypatch, {0: "contradiction", 1: "entailment", 2: "neutral"}, [[0.1, 2.0, 0.1]]
    )
    assert model_mock.call_args.kwargs["dtype"] is torch.float32


def test_hub_load_forwards_float16_on_cuda(monkeypatch: pytest.MonkeyPatch) -> None:
    """Con CUDA se admite `float16`; también en la carga sin `safetensors`."""
    model = Mock()
    model.config = SimpleNamespace(
        id2label={0: "contradiction", 1: "entailment", 2: "neutral"},
        max_position_embeddings=512,
    )
    monkeypatch.setattr(
        "ragmur.verification.nli.AutoTokenizer.from_pretrained", Mock(return_value=Mock())
    )
    from_pretrained = Mock(side_effect=[OSError("sin safetensors"), model])
    monkeypatch.setattr(
        "ragmur.verification.nli.AutoModelForSequenceClassification.from_pretrained",
        from_pretrained,
    )
    verifier = NliVerifier("modelo/falso", "rev-falsa", "cuda", Path("/tmp"), dtype="float16")
    assert verifier.dtype == "float16"
    assert [call.kwargs["dtype"] for call in from_pretrained.call_args_list] == [
        torch.float16,
        torch.float16,
    ]
    model.to.assert_called_once_with("cuda")


def test_local_load_forwards_dtype(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """La precisión llega a `from_pretrained` en la carga de una carpeta local."""
    folder, digest = _local_folder(tmp_path)
    _, _, model_mock = _custom_verifier(
        monkeypatch,
        {0: "entailment", 1: "not_entailment"},
        [[2.0, 0.1]],
        model_name=str(folder),
        revision=digest,
    )
    assert model_mock.call_args.kwargs["dtype"] is torch.float32
    verifier = NliVerifier(str(folder), digest, "cuda:0", tmp_path, dtype="float16")
    assert model_mock.call_args.kwargs["dtype"] is torch.float16
    assert verifier.dtype == "float16"


def test_load_verifier_passes_settings_dtype(monkeypatch: pytest.MonkeyPatch) -> None:
    """El servicio construye el verificador con `settings.nli_dtype`."""
    from ragmur.verification import nli

    built = Mock()
    monkeypatch.setattr(nli, "NliVerifier", built)
    settings = _settings(nli_dtype="float16", embedding_device="cpu")
    nli.load_verifier(settings)
    assert built.call_args.args[-1] == "float16"


def test_probabilities_cast_float16_logits_to_float32() -> None:
    """El softmax se calcula en `float32` aunque el modelo dé `float16`."""
    from ragmur.verification.nli import _probabilities

    logits = torch.tensor([[0.1, 2.0, -1.5], [9.0, -9.0, 0.0]], dtype=torch.float16)
    probs = _probabilities(logits)
    assert probs.dtype == torch.float32
    expected = torch.softmax(logits.to(torch.float32), dim=-1)
    assert torch.equal(probs, expected)


def test_score_pairs_casts_float16_logits(monkeypatch: pytest.MonkeyPatch) -> None:
    """`score_pairs` pasa los logits a `float32` antes del softmax."""
    verifier = _verifier(monkeypatch)
    half = torch.tensor([[0.1, 2.0, 0.1]], dtype=torch.float16)
    verifier.model.return_value = SimpleNamespace(logits=half)
    seen: list[torch.dtype] = []
    real_softmax = torch.softmax

    def spy(tensor: torch.Tensor, dim: int) -> torch.Tensor:
        seen.append(tensor.dtype)
        return real_softmax(tensor, dim=dim)

    monkeypatch.setattr("ragmur.verification.nli.torch.softmax", spy)
    ((ent, contra),) = verifier.score_pairs(["premisa"], ["hipótesis"], batch_size=8)
    assert seen == [torch.float32]
    expected = real_softmax(half.float(), dim=-1)[0]
    assert ent == float(expected[1])
    assert contra == float(expected[0])
