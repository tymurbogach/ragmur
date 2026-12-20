import pytest

from ragmur.core.config import Settings
from training import answerable_model


def test_auc_counts_ties_as_half() -> None:
    assert answerable_model.auc([0.1, 0.4, 0.35, 0.8], [0, 0, 1, 1]) == pytest.approx(0.75)
    assert answerable_model.auc([0.5, 0.5], [0, 1]) == pytest.approx(0.5)
    assert answerable_model.auc([0.9, 0.1], [1, 0]) == pytest.approx(1.0)


def test_auc_needs_both_labels() -> None:
    with pytest.raises(ValueError):
        answerable_model.auc([0.1, 0.2], [1, 1])


def test_base_is_the_production_reranker() -> None:
    settings = Settings.model_fields
    assert settings["reranker_model"].default == answerable_model.BASE
    assert settings["reranker_revision"].default == answerable_model.BASE_REVISION
