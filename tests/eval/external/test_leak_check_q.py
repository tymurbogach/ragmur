"""Tests de la pasada anti-fuga 1 del ciclo Q con textos inventados.

Lo visto (entrenamiento y práctica) se inyecta a mano: ningún test lee
`training/.data` ni un examen real.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from eval.external.esxnli import EsxnliPair
from eval.external.leak_check import ExamIndex, Haystack
from eval.external.mface import MfacePair

from eval.external import leak_check
from training import prepare_y

LONG_EXAM = (
    "El ayuntamiento inventado de Villaficticia aprobó ayer un presupuesto récord "
    "para reparar los puentes del río imaginario, según fuentes municipales que "
    "pidieron no ser citadas, y la obra empezará en primavera si no llueve demasiado."
)
LONG_CLEAN = (
    "La cooperativa agrícola de un valle que no existe vendió toda su cosecha de "
    "almendras en una semana, algo que sus socios no recordaban desde hacía décadas."
)
SHORT_EXAM = "El gato inventado duerme en casa."
UNRELATED = (
    "Un texto de relleno sin relación con nada del examen, escrito solo para que el "
    "artículo visto tenga varias frases distintas y no se parezca a ninguna fila."
)


def test_shingles_follow_prepare_y() -> None:
    letters = prepare_y._letters(LONG_EXAM)
    shingles = leak_check.sampled_shingles(letters)
    assert {len(shingle) for shingle in shingles} == {prepare_y.SHINGLE} == {80}
    assert prepare_y.SHINGLE_HITS == 3
    assert len(shingles) >= prepare_y.SHINGLE_HITS


def test_long_text_is_caught_by_shingles_inside_a_bigger_text() -> None:
    index = ExamIndex()
    index.add("long", LONG_EXAM)
    index.add("clean", LONG_CLEAN)
    index.scan("train", f"{UNRELATED} {LONG_EXAM.upper()} {UNRELATED}")
    assert index.matches() == {"long": {"train/shingle"}}


def test_short_text_is_caught_by_exact_hash_of_a_sentence() -> None:
    index = ExamIndex()
    index.add("short", SHORT_EXAM)
    index.add("clean", "Una frase corta limpia.")
    index.scan("practice", f"{UNRELATED} ¡El gato inventado duerme en casa! {UNRELATED}")
    assert index.matches() == {"short": {"practice/exact"}}


def test_short_text_inside_a_sentence_is_not_an_exact_match() -> None:
    index = ExamIndex()
    index.add("short", SHORT_EXAM)
    index.scan("train", f"Dicen que el gato inventado duerme en casa siempre. {UNRELATED}")
    assert index.matches() == {}


def test_text_of_exactly_eighty_letters_can_still_match() -> None:
    text = "a" * 40 + " " + "b" * 40  # 80 letras: una sola teja muestreada.
    assert len(prepare_y._letters(text)) == 80
    index = ExamIndex()
    index.add("edge", text)
    index.scan("train", f"xx {text} yy")
    assert index.matches() == {"edge": {"train/shingle"}}


def test_hits_split_over_sources_count_as_multiple() -> None:
    letters = prepare_y._letters(LONG_EXAM)
    shingles = sorted(leak_check.sampled_shingles(letters), key=letters.index)
    index = ExamIndex()
    index.add("long", LONG_EXAM)
    index.scan("a", " ".join(shingles[:2]))
    index.scan("b", " ".join(shingles[2:3]))
    assert index.matches() == {"long": {"multiple/shingle"}}


def _mface(pair_id: str, doc_id: str, article: str, summary: str) -> MfacePair:
    return MfacePair(
        pair_id=pair_id,
        doc_id=doc_id,
        article=article,
        summary=summary,
        systems=("human",),
        row_ids=(pair_id,),
        label="supported",
        unanimous=True,
    )


def _esxnli(pair_id: str, prompt: str, premise: str, hypothesis: str) -> EsxnliPair:
    return EsxnliPair(
        pair_id=pair_id,
        prompt_id=prompt,
        premise=premise,
        hypothesis=hypothesis,
        gold_label="neutral",
        label="unsupported",
        genre="economy",
        half="A",
    )


def test_filter_exams_drops_seeded_overlaps_and_keeps_clean_rows() -> None:
    mface_pairs = [
        _mface("m1", "d1", LONG_EXAM, "Resumen limpio inventado uno."),
        _mface("m2", "d1", LONG_EXAM, "Resumen limpio inventado dos."),
        _mface("m3", "d2", LONG_CLEAN, "Resumen limpio inventado tres."),
        _mface("m4", "d3", UNRELATED + " otra vez", "Resumen limpio inventado cuatro."),
    ]
    es_pairs = [
        _esxnli("e1", "p1", "Premisa limpia inventada.", SHORT_EXAM),
        _esxnli("e2", "p1", "Premisa limpia inventada.", "Hipótesis limpia inventada."),
    ]
    seen = [
        ("b1-train:seahorse", f"Algo previo. {LONG_EXAM}"),
        ("practice:inferes-confirmation", f"Otra cosa. {SHORT_EXAM}"),
    ]
    mface_kept, es_kept, summary = leak_check.filter_exams(
        mface_pairs, es_pairs, seen, extra_docs=frozenset({"d3"})
    )
    # El artículo d1 coincide: caen sus dos pares. d3 sale por SEAHORSE test.
    assert [pair.pair_id for pair in mface_kept] == ["m3"]
    assert summary["mface"]["dropped_pairs_by_reason"] == {
        "b1-train:seahorse/shingle": 2,
        "seahorse-test/shingle": 1,
    }
    assert [pair.pair_id for pair in es_kept] == ["e2"]
    assert summary["esxnli_a"]["dropped_pairs_by_reason"] == {
        "practice:inferes-confirmation/exact": 1
    }
    assert summary["texts_scanned"] == {
        "b1-train:seahorse": 1,
        "practice:inferes-confirmation": 1,
    }
    dumped = json.dumps(summary, ensure_ascii=False)
    for text in (LONG_EXAM, SHORT_EXAM, LONG_CLEAN):
        assert text not in dumped


def test_check_seahorse_test_matches_articles_by_text() -> None:
    found = leak_check.check_seahorse_test(
        {"d1": LONG_EXAM, "d2": LONG_CLEAN}, [f"{LONG_EXAM}\n\nMás texto."]
    )
    assert found == {"d1"}


def _jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def test_iter_haystack_checks_manifest_and_deduplicates(tmp_path: Path) -> None:
    rows: list[dict[str, object]] = [
        {"id": "r1", "source": "seahorse", "premises": [LONG_EXAM], "hypothesis": SHORT_EXAM},
        {"id": "r2", "source": "seahorse", "premises": [LONG_EXAM], "hypothesis": "Otra."},
        {"id": "r3", "source": "inferes", "premises": [LONG_CLEAN], "hypothesis": "Una."},
    ]
    data = tmp_path / "train.jsonl"
    _jsonl(data, rows)
    ids_sha = hashlib.sha256("\n".join(sorted(["r1", "r2", "r3"])).encode()).hexdigest()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"parts": {"train": {"ids_sha256": ids_sha}}}))
    haystack = Haystack("b1-train", data, manifest, "train", by_source=True)
    texts = list(leak_check.iter_haystack(haystack))
    assert [source for source, _ in texts].count("b1-train:seahorse") == 3
    assert [source for source, _ in texts].count("b1-train:inferes") == 2

    manifest.write_text(json.dumps({"parts": {"train": {"ids_sha256": "0" * 64}}}))
    with pytest.raises(ValueError, match="no coincide"):
        list(leak_check.iter_haystack(haystack))
