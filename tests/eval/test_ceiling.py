from eval.phase1 import ceiling


def test_position_counts_from_one_and_finds_first_chunk() -> None:
    assert ceiling.position("a", ["b", "a", "a"]) == 2
    assert ceiling.position("z", ["b", "a"]) is None


def test_hit_rate_and_mrr() -> None:
    positions = [1, 5, 12, None]
    assert ceiling.hit_rate(positions, 5) == 50.0
    assert ceiling.hit_rate(positions, 30) == 75.0
    assert abs(ceiling.mrr(positions, 10) - (1 + 0.2) / 4) < 1e-9


def test_figures_split_reranker_ceiling_from_first_stage_gap() -> None:
    rows: list[dict[str, int | None]] = [
        {"rrf": 2, "prod": 1},
        {"rrf": 20, "prod": 9},
        {"rrf": 40, "prod": None},
        {"rrf": None, "prod": None},
    ]
    result = ceiling.figures(rows)
    assert result["reranker_ceiling"] == 25.0
    assert result["first_stage_gap"] == 50.0
