"""Análisis E01: AUC, umbrales por FS y corte por mitades."""

import math

from eval.phase1.nli_en_select import Item

from eval.phase1 import nli_en_compute, nli_en_select


def test_auc_perfect_and_tied() -> None:
    assert nli_en_select.auc([(True, 0.9), (False, 0.1)]) == 1.0
    assert nli_en_select.auc([(True, 0.5), (False, 0.5)]) == 0.5
    assert math.isnan(nli_en_select.auc([(True, 0.9)]))


def test_threshold_for_fs_caps_false_support() -> None:
    scores = [(False, i / 100) for i in range(100)] + [(True, 0.95)] * 10
    threshold = nli_en_select.threshold_for_fs(scores, 0.05)
    result = nli_en_select.rates(scores, threshold)
    assert result["fs"] <= 0.05
    assert result["recall"] == 1.0


def test_subset_splits_dev_and_test_without_mixing() -> None:
    items = {
        "a": Item("a", True, "s", "selection", False),
        "b": Item("b", False, "s", "confirmation", False),
        "c": Item("c", True, "s", "selection", True),
    }
    scores = {"a": 0.9, "b": 0.2, "c": 0.8}
    assert nli_en_select.subset(items, scores, test=False, half="selection") == [(True, 0.9)]
    assert nli_en_select.subset(items, scores, test=True) == [(True, 0.8)]


def test_split_chunks_respects_limit_and_never_empty() -> None:
    sentences = ["a b c", "d e", "f g h i", "j"]
    chunks = list(nli_en_compute.split_chunks(sentences, 5, lambda text: len(text.split())))
    assert chunks == ["a b c d e", "f g h i j"]
    assert all(chunks)


def test_document_chunks_cover_all_text() -> None:
    document = "First sentence here. Second one follows.\nNew line starts. Last."
    chunks = nli_en_compute.document_chunks(document, 6, lambda text: len(text.split()))
    assert "".join(chunks).replace(" ", "")
    assert "Last." in chunks[-1]
