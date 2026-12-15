"""Resumen del acuerdo entre `core` y el LLM, con respuestas inventadas."""

from typing import Any

from eval.verifier_agreement import language, summarise


def _body(*pairs: tuple[str | None, str], abstained: bool = False) -> dict[str, Any]:
    claims = [
        {"text": f"Frase {index}.", "verdict": llm, "nli_verdict": nli}
        for index, (llm, nli) in enumerate(pairs)
    ]
    return {
        "abstained": abstained,
        "answer": " ".join(f"Frase {index}." for index in range(len(claims))),
        "verification": {"claims": claims} if claims else None,
        "timings_ms": {"verification": 100.0},
    }


def test_weak_counts_as_not_supported_and_unjudged_sentences_are_left_out() -> None:
    result = summarise(
        [
            ("q1", "es", _body(("supported", "weak"), ("unsupported", "contradicted"))),
            ("q2", "en", _body(("supported", "supported"), (None, "supported"))),
            ("q3", "en", _body(abstained=True)),
        ]
    )
    assert (result["questions"], result["abstained"], result["unjudged"]) == (3, 1, 1)
    assert result["not_located"] == 0
    assert result["all"]["sentences"] == 3
    assert (result["all"]["only_llm"], result["all"]["neither"]) == (1, 1)
    assert result["es"]["sentences"] == 2 and result["en"]["sentences"] == 1


def test_a_sentence_that_is_not_in_the_answer_is_reported() -> None:
    body = _body(("supported", "supported"))
    body["answer"] = "Otro texto."
    assert summarise([("q1", "es", body)])["not_located"] == 1


def test_language_by_spanish_marks() -> None:
    assert language("¿Cuál es el plazo?") == "es"
    assert language("Who was the Norse leader?") == "en"
