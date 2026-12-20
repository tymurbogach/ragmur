import numpy as np

from eval.phase1 import answerability


def test_words_fold_accents_and_drop_short_words() -> None:
    assert answerability.words("¿Cuándo nació Simón en 1783?") == {
        "cuando",
        "nacio",
        "simon",
        "1783",
    }


def test_features_follow_the_plan_order() -> None:
    chunks = [
        {"score": 2.0, "text": "Simón Bolívar nació en Caracas"},
        {"score": 0.5, "text": "Bolívar nació en 1783"},
    ]
    best, gap, mean, cover_first, cover_max = answerability.features(
        "¿Cuándo nació Bolívar en 1783?", chunks
    )
    assert (best, gap, mean) == (2.0, 1.5, 1.25)
    assert cover_first == 0.5
    assert cover_max == 0.75


def test_label_uses_the_answer_key_only_to_pick_the_population() -> None:
    trap = {"kind": "trap", "golds": [], "chunks": []}
    good = {"kind": "mlqa", "golds": ["Caracas"], "chunks": [{"text": "nació en Caracas"}]}
    lost = {"kind": "mlqa", "golds": ["Lima"], "chunks": [{"text": "nació en Caracas"}]}
    judged = {"kind": "answerable", "golds": [], "chunks": [{"label": 1}]}
    assert answerability.label(trap, "es") == 1
    assert answerability.label(good, "es") == 0
    assert answerability.label(lost, "es") is None
    assert answerability.label(judged, "es") == 0


def test_fit_logistic_separates_a_simple_case() -> None:
    x = np.asarray([[0.0], [0.2], [0.4], [1.6], [1.8], [2.0]])
    y = np.asarray([1, 1, 1, 0, 0, 0], dtype=float)
    mean, scale, weights = answerability.fit_logistic(x, y)
    model = {"mean": mean.tolist(), "scale": scale.tolist(), "weights": weights.tolist()}
    assert answerability.probability(model, [0.1]) > 0.9
    assert answerability.probability(model, [1.9]) < 0.1
