"""Pruebas de las piezas puras del ajuste fino, sin cargar ningún modelo real."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import torch

from training import finetune


def test_label_indices_maps_each_project_label() -> None:
    id2label = {0: "entailment", 1: "neutral", 2: "contradiction"}
    assert finetune.label_indices(id2label) == {
        "supported": 0,
        "unsupported": 1,
        "contradicted": 2,
    }


def test_label_indices_rejects_binary_model() -> None:
    with pytest.raises(ValueError, match="unsupported"):
        finetune.label_indices({0: "entailment", 1: "not_entailment"})


def test_recall_at_fs_picks_threshold_that_respects_false_support() -> None:
    # 20 negativos con puntuaciones 0,00 a 0,19: con FS 0,05 se admite 1 falso apoyo.
    negatives = [i / 100 for i in range(20)]
    positives = [0.18, 0.5, 0.9, 0.95]
    scores = negatives + positives
    labels = ["unsupported"] * 10 + ["contradicted"] * 10 + ["supported"] * 4
    result = finetune.recall_at_fs(scores, labels)
    assert result["false_support"] <= 0.05
    assert result["threshold"] == pytest.approx(0.18)
    # El positivo de 0,18 queda en el umbral y no se acepta.
    assert result["recall"] == pytest.approx(3 / 4)


def test_recall_at_fs_needs_both_classes() -> None:
    with pytest.raises(ValueError, match="positivos y negativos"):
        finetune.recall_at_fs([0.9, 0.8], ["supported", "supported"])


def test_read_jsonl_rejects_unknown_label(tmp_path: Path) -> None:
    path = tmp_path / "bad.jsonl"
    path.write_text(
        json.dumps({"id": "a", "premise": "p", "hypothesis": "h", "label": "neutral"}) + "\n"
    )
    with pytest.raises(ValueError, match="etiqueta inválida"):
        finetune.read_jsonl(path)


def test_read_jsonl_applies_limit(tmp_path: Path) -> None:
    path = tmp_path / "ok.jsonl"
    lines = [
        json.dumps({"id": str(i), "premise": "p", "hypothesis": "h", "label": "supported"})
        for i in range(5)
    ]
    path.write_text("\n".join(lines) + "\n")
    assert [e.id for e in finetune.read_jsonl(path, limit=2)] == ["0", "1"]


def test_collate_pads_and_masks() -> None:
    batch = [{"input_ids": [5, 6, 7], "label": 0}, {"input_ids": [5], "label": 2}]
    out = finetune.collate(batch, pad_id=1)
    assert out["input_ids"].tolist() == [[5, 6, 7], [5, 1, 1]]
    assert out["attention_mask"].tolist() == [[1, 1, 1], [1, 0, 0]]
    assert out["labels"].tolist() == [0, 2]


def test_evaluate_scores_with_a_fake_model() -> None:
    class FakeModel(torch.nn.Module):
        def forward(self, input_ids: torch.Tensor, attention_mask: torch.Tensor) -> SimpleNamespace:
            # El primer token decide la clase: 10 -> entailment, 11 -> contradiction.
            logits = torch.full((input_ids.shape[0], 3), -5.0)
            for row, token in enumerate(input_ids[:, 0].tolist()):
                logits[row, 0 if token == 10 else 2] = 5.0
            return SimpleNamespace(logits=logits)

    data = [{"input_ids": [10, 2], "label": 0}] * 3 + [{"input_ids": [11, 2], "label": 2}] * 20
    labels = ["supported"] * 3 + ["contradicted"] * 20
    result = finetune.evaluate(FakeModel(), data, labels, entail_index=0, pad_id=1, device="cpu")
    assert result["accuracy"] == pytest.approx(1.0)
    assert result["recall"] == pytest.approx(1.0)
    assert result["false_support"] == pytest.approx(0.0)


def test_balanced_class_weights_follow_inverse_frequency() -> None:
    indices = {"supported": 0, "unsupported": 1, "contradicted": 2}
    labels = ["supported"] * 680 + ["unsupported"] * 108 + ["contradicted"] * 783
    weights = finetune.balanced_class_weights(labels, indices)
    assert weights == pytest.approx([1571 / (3 * 680), 1571 / (3 * 108), 1571 / (3 * 783)])


def test_balanced_class_weights_follow_model_class_order() -> None:
    indices = {"supported": 2, "unsupported": 0, "contradicted": 1}
    labels = ["supported", "unsupported", "unsupported", "contradicted", "contradicted"]
    labels.append("contradicted")
    weights = finetune.balanced_class_weights(labels, indices)
    assert weights == pytest.approx([1.0, 6 / 9, 2.0])


def test_balanced_class_weights_need_every_class() -> None:
    indices = {"supported": 0, "unsupported": 1, "contradicted": 2}
    with pytest.raises(ValueError, match="unsupported"):
        finetune.balanced_class_weights(["supported", "contradicted"], indices)
