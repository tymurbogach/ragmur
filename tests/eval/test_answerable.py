from collections import Counter
from typing import Any

import pytest

from eval.phase1 import answerable, fresh_traps
from ragmur.core.config import Settings


def test_folds_keep_their_share_and_ignore_the_trap_parity() -> None:
    ids = [f"q{n}" for n in range(6000)]
    folds = Counter(answerable.fold_of(q) for q in ids)
    assert folds["train"] / len(ids) == pytest.approx(0.50, abs=0.03)
    assert folds["validation"] / len(ids) == pytest.approx(0.15, abs=0.03)
    assert folds["exam"] / len(ids) == pytest.approx(0.35, abs=0.03)
    for fold in folds:
        kinds = [fresh_traps.kind_of(q) for q in ids if answerable.fold_of(q) == fold]
        assert kinds.count("trap") / len(kinds) == pytest.approx(0.5, abs=0.05)


def test_pairs_keep_single_chunk_passages_of_the_fold_only() -> None:
    query = next(f"q{n}" for n in range(100) if answerable.fold_of(f"q{n}") == "train")
    other = next(f"q{n}" for n in range(100) if answerable.fold_of(f"q{n}") == "exam")
    corpus = {
        "short-yes": {"title": "T", "text": "corto"},
        "short-no": {"title": "T", "text": "otro"},
        "long-yes": {"title": "T", "text": "largo"},
        "long-no": {"title": "T", "text": "largo"},
    }
    labels = {
        query: [("short-yes", 1), ("short-no", 0), ("long-yes", 1), ("long-no", 0)],
        other: [("short-yes", 1)],
    }

    def pieces(title: str, text: str) -> list[str]:
        return [f"{title}\n\n{text}"] if text != "largo" else ["a", "b"]

    found = answerable.pairs({query: "¿Q?", other: "¿O?"}, labels, corpus, "train", pieces)
    assert [(row["id"], row["label"]) for row in found] == [
        (f"{query}#short-yes", 1),
        (f"{query}#short-no", 0),
    ]
    assert found[0]["text"] == "T\n\ncorto"
    assert found[0]["docid"] == "short-yes"


def test_questions_skip_blocked_text_and_judged_reads_labels() -> None:
    asked = answerable.questions(["q1\t¿Una?", "q2\t¿Vista  antes?"], {"¿vista antes?"})
    assert asked == {"q1": "¿Una?"}
    assert answerable.judged(["q1 Q0 d1 1", "q1 Q0 d2 0"]) == {"q1": [("d1", 1), ("d2", 0)]}


def test_chunking_matches_production_settings() -> None:
    settings = Settings.model_fields
    assert settings["chunk_size"].default == answerable.CHUNK_SIZE
    assert settings["chunk_overlap"].default == answerable.CHUNK_OVERLAP
    assert answerable.chunks_of("Título", "Texto corto.") == ["Título\n\nTexto corto."]
    assert len(answerable.chunks_of("Título", "palabra " * 300)) > 1


def test_wins_needs_margin_direction_and_significance() -> None:
    def result(before: float, after: float, gained: int, lost: int, p: float) -> dict[str, Any]:
        part = {"before_percent": before, "after_percent": after, "gained": gained, "lost": lost}
        return {"traps_warned": {**part, "p": p}}

    assert answerable.wins(result(30.0, 36.0, 30, 10, 0.01))
    assert not answerable.wins(result(30.0, 34.0, 30, 18, 0.01))
    assert not answerable.wins(result(30.0, 36.0, 30, 10, 0.2))


def _cases(model_trap: float) -> dict[str, tuple[list[float], int]]:
    good = {f"g{n}": ([2.0, 2.0 + n / 100], 0) for n in range(100)}
    traps = {f"t{n}": ([1.0, model_trap], 1) for n in range(100)}
    return good | traps


def test_verdict_passes_a_signal_that_warns_more_traps_at_the_same_alarm() -> None:
    data = _cases(model_trap=-1.0)
    result = answerable.verdict(data, data, threshold=0.0)
    assert result["cases"] == {"traps": 100, "good": 100}
    assert result["gates"] == {"same_false_alarm": True, "frozen": True, "mlqa_false_alarm": True}
    assert result["passed"]


def test_verdict_fails_a_signal_that_only_copies_the_cut() -> None:
    good = {f"g{n}": ([n / 50, n / 50], 0) for n in range(100)}
    traps = {f"t{n}": ([n / 100, n / 100], 1) for n in range(100)}
    data = good | traps
    result = answerable.verdict(data, data, threshold=0.75)
    assert result["same_false_alarm"]["traps_warned"]["gained"] <= 1
    assert not result["gates"]["same_false_alarm"]
    assert not result["passed"]
