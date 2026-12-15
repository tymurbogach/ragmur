"""Estadística del ciclo H con datos inventados."""

import math
from itertools import product

import pytest
from training.stats_h import (
    Outcome,
    cohen_kappa,
    compare,
    pass_probability,
    signflip_pvalue,
    wilson,
)


def _brute(differences: list[int]) -> float:
    sizes = [abs(d) for d in differences if d]
    totals = [
        sum(s * d for s, d in zip(signs, sizes, strict=True))
        for signs in product((1, -1), repeat=len(sizes))
    ]
    return sum(total >= sum(differences) for total in totals) / len(totals)


@pytest.mark.parametrize(
    "differences",
    [[1, 1, 1, 1, 1], [3, -1, 2, 0, 1], [-2, -2], [0, 0], [], [4, 1, -1, 1, 2, 1]],
)
def test_signflip_matches_every_combination_of_signs(differences: list[int]) -> None:
    assert signflip_pvalue(differences) == pytest.approx(_brute(differences))


def test_five_questions_in_favour_reach_the_level() -> None:
    assert signflip_pvalue([1] * 5) == pytest.approx(1 / 32)


def _outcomes(questions: int, *, better: int, lost: int) -> list[Outcome]:
    """Una frase respaldada y otra sin respaldo por pregunta."""
    rows = []
    for index in range(questions):
        group = f"q{index:03d}"
        rows.append(Outcome(group, True, base=True, candidate=index >= lost))
        rows.append(Outcome(group, False, base=index < better, candidate=False))
    return rows


def test_a_clear_gain_without_losing_recall_passes() -> None:
    result = compare(_outcomes(100, better=30, lost=0))
    assert (result.positives, result.negatives) == (100, 100)
    assert (result.base_fs, result.fs) == (0.3, 0.0)
    assert result.recall == 1.0 and result.passes


def test_losing_recall_blocks_the_gain() -> None:
    result = compare(_outcomes(100, better=30, lost=12))
    assert result.recall_diff_lower < -0.05 and not result.passes


def test_no_gain_does_not_pass() -> None:
    result = compare(_outcomes(100, better=0, lost=0))
    assert result.p_value == 1.0 and not result.passes


def test_pass_probability_separates_strong_and_null_candidates() -> None:
    options = {"questions": 100, "draws": 100, "inner": 200}
    assert pass_probability(_outcomes(100, better=30, lost=0), **options) > 0.99
    assert pass_probability(_outcomes(100, better=0, lost=0), **options) == 0.0


def test_wilson_stays_inside_the_unit_interval() -> None:
    low, high = wilson(0, 20)
    assert low == pytest.approx(0.0) and 0 < high < 0.2
    assert all(math.isnan(value) for value in wilson(0, 0))


def test_kappa_is_one_on_full_agreement_and_zero_by_chance() -> None:
    same = [Outcome(f"q{i}", True, base=i % 2 == 0, candidate=i % 2 == 0) for i in range(20)]
    assert cohen_kappa(same)[0] == pytest.approx(1.0)
    independent = [Outcome(f"q{i}", True, base=i % 2 == 0, candidate=i % 4 < 2) for i in range(40)]
    assert cohen_kappa(independent)[0] == pytest.approx(0.0)
