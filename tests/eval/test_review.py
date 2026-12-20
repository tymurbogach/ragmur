import json
from pathlib import Path

import pytest

from eval.phase1 import review


def test_card_escapes_text_and_offers_every_label() -> None:
    case = {
        "id": "q1",
        "question": "¿<b>Quién</b>?",
        "golds": ["Ana"],
        "answer": "Ana [1]",
        "chunks": [{"text": "Ana & Luis"}],
    }
    page = review.card(1, case)
    assert "&lt;b&gt;Quién&lt;/b&gt;" in page and "Ana &amp; Luis" in page
    assert all(f'value="{key}"' in page for key in review.LABELS)


def test_score_counts_only_known_cases_and_labels(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(review, "failures", lambda: [{"id": "a"}, {"id": "b"}, {"id": "c"}])
    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps({"a": "good", "b": "wrong", "x": "good", "c": "??"}))
    out = review.score(labels)
    assert out["marked"] == 2 and out["percent"]["good"] == 50.0
