"""Reglas de elección y de examen del detector, sin modelos."""

from eval.external.memerag import Sentence

from eval.phase1 import detector


def rows(bad: int, good: int) -> list[Sentence]:
    out = [Sentence(f"b{i}", "q", ("p",), "h", "not_supported") for i in range(bad)]
    return out + [Sentence(f"g{i}", "q", ("p",), "h", "supported") for i in range(good)]


def test_the_prompt_without_question_is_the_summary_template() -> None:
    prompt = detector.build_prompt("es", ["uno", "dos"], None)
    assert prompt == "Resume el siguiente texto:\npasaje 1: uno\npasaje 2: dos\nSalida: "


def test_the_prompt_with_question_counts_the_passages() -> None:
    prompt = detector.build_prompt("en", ["one", "two"], "Why?")
    assert "Why?" in prompt and "following 2 passages" in prompt


def test_spanish_selection_minimises_false_support_within_the_recall_budget() -> None:
    sample = rows(bad=10, good=10)
    base = {row.id: True for row in sample}
    scores = {row.id: (0.9 if row.label == "not_supported" else 0.1) for row in sample}
    result = detector.best_setting("es", sample, base, {"d": scores})
    assert result["best"]["fs"] == 0
    assert result["best"]["recall"] == 100
    assert result["read_exam"]


def test_english_selection_never_raises_false_support() -> None:
    sample = rows(bad=10, good=10)
    base = {row.id: False for row in sample}
    scores = {row.id: 0.5 for row in sample}
    result = detector.best_setting("en", sample, base, {"d": scores})
    assert result["best"]["fs"] == 0
    assert not result["read_exam"]


def test_spanish_exam_needs_the_drop_and_the_p_value() -> None:
    sample = rows(bad=40, good=40)
    base = {row.id: True for row in sample}
    after = {**base, **{f"b{i}": False for i in range(12)}}
    assert detector.exam_verdict("es", sample, base, after)["passes"]
    small = {**base, **{f"b{i}": False for i in range(2)}}
    assert not detector.exam_verdict("es", sample, base, small)["passes"]


def test_english_exam_fails_if_false_support_grows() -> None:
    sample = rows(bad=40, good=40)
    base = {row.id: False for row in sample}
    after = {row.id: True for row in sample}
    assert not detector.exam_verdict("en", sample, base, after)["passes"]


def test_double_key_never_turns_a_sentence_green() -> None:
    base = {"a": False, "b": True}
    assert detector.decide("double", 0.5, {"a": 0.0, "b": 0.0}, base) == base
