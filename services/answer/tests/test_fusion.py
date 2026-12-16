"""Disparo y fusión de listas de resultados."""

from __future__ import annotations

import pytest

from ragmur_answer.generation.fusion import DEPTH, Variant, fuse, should_trigger


def _fuse(original: str, rewrites: list[str], variant: Variant) -> str:
    result = fuse(list(original), [list(item) for item in rewrites], variant, key=str)
    return "".join(result)


@pytest.mark.parametrize(
    ("score", "kind", "expected"),
    [
        (None, None, True),
        (-2.0, "reranker", True),
        (0.0, "reranker", False),
        (5.0, "reranker", False),
        (0.01, "rrf", False),
        (-2.0, None, False),
    ],
)
def test_should_trigger(score: float | None, kind: str | None, expected: bool) -> None:
    assert should_trigger(score, kind, threshold=0.0) is expected


@pytest.mark.parametrize("variant", ["v1", "v2", "v3"])
def test_without_rewrite_results_the_original_is_untouched(variant: Variant) -> None:
    assert _fuse("abcde", [], variant) == "abcde"
    assert _fuse("abcde", ["", ""], variant) == "abcde"


def test_v1_promotes_what_several_lists_agree_on() -> None:
    assert _fuse("abcde", ["zab", "zba", "zxy"], "v1")[0] == "z"


def test_v2_gives_the_original_list_double_weight() -> None:
    assert _fuse("ab", ["z"], "v2") == "abz"
    assert _fuse("ab", ["z"], "v1") == "azb"


def test_v3_keeps_the_first_three_and_fills_two_from_the_rewrites() -> None:
    assert _fuse("abcde", ["zay", "zyb"], "v3")[:5] == "abczy"


def test_v3_completes_with_the_original_when_rewrites_add_nothing_new() -> None:
    assert _fuse("abcde", ["abc"], "v3") == "abcde"


def test_v3_with_an_empty_original_returns_the_rewrites() -> None:
    assert _fuse("", ["xy"], "v3") == "xy"


@pytest.mark.parametrize("variant", ["v1", "v2", "v3"])
def test_results_are_unique_and_capped(variant: Variant) -> None:
    result = _fuse("abcdefghijkl", ["mnopqrstuv", "aamnb"], variant)
    assert len(result) == DEPTH
    assert len(set(result)) == len(result)


def test_only_the_first_ten_of_each_list_count() -> None:
    assert "z" not in _fuse("a", ["bcdefghijkz"], "v1")


def test_ties_prefer_the_original_rank_and_then_the_key() -> None:
    assert _fuse("b", ["a"], "v1") == "ba"
    assert _fuse("", ["b", "a"], "v1") == "ab"
