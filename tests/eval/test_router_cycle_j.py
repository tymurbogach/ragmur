"""Ciclo J: métricas, reglas de decisión, aislamiento y elección del umbral."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from eval.external.messirve import Query, SealedExamError, load_split
from eval.phase1.router_common import count_foreign, docid_of
from eval.phase1.router_metrics import Outcome
from eval.phase1.search_ext_data import DECOY_MARKER

from eval.phase1 import router_exam, router_metrics


def test_article_hit_accepts_another_paragraph_of_the_same_article() -> None:
    assert router_metrics.article_hit(["9#0", "7#4"], "7#1")
    assert not router_metrics.paragraph_hit(["9#0", "7#4"], "7#1")


def test_hits_count_only_the_first_five_chunks() -> None:
    ranked = ["1#0", "2#0", "3#0", "4#0", "5#0", "7#1"]
    assert not router_metrics.article_hit(ranked, "7#1")
    assert router_metrics.paragraph_hit(ranked, "7#1", k=10)


def test_article_id_is_not_matched_by_prefix() -> None:
    assert not router_metrics.article_hit(["77#1"], "7#1")


@pytest.mark.parametrize(
    ("rescued", "broken", "expected"), [(0, 0, 1.0), (5, 0, 1 / 32), (1, 1, 0.75), (0, 3, 1.0)]
)
def test_mcnemar_is_the_exact_one_sided_probability(
    rescued: int, broken: int, expected: float
) -> None:
    assert router_metrics.mcnemar_one_sided(rescued, broken) == pytest.approx(expected)


def _outcomes(n: int, rescued: int, broken: int, paragraph_lost: int = 0) -> list[Outcome]:
    result = [Outcome(False, True, False, False)] * rescued
    result += [Outcome(True, False, False, False)] * broken
    result += [Outcome(True, True, True, False)] * paragraph_lost
    return result + [Outcome(True, True, True, True)] * (n - len(result))


def test_compare_passes_with_a_clear_gain() -> None:
    summary = router_metrics.compare(_outcomes(1000, rescued=60, broken=10))
    assert summary["gain"] == pytest.approx(0.05)
    assert all(summary["passes"].values())


def test_compare_fails_below_three_points() -> None:
    summary = router_metrics.compare(_outcomes(1000, rescued=39, broken=10))
    assert not summary["passes"]["gain"]


def test_compare_fails_when_the_paragraph_guard_drops() -> None:
    summary = router_metrics.compare(_outcomes(1000, rescued=60, broken=10, paragraph_lost=20))
    assert not summary["passes"]["paragraph"]


def test_pass_probability_is_high_for_a_large_effect_and_zero_without_effect() -> None:
    assert router_metrics.pass_probability(_outcomes(1500, 120, 10), replicas=300) > 0.95
    assert router_metrics.pass_probability(_outcomes(1500, 20, 20), replicas=300) == 0.0


def _payload(filename: str, owner: str, text: str = "texto") -> dict[str, Any]:
    return {"filename": filename, "owner_id": owner, "text": text}


@pytest.mark.parametrize(
    ("payload", "space", "foreign"),
    [
        (_payload("7#1", "o1"), "main", 0),
        (_payload("7#1", "o2"), "main", 1),
        (_payload("decoy:7#1", "o1"), "main", 1),
        (_payload("7#1", "o1", DECOY_MARKER), "main", 1),
        (_payload("decoy:7#1", "o1"), "tenant_b", 0),
        (_payload("7#1", "o1"), "tenant_b", 1),
        (_payload("decoy:7#1", "o2"), "owner_o2", 0),
        (_payload("7#1", "o1"), "owner_o2", 1),
    ],
)
def test_foreign_points(payload: dict[str, Any], space: str, foreign: int) -> None:
    assert count_foreign([payload], space) == foreign


def test_docid_of_strips_the_decoy_prefix() -> None:
    assert docid_of("decoy:7#1") == "7#1"


def test_the_exam_split_is_sealed_by_default() -> None:
    with pytest.raises(SealedExamError):
        load_split("exam")


def _hits(score: float, docids: list[str]) -> list[dict[str, Any]]:
    return [
        {"chunk_id": f"{docid}", "docid": docid, "score": score, "score_type": "reranker"}
        for docid in docids
    ]


def test_choose_picks_the_threshold_that_rescues_without_breaking() -> None:
    queries = [Query(id=f"q{n}", query="x", docid="7#1") for n in range(10)]
    base: dict[str, dict[str, Any]] = {}
    rewrites: dict[str, dict[str, Any]] = {}
    for n, query in enumerate(queries):
        weak = n < 2
        found = [] if weak else ["7#1"]
        fillers = [f"{100 + i}#0" for i in range(5 - len(found))]
        score = -5.0 + n if weak else 1.0 + n
        base[query.id] = {"a": {"results": _hits(score, found + fillers)}}
        better = ["7#1"] if weak else [f"{200 + i}#0" for i in range(10)]
        rewrites[query.id] = {"lists": [_hits(0.0, better)] * 3}
    chosen = router_exam.choose(queries, base, dict.fromkeys(router_exam.MODELS, rewrites))
    assert chosen["gain"] == pytest.approx(0.2)
    assert chosen["trigger_rate"] == pytest.approx(0.2)
    assert chosen["model"] == "qwen3.5:4b"


def test_triggers_reads_the_top_score() -> None:
    assert router_exam.triggers([], 0.0)
    assert router_exam.triggers(_hits(-1.0, ["1#0"]), 0.0)
    assert not router_exam.triggers(_hits(1.0, ["1#0"]), 0.0)


def test_thresholds_fall_between_observed_scores() -> None:
    assert router_exam.thresholds([3.0, 1.0, 1.0, 2.0]) == [1.5, 2.5]


def test_only_the_loader_and_the_exam_runner_open_the_messirve_exam() -> None:
    root = Path(__file__).resolve().parents[2]
    users = {
        path.relative_to(root).as_posix()
        for folder in ("eval", "training", "services", "scripts")
        for path in (root / folder).rglob("*.py")
        if "tests" not in path.parts
        and "messirve" in (text := path.read_text(encoding="utf-8"))
        and "allow_exam=" in text
    }
    assert users == {"eval/external/messirve.py", "eval/phase1/router_exam.py"}
