from eval.phase1 import fresh_traps


def _ids_of_each_kind() -> tuple[str, str]:
    trap = next(f"q{n}" for n in range(100) if fresh_traps.kind_of(f"q{n}") == "trap")
    other = next(f"q{n}" for n in range(100) if fresh_traps.kind_of(f"q{n}") == "answerable")
    return trap, other


def test_build_keeps_only_judged_negatives_for_traps() -> None:
    trap, other = _ids_of_each_kind()
    corpus = {f"d{n}": {"title": "t", "text": f"texto {n}"} for n in range(5)}
    qrels = [f"{q} Q0 d{n} {int(n == 0)}" for q in (trap, other) for n in range(5)]
    topics = [f"{trap}\t¿Uno?", f"{other}\t¿Dos?"]
    cases = {case["id"]: case for case in fresh_traps.build(topics, qrels, corpus, set())}
    assert [p["label"] for p in cases[trap]["passages"]] == [0, 0, 0, 0]
    assert cases[trap]["kind"] == "trap"
    assert len(cases[other]["passages"]) == 5
    assert cases[other]["kind"] == "answerable"


def test_build_skips_blocked_questions_and_few_negatives() -> None:
    trap, other = _ids_of_each_kind()
    corpus = {f"d{n}": {"title": "t", "text": "x"} for n in range(3)}
    qrels = [f"{trap} Q0 d{n} {int(n < 2)}" for n in range(3)]
    qrels += [f"{other} Q0 d{n} 0" for n in range(3)]
    topics = [f"{trap}\t¿Pocas?", f"{other}\t¿Vista  antes?"]
    assert fresh_traps.build(topics, qrels, corpus, {"¿vista antes?"}) == []
