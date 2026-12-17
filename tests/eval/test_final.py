"""Funciones puras del marcador antes/después."""

import pytest

from eval.phase1 import final


def test_read_mlqa_keeps_every_human_answer_and_links_the_paragraph() -> None:
    payload = {
        "data": [
            {
                "title": "T",
                "paragraphs": [
                    {
                        "context": "Born in 1987.",
                        "qas": [
                            {"id": "a", "question": "When?", "answers": [{"text": "1987"}]},
                            {"id": "b", "question": "Empty?", "answers": [{"text": " "}]},
                        ],
                    }
                ],
            }
        ]
    }
    questions, passages = final.read_mlqa(payload)
    assert [q["id"] for q in questions] == ["a"]
    assert questions[0]["golds"] == ["1987"]
    assert passages[questions[0]["docid"]] == ("T", "Born in 1987.")


def test_sample_does_not_depend_on_file_order() -> None:
    questions = [{"id": str(i)} for i in range(50)]
    assert final.sample(questions, 10) == final.sample(questions[::-1], 10)
    assert len(final.sample(questions, 10)) == 10


def test_pairs_rejects_an_unknown_set() -> None:
    assert final.pairs(["es:mlqa", "en:test"]) == [("es", "mlqa"), ("en", "test")]
    with pytest.raises(SystemExit):
        final.pairs(["fr:mlqa"])


def test_cited_indexes_are_zero_based_and_bounded() -> None:
    assert final.cited_indexes("Sí [2] y también [9].", 5) == [1]
    assert final.cited_indexes(None, 5) == []
