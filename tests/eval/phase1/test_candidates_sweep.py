"""C01: decisión sobre candidatos del reordenador."""

from eval.phase1 import candidates_sweep as c


def _case(split: str, half: str) -> dict[str, object]:
    return {"split": split, "half": half, "relevant_ids": ["d1"]}


def test_case_scores_counts_first_relevant_and_dedups() -> None:
    scores = c.case_scores(["x", "x", "d1", "y"], {"d1"})
    assert scores == {"hit1": 0.0, "hit5": 1.0, "rr10": 0.5}
    assert c.case_scores(["a"], {"d1"}) == {"hit1": 0.0, "hit5": 0.0, "rr10": 0.0}


def test_keeps_30_unless_confirmation_gains() -> None:
    cases = {f"q{i}": _case("dev", "selection" if i % 2 else "confirmation") for i in range(40)}
    # 50 acierta más en selección, pero en confirmación no gana nada.
    rows = []
    for i in range(40):
        selection = i % 2 == 1
        rows.append(
            {
                "id": f"q{i}",
                "rerank": ["d1"] if i % 4 != 1 else ["z"],
                "rerank_c50": ["d1"] if selection else ["z"],
                "rerank_c100": ["z"],
            }
        )
    # confirmación: 30 acierta siempre y 50 nunca.
    result = c.decide(rows, cases)
    assert result["decision"] == 30


def test_adopts_more_candidates_when_both_halves_gain() -> None:
    cases = {f"q{i}": _case("dev", "selection" if i % 2 else "confirmation") for i in range(40)}
    rows = [
        {
            "id": f"q{i}",
            "rerank": ["z", "d1"] if i % 4 < 2 else ["z"],
            "rerank_c50": ["d1"],
            "rerank_c100": ["z"],
        }
        for i in range(40)
    ]
    assert c.decide(rows, cases)["decision"] == 50
