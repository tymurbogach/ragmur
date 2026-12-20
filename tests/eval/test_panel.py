from eval.phase1.panel import contract, read_new, read_old, warning


def row(**values: object) -> dict[str, object]:
    base: dict[str, object] = {
        "kind": "mlqa",
        "answered": True,
        "correct": True,
        "lenient": True,
        "gold_sent": True,
        "cited": True,
        "cited_relevant": False,
        "wrong_language": False,
        "leak": False,
        "truncated": False,
        "max_score": 3.0,
        "seconds": 1.0,
    }
    return base | values


def test_old_reading_loses_grouped_citations_and_new_reading_keeps_them() -> None:
    assert read_old("Es 1905 [1, 2].") == ("Es 1905 [1, 2].", [])
    assert read_new("Es 1905 [1, 2].", 5, detect_refusals=False) == ("Es 1905 [1, 2].", [1, 2])


def test_new_reading_abstains_on_variants_the_old_one_answered() -> None:
    assert read_old("NO INFO")[0] == "NO INFO"
    assert read_new("NO INFO", 5, detect_refusals=False) == (None, [])
    assert read_new("No se menciona.", 5, detect_refusals=True) == (None, [])


def test_contract_counts_only_given_answers() -> None:
    rows = {
        "a": row(),
        "b": row(cited=False, wrong_language=True),
        "c": row(answered=False, cited=False, leak=True),
    }
    out = contract(rows)
    assert out["answered"] == 2 and out["cited_percent"] == 50.0
    assert out["wrong_language_percent"] == 50.0 and out["leaks"] == 1


def test_warning_counts_cut_and_doubt_separately() -> None:
    rows = {
        "t1": row(kind="trap", max_score=0.1),
        "t2": row(kind="trap"),
        "g1": row(kind="answerable"),
        "g2": row(kind="answerable", max_score=0.1),
    }
    cut_only = warning(rows, 1.0)
    assert cut_only["traps_unwarned_percent"] == 50.0
    assert cut_only["false_alarm_percent"] == 50.0
    with_doubt = warning(rows, 1.0, {"t2": 0.9, "g1": 0.2}, 0.8)
    assert with_doubt["traps_unwarned_percent"] == 0.0
    assert with_doubt["false_alarm_percent"] == 50.0


def test_only_answers_cut_below_the_production_limit_are_redone() -> None:
    from eval.phase1.panel import MAX_TOKENS, cut_short

    assert cut_short({"max_tokens": 512, "completion_tokens": 512})
    assert not cut_short({"max_tokens": 512, "completion_tokens": 40})
    assert not cut_short({"max_tokens": MAX_TOKENS, "completion_tokens": MAX_TOKENS})


def test_wider_cases_keep_the_same_selection_questions() -> None:
    import pytest
    from eval.phase1.panel import CANDIDATES, cases

    from eval.phase1 import writer_g

    if not writer_g.hits_path("es", "sel", CANDIDATES).is_file():
        pytest.skip("datos locales de MLQA no descargados")

    five = [case["id"] for case in cases("es", "sel")]
    eight = [case["id"] for case in cases("es", "sel", 8)]
    assert five == eight
