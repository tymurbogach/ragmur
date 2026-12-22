from __future__ import annotations

from typing import Any

from eval.phase1 import reader_exact


def change(
    gained: int, lost: int, p: float, before: float = 50.0, after: float = 50.0
) -> dict[str, Any]:
    return {
        "gained": gained,
        "lost": lost,
        "p": p,
        "before_percent": before,
        "after_percent": after,
    }


def test_exact_arm_adds_only_rule_six() -> None:
    fresh = reader_exact.system_prompt("fresh")
    exact = reader_exact.system_prompt("exact")
    assert exact == fresh + reader_exact.RULE_EXACT
    assert "(6)" not in fresh


def test_harmed_needs_significance_and_the_wrong_direction() -> None:
    assert reader_exact.harmed(change(5, 30, 0.001), worse_when_up=False)
    assert not reader_exact.harmed(change(5, 9, 0.4), worse_when_up=False)
    assert not reader_exact.harmed(change(30, 5, 0.001), worse_when_up=False)
    # En las trampas, más trampas contestadas es peor.
    assert reader_exact.harmed(change(30, 5, 0.001), worse_when_up=True)


def model_entry(es: tuple[float, float], en: tuple[float, float], *, harm: bool = False) -> Any:
    def sel(pair: tuple[float, float]) -> dict[str, Any]:
        return {"correct": change(0, 0, 1.0, *pair), "harm": harm}

    trap = {"harm": False}
    return {
        "es:sel": sel(es),
        "en:sel": sel(en),
        "es:trap": trap,
        "en:trap": trap,
        "fit": True,
        "sel_pooled": change(40, 10, 0.0001),
    }


def test_verdict_passes_only_with_mean_gain_and_no_harm() -> None:
    good = {"a": model_entry((56, 58), (72, 73)), "b": model_entry((57, 58), (70, 71))}
    assert reader_exact.verdict(good)["passes"]
    small = {"a": model_entry((56, 56.5), (72, 72)), "b": model_entry((57, 57), (70, 70.5))}
    assert not reader_exact.verdict(small)["passes"]
    hurt = {"a": model_entry((56, 60), (72, 74), harm=True), "b": model_entry((57, 60), (70, 72))}
    assert not reader_exact.verdict(hurt)["passes"]
    partial = {"a": model_entry((56, 58), (72, 73))}
    partial["a"].pop("en:trap")
    assert not reader_exact.verdict(partial)["complete"]
