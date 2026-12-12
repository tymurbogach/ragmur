"""Tests del cargador de mFACE-es con un CSV inventado (ningún dato real)."""

from __future__ import annotations

import csv
from hashlib import sha256
from pathlib import Path

import pyarrow.csv as pa_csv  # type: ignore[import-untyped]
import pytest
from eval.external.registry import ExternalFile, RegistryError

from eval.external import mface, registry

HEADER = [
    "id",
    "doc_id",
    "lang",
    "split",
    "input",
    "summary",
    "system",
    "q1_min",
    "q1_avg",
    "q1_max",
    "q2_min",
    "q2_avg",
    "q2_max",
    "q3_min",
    "q3_avg",
    "q3_max",
    "rouge1",
    "rouge2",
    "rougeL",
    "rougeLsum",
    "e2e_nli_logprob",
    "e2e_nli_score",
]
ARTICLE = "Artículo inventado número uno.\nSegunda línea del artículo inventado."
OTHER = "Otro artículo inventado, del documento que también está en SEAHORSE test."


def _row(
    row_id: int,
    doc_id: str,
    summary: str,
    q2: tuple[float, float, float],
    *,
    lang: str = "spanish",
    system: str = "sys",
    article: str = ARTICLE,
    nli: float = 0.5,
) -> dict[str, str]:
    """Una fila con todas las columnas; `nli` y `rouge` llevan valores trampa."""
    values = dict.fromkeys(HEADER, "0")
    values |= {
        "id": str(row_id),
        "doc_id": doc_id,
        "lang": lang,
        "split": "test",
        "input": article,
        "summary": summary,
        "system": system,
        "q2_min": str(q2[0]),
        "q2_avg": str(q2[1]),
        "q2_max": str(q2[2]),
        "e2e_nli_score": str(nli),
        "e2e_nli_logprob": str(nli),
        "rouge1": "0.99",
    }
    return values


ROWS = [
    # Apoyada y unánime; la puntuación NLI trampa diría lo contrario.
    _row(1, "1", "Resumen uno.", (1, 1, 1), system="human", nli=0.0),
    # Duplicado de la fila 1 (solo cambian los espacios): se une.
    _row(2, "1", "Resumen  uno. ", (0, 2 / 3, 1), system="m1"),
    _row(3, "1", "Resumen empate.", (0, 0.5, 1), system="m2"),
    _row(4, "1", "Resumen tres.", (0, 1 / 3, 1), system="m3", nli=1.0),
    _row(5, "1", "Resumen cuatro.", (0, 0, 0), system="m4"),
    # Duplicado con mayorías contrarias: conflicto, fuera.
    _row(6, "1", "Resumen conflicto.", (1, 1, 1), system="m5"),
    _row(7, "1", "Resumen conflicto.", (0, 0, 0), system="m6"),
    # Artículo de SEAHORSE test: fuera.
    _row(8, "3214", "Resumen excluido.", (1, 1, 1), article=OTHER),
    # Otro idioma: se ignora.
    _row(9, "2", "Summary in English.", (1, 1, 1), lang="english"),
]


def _write_csv(path: Path, rows: list[dict[str, str]]) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=HEADER)
        writer.writeheader()
        writer.writerows(rows)
    return path.read_bytes()


def test_columns_never_include_model_scores() -> None:
    assert not any(c.startswith(("e2e_nli", "rouge")) for c in mface.COLUMNS)


def test_row_label_majority_and_tie() -> None:
    assert mface.row_label(1.0) == "supported"
    assert mface.row_label(2 / 3) == "supported"
    assert mface.row_label(1 / 3) == "unsupported"
    assert mface.row_label(0.0) == "unsupported"
    assert mface.row_label(0.5) == "tie"
    assert mface.row_label(0.5000000001) == "tie"


def test_iter_rows_reads_spanish_only_with_multiline_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "m.csv"
    _write_csv(path, ROWS)
    read: list[list[str]] = []
    real_open = pa_csv.open_csv

    def _spy(*args: object, **kwargs: object) -> object:
        options = kwargs["convert_options"]
        read.append(list(options.include_columns))  # type: ignore[attr-defined]
        return real_open(*args, **kwargs)

    monkeypatch.setattr(pa_csv, "open_csv", _spy)
    rows = list(mface.iter_rows(path))
    assert [row.row_id for row in rows] == [str(n) for n in range(1, 9)]
    assert rows[0].article == ARTICLE
    # Solo se convierten las columnas de la lista cerrada: ninguna puntuación de modelo.
    assert read == [list(mface.COLUMNS)]
    assert not any(column.startswith(("e2e_nli", "rouge")) for column in read[0])


def test_build_pairs_labels_merges_and_drops(tmp_path: Path) -> None:
    path = tmp_path / "m.csv"
    _write_csv(path, ROWS)
    pairs, counts = mface.build_pairs(mface.iter_rows(path))

    assert counts.stages["rows"] == {"supported": 4, "tie": 1, "unsupported": 3, "total": 8}
    assert counts.duplicate_rows_merged == 2
    assert counts.stages["pairs"] == {
        "conflict": 1,
        "supported": 2,
        "tie": 1,
        "unsupported": 2,
        "total": 6,
    }
    assert counts.stages["without_ties_and_conflicts"]["total"] == 4
    assert counts.stages["without_seahorse_test_docs"] == {
        "supported": 1,
        "unsupported": 2,
        "total": 3,
    }
    assert counts.articles == {"all": 2, "excluded_seahorse_test": 1, "kept": 1}

    by_id = {pair.pair_id: pair for pair in pairs}
    merged = by_id["mface-es-1"]
    # La etiqueta sale de q2, no de la puntuación NLI trampa.
    assert merged.label == "supported"
    assert merged.row_ids == ("1", "2")
    assert merged.systems == ("human", "m1")
    assert merged.unanimous is False  # La fila 2 no fue unánime.
    assert by_id["mface-es-4"].label == "unsupported"
    assert by_id["mface-es-4"].unanimous is False
    assert by_id["mface-es-5"].unanimous is True
    assert all(pair.doc_id != "3214" for pair in pairs)


def test_load_pairs_checks_the_pinned_hash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    content = _write_csv(tmp_path / mface.RELATIVE_PATH, ROWS)
    entry = ExternalFile(
        dataset_id="mface",
        relative_path=mface.RELATIVE_PATH,
        language="multi",
        sha256=sha256(content).hexdigest(),
        source="fichero inventado para el test",
    )
    monkeypatch.setattr(registry, "REGISTRY", (entry,))
    pairs, _ = mface._load_pairs(tmp_path)
    assert len(pairs) == 3
    assert set(mface.load_articles(tmp_path)) == {"1", "3214"}

    (tmp_path / mface.RELATIVE_PATH).write_bytes(content + b"\n")
    with pytest.raises(RegistryError, match="hash mismatch"):
        mface._load_pairs(tmp_path)
