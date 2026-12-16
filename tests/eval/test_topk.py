"""Funciones puras de la medición de 5 contra 10 fragmentos."""

from __future__ import annotations

from itertools import pairwise
from typing import Any

import pytest

from eval.phase1 import topk


def question(number: int = 1, gold: str = "1987") -> topk.Question:
    return topk.Question(f"q{number}", "¿En qué año?", gold, "sqac:gold")


def hit(docid: str, text: str) -> topk.Hit:
    return topk.Hit(f"c-{docid}-{text}", docid, text)


def test_read_split_links_each_question_to_its_paragraph() -> None:
    payload = {
        "data": [
            {
                "title": "Título",
                "paragraphs": [
                    {
                        "context": "Nació en 1987.",
                        "qas": [{"id": "a", "question": "¿Año?", "answers": [{"text": "1987"}]}],
                    }
                ],
            }
        ]
    }
    questions, passages = topk.read_split(payload)
    assert questions[0].docid == topk.context_docid("Nació en 1987.")
    assert passages[questions[0].docid] == ("Título", "Nació en 1987.")


def test_gold_rank_needs_the_gold_paragraph_and_the_answer() -> None:
    hits = [hit("other", "en 1987"), hit("sqac:gold", "sin fecha"), hit("sqac:gold", "en 1987.")]
    assert topk.gold_rank(question(), hits) == 3
    assert topk.gold_rank(question(), hits[:2]) is None


def test_without_gold_drops_the_paragraph_and_any_copy_of_the_answer() -> None:
    hits = [hit("sqac:gold", "sin fecha"), hit("other", "en 1987"), hit("clean", "en 2004")]
    assert topk.without_gold(question(), hits) == [hits[2]]


def test_missing_sample_requires_ten_clean_chunks() -> None:
    full = [hit(f"d{i}", "nada") for i in range(10)]
    hits = {"q1": full, "q2": full[:9]}
    assert [q.id for q in topk.missing_sample([question(1), question(2)], hits)] == ["q1"]


def test_schedule_runs_each_case_once_per_arm_without_adjacent_repeats() -> None:
    questions = [question(i) for i in range(120)]
    calls = topk.schedule(questions, questions[:60])
    keys = [(kind, q.id, arm) for kind, q, arm in calls]
    assert len(keys) == len(set(keys)) == 2 * (120 + 60)
    assert all(a[1].id != b[1].id for a, b in pairwise(calls[:100]))


@pytest.mark.parametrize(
    ("gained", "lost", "expected"), [(0, 0, 1.0), (5, 5, 1.0), (10, 0, 2 / 1024)]
)
def test_mcnemar(gained: int, lost: int, expected: float) -> None:
    assert topk.mcnemar_p(gained, lost) == pytest.approx(expected)


def rows(
    kind: str, arm: int, correct: int, abstained: int, n: int, seconds: float
) -> list[dict[str, Any]]:
    return [
        {
            "kind": kind,
            "id": str(i),
            "arm": arm,
            "correct": i < correct,
            "abstained": i >= n - abstained,
            "gold_rank": 1 if kind == "answerable" else None,
            "seconds": seconds,
            "prompt_tokens": 100,
        }
        for i in range(n)
    ]


def test_gate_passes_with_a_clear_gain_and_no_extra_false_answers() -> None:
    records = (
        rows("answerable", 5, 60, 10, 100, 1.0)
        + rows("answerable", 10, 72, 10, 100, 1.4)
        + rows("missing", 5, 0, 90, 100, 1.0)
        + rows("missing", 10, 0, 89, 100, 1.4)
    )
    summary = topk.summarize(records)
    assert summary["answerable"]["gained"] == 12
    assert summary["gate"]["passed"]


def test_gate_fails_when_ten_chunks_invent_more_answers() -> None:
    records = (
        rows("answerable", 5, 60, 10, 100, 1.0)
        + rows("answerable", 10, 72, 10, 100, 1.4)
        + rows("missing", 5, 0, 90, 100, 1.0)
        + rows("missing", 10, 0, 80, 100, 1.4)
    )
    gate = topk.summarize(records)["gate"]
    assert not gate["passed"]
    assert not gate["checks"]["false_answers"]
