"""Señales de duda: aciertos, fallos y puerta."""

from __future__ import annotations

from typing import Any

from eval import doubt_signals


def row(half: str, kind: str, outcome: str, **extra: Any) -> dict[str, Any]:
    return {"half": half, "kind": kind, "outcome": outcome, **extra}


def test_split_counts_judged_wrong_answers_and_invented_answers_as_failures() -> None:
    rows = [
        row("tune", "answerable", "right"),
        row("tune", "answerable", "right_uncited"),
        row("tune", "answerable", "wrong"),
        row("tune", "answerable", "wrong", judge="correct"),
        row("tune", "answerable", "abstained"),
        row("tune", "absent", "answered"),
        row("tune", "absent", "abstained"),
        row("tune", "answerable", "error"),
        row("check", "answerable", "wrong"),
    ]
    right, wrong = doubt_signals.split(rows, "tune")
    assert len(right) == 2
    assert [item["kind"] for item in wrong] == ["answerable", "absent"]


def test_signals_read_flags_claims_and_scores() -> None:
    found = doubt_signals.signals([0.5, 0.6, 0.95])
    weak: dict[str, Any] = {"weak_evidence": True, "doubtful": None, "top_score": 0.9}
    claim = {"weak_evidence": False, "verdicts": {"supported": 1, "unsupported": 1}}
    low = {"top_score": 0.55, "doubtful": False}
    assert found["page"](weak) and not found["page"](claim)
    assert found["bad_claim"](claim) and found["page_or_bad_claim"](claim)
    assert found["score<0.6"](low) and not found["score<0.5"](low)
    assert found["score<0.5_or_doubtful"]({"top_score": None, "doubtful": True})
    assert not found["score<0.95"]({"top_score": None})


def test_choose_needs_more_warned_failures_and_few_warned_successes() -> None:
    def case(half: str, right: bool, score: float, page: bool) -> dict[str, Any]:
        outcome = "right" if right else "wrong"
        return row(half, "answerable", outcome, answered=True, top_score=score, weak_evidence=page)

    rows = []
    for half in ("tune", "check"):
        rows += [case(half, True, 0.99, False) for _ in range(20)]
        rows += [case(half, False, 0.40, index == 0) for index in range(5)]
    report = doubt_signals.choose(rows)
    assert report["tune"]["page"]["warned_when_wrong"]["successes"] == 1
    assert report["winner"] is not None
    assert report["tune"][report["winner"]]["warned_when_wrong"]["successes"] == 5
    assert report["confirmed"] is True


def test_cuts_come_from_tune_scores_only() -> None:
    rows = [
        row("tune", "answerable", "right", answered=True, top_score=float(score))
        for score in range(-5, 5)
    ]
    rows.append(row("check", "answerable", "right", answered=True, top_score=99.0))
    rows.append(row("tune", "answerable", "abstained", answered=False, top_score=50.0))
    cuts = doubt_signals.cuts_from(rows)
    assert cuts == [float(score) for score in range(-4, 5)]
    assert doubt_signals.cuts_from([]) == []


def test_choose_rejects_signals_that_warn_on_too_many_successes() -> None:
    rows = [row("tune", "answerable", "right", answered=True, top_score=0.4) for _ in range(10)]
    rows += [row("tune", "answerable", "wrong", answered=True, top_score=0.4) for _ in range(2)]
    report = doubt_signals.choose(rows)
    assert all(not name.startswith("score<") for name in report["passing_in_tune"])
