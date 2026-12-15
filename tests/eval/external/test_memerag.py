import hashlib
import json
from pathlib import Path

import pytest

from eval.external import memerag


def _write_rows(directory: Path) -> str:
    """Filas sintéticas: 12 preguntas, con 0 a 3 frases sin respaldo cada una."""
    lines = []
    for question in range(12):
        for number in range(3):
            label = "not_supported" if number < question % 4 else "supported"
            lines.append(
                json.dumps(
                    {
                        "id": f"q{question}#{number}",
                        "group": f"q{question}",
                        "premises": ["texto"],
                        "hypothesis": "frase",
                        "label": label,
                        "source": "memerag",
                    }
                )
            )
    path = directory / memerag.MEMERAG_ES[0]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_split_is_disjoint_balanced_and_stable(tmp_path: Path) -> None:
    sha256 = _write_rows(tmp_path)
    rows = memerag.read_rows(tmp_path / memerag.MEMERAG_ES[0], sha256)
    described = memerag.describe(rows)
    a, b = described["A"], described["B"]

    assert not set(a["query_ids"]) & set(b["query_ids"])
    assert len(a["query_ids"]) + len(b["query_ids"]) == 12
    assert abs(a["not_supported"] - b["not_supported"]) <= 1
    assert abs(a["questions"] - b["questions"]) <= 1
    assert memerag.describe(list(reversed(rows))) == described


def test_exam_half_needs_explicit_permission(tmp_path: Path) -> None:
    sha256 = _write_rows(tmp_path)
    split = tmp_path / "split.json"
    rows = memerag.read_rows(tmp_path / memerag.MEMERAG_ES[0], sha256)
    split.write_text(json.dumps(memerag.describe(rows)), encoding="utf-8")

    with pytest.raises(memerag.SealedExamError):
        memerag.load_half("B", rows_dir=tmp_path, split_path=split, sha256=sha256)

    a = memerag.load_half("A", rows_dir=tmp_path, split_path=split, sha256=sha256)
    b = memerag.load_half("B", allow_exam=True, rows_dir=tmp_path, split_path=split, sha256=sha256)
    assert len(a) + len(b) == len(rows)


def test_changed_file_is_rejected(tmp_path: Path) -> None:
    sha256 = _write_rows(tmp_path)
    path = tmp_path / memerag.MEMERAG_ES[0]
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    with pytest.raises(memerag.DataError, match="hash mismatch"):
        memerag.read_rows(path, sha256)


def test_committed_split_has_disjoint_halves() -> None:
    stored = json.loads(memerag.SPLIT_PATH.read_text(encoding="utf-8"))
    a, b = stored["A"], stored["B"]

    assert not set(a["query_ids"]) & set(b["query_ids"])
    assert len(a["query_ids"]) + len(b["query_ids"]) == 250
    assert a["sentences"] + b["sentences"] == 555
    assert a["not_supported"] + b["not_supported"] == 185
