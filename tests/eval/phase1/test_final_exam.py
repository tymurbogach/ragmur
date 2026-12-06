"""Pruebas de las funciones puras del examen final U03 (sin datos reales)."""

from eval.phase1.final_exam import ExamPair, judge, rate, summarize


def _rows(spec: dict[tuple[str, str], int]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for (expected, verdict), count in spec.items():
        rows.extend({"expected": expected, "verdict": verdict} for _ in range(count))
    return rows


def test_rate_reports_wilson_interval() -> None:
    result = rate(5, 120)
    assert result["rate"] == 5 / 120
    low, high = result["wilson_95"]
    assert 0 < low < result["rate"] < high < 0.10


def test_rate_with_no_trials_has_no_rate() -> None:
    assert rate(0, 0)["rate"] is None


def test_judge_pass_needs_point_targets() -> None:
    assert judge(rate(5, 120), rate(40, 80)) == "PASS"


def test_judge_compatible_when_sample_cannot_exclude_target() -> None:
    assert judge(rate(7, 120), rate(40, 80)) == "COMPATIBLE"
    assert judge(rate(4, 120), rate(38, 80)) == "COMPATIBLE"


def test_judge_fails_on_clear_miss() -> None:
    assert judge(rate(20, 120), rate(40, 80)) == "FAIL"
    assert judge(rate(2, 120), rate(10, 80)) == "FAIL"


def test_judge_fails_without_data() -> None:
    assert judge(rate(0, 0), rate(1, 2)) == "FAIL"


def test_summarize_counts_each_cell() -> None:
    rows = _rows(
        {
            ("supported", "supported"): 6,
            ("supported", "weak"): 2,
            ("unsupported", "supported"): 1,
            ("unsupported", "weak"): 1,
            ("unsupported", "unsupported"): 6,
            ("contradicted", "contradicted"): 5,
            ("contradicted", "unsupported"): 3,
        }
    )
    summary = summarize(rows)
    assert summary["counts"] == {"supported": 8, "unsupported": 8, "contradicted": 8}
    assert summary["false_support"]["numerator"] == 1
    assert summary["false_support"]["denominator"] == 16
    assert summary["supported_recall"]["rate"] == 0.75
    assert summary["contradiction_recall"]["numerator"] == 5
    assert summary["negatives_supported_or_weak"]["numerator"] == 2


def test_exam_pair_is_immutable() -> None:
    pair = ExamPair(id="a", premise="p", hypothesis="h", label="supported")
    try:
        pair.id = "b"  # type: ignore[misc]
    except AttributeError:
        return
    raise AssertionError("ExamPair must be frozen")
