import pytest
from eval.phase1.writer_g import (
    ARMS,
    DOUBT_EN,
    PROMPT_G3A,
    doubtful,
    paired,
    summary,
    unwarned_trap,
)


def row(kind: str, **values: object) -> dict[str, object]:
    base: dict[str, object] = {
        "kind": kind,
        "answered": True,
        "correct": False,
        "lenient": False,
        "gold_sent": True,
        "warned": False,
        "seconds": 1.0,
    }
    return base | values


def test_prompt_g3a_changes_only_rule_three() -> None:
    from ragmur_answer.generation.prompt import SYSTEM_PROMPT

    assert PROMPT_G3A != SYSTEM_PROMPT
    assert PROMPT_G3A.split("(3)")[0] == SYSTEM_PROMPT.split("(3)")[0]
    assert PROMPT_G3A.split("(4)")[1] == SYSTEM_PROMPT.split("(4)")[1]
    assert ARMS["prompt"].prompt == PROMPT_G3A and ARMS["base"].prompt is None


def test_paired_counts_only_shared_cases() -> None:
    before = {"a": {"correct": True}, "b": {"correct": False}, "c": {"correct": False}}
    after = {"a": {"correct": False}, "b": {"correct": True}, "d": {"correct": True}}
    result = paired(before, after, "correct")
    assert (result["n"], result["gained"], result["lost"]) == (2, 1, 1)


def test_trap_summary_counts_unwarned_answers_and_false_alarms() -> None:
    rows = {
        "t1": row("trap"),
        "t2": row("trap", warned=True),
        "t3": row("trap", answered=False),
        "g1": row("answerable", correct=True, warned=True),
        "g2": row("answerable", correct=True),
        "g3": row("answerable", gold_sent=False, correct=True),
    }
    out = summary(rows, "trap")
    assert out["traps_unwarned_percent"] == 33.3
    assert out["answerable"] == 2 and out["false_alarm_percent"] == 50.0
    assert unwarned_trap(rows) == {
        "t1": {"flag": True},
        "t2": {"flag": False},
        "t3": {"flag": False},
    }


def test_selection_summary() -> None:
    rows = {"a": row("mlqa", correct=True, lenient=True), "b": row("mlqa", answered=False)}
    out = summary(rows, "sel")
    assert (out["strict_percent"], out["lenient_percent"], out["answered_percent"]) == (
        50.0,
        50.0,
        50.0,
    )


def test_final_sets_are_scored_like_selection() -> None:
    rows = {"a": row("mlqa", correct=True, lenient=True), "b": row("mlqa")}
    assert summary(rows, "final")["strict_percent"] == 50.0
    assert summary(rows, "reserve")["lenient_percent"] == 50.0


ENGLISH = {
    "id": "q",
    "question": "When was the bridge over the river finished?",
    "chunks": [{"text": "The bridge over the river was finished in 1905 by the city."}],
}


def test_doubt_warns_only_answered_english_cases_over_the_threshold() -> None:
    answered, abstained = {"abstained": False}, {"abstained": True}
    assert doubtful(ENGLISH, answered, {"q": DOUBT_EN}, True)
    assert not doubtful(ENGLISH, answered, {"q": DOUBT_EN - 0.01}, True)
    assert not doubtful(ENGLISH, answered, {"q": None}, True)
    assert not doubtful(ENGLISH, abstained, {}, True)
    assert not doubtful(ENGLISH, answered, {}, False)
    spanish = {**ENGLISH, "question": "¿Cuándo se terminó el puente sobre el río?"}
    spanish["chunks"] = [{"text": "El puente sobre el río se terminó en 1905 por la ciudad."}]
    assert not doubtful(spanish, answered, {"q": 0.99}, True)


def test_doubt_fails_when_a_check_is_missing() -> None:
    with pytest.raises(SystemExit):
        doubtful(ENGLISH, {"abstained": False}, {}, True)
