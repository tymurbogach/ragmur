"""Ayudas puras del examen en vivo de `/v1/verify`."""

from eval.phase1 import verify_live


def test_single_claim_accepts_one_sentence_only() -> None:
    assert verify_live.single_claim("The deadline is 48 hours.")
    assert not verify_live.single_claim("The deadline is 48 hours. It cannot change.")
    assert not verify_live.single_claim("   ")


def test_sample_is_deterministic_and_filters_multi_sentence_claims() -> None:
    rows = [
        {"id": str(i), "claim": f"Claim number {i} is here." if i % 2 else "One. Two.", "x": i}
        for i in range(40)
    ]
    first, counts = verify_live.sample(rows, 5)
    second, _ = verify_live.sample(rows, 5)
    assert first == second
    assert counts == {"candidatos": 40, "de_una_frase": 20, "muestra": 5}
    assert all(r["claim"].startswith("Claim") for r in first)


def test_summarize_counts_rates_and_errors() -> None:
    payload = {
        "lang": "en",
        "counts": {},
        "elapsed_s": 1.0,
        "rows": [
            {"id": "a", "supported": False, "verdict": "supported"},
            {"id": "b", "supported": False, "verdict": "unsupported"},
            {"id": "c", "supported": True, "verdict": "supported"},
            {"id": "d", "supported": True, "verdict": "weak"},
            {"id": "e", "supported": True, "error": "search 200"},
        ],
    }
    summary = verify_live.summarize(payload)
    assert summary["fs"] == 0.5 and summary["recall"] == 0.5
    assert summary["errors"] == {"search": 1} and summary["answered"] == 4
