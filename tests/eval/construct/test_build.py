"""Generación de Q01 de punta a punta con un corpus inventado (sin datos reales)."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]
import pytest
from eval.construct.cases import Selected
from eval.construct.perturb import CLASSES
from eval.construct.values import atoms, extract, is_absent
from eval.external.leak_check import ExamIndex
from eval.external.registry import ExternalFile
from tests.eval.construct.fixtures import articles, paragraph

from eval.construct import build, perturb
from eval.external import leak_check, registry

TITLES = [f"Villa inventada {number}" for number in range(400)]


def test_buckets_are_stable_disjoint_and_all_used() -> None:
    first = {title: build.bucket_of(title) for title in TITLES}
    assert first == {title: build.bucket_of(title) for title in TITLES}
    assert set(first.values()) == set(build.BUCKETS)
    expected = int(hashlib.sha256(f"{build.BUCKET_SALT}{TITLES[0]}".encode()).hexdigest(), 16)
    assert first[TITLES[0]] == build.BUCKETS[expected % 4]
    assert build.BUCKET_SALT == "ragmur-q-2026-12-12:eswiki-title:"
    assert len({build.group_of(title) for title in TITLES}) == len(TITLES)


def _write_corpus(folder: Path, items: list[tuple[str, list[str]]]) -> list[Path]:
    """Dos ficheros con grupos de 3 filas: los artículos cruzan grupos y ficheros."""
    rows = [
        {"docid": f"{number}#{part}", "title": title, "text": text}
        for number, (title, paragraphs) in enumerate(items)
        for part, text in enumerate(paragraphs)
    ]
    half = len(rows) // 2 + 1
    paths = []
    for name, chunk in (("a.parquet", rows[:half]), ("b.parquet", rows[half:])):
        path = folder / name
        pq.write_table(pa.Table.from_pylist(chunk), path, row_group_size=3)
        paths.append(path)
    return paths


def test_iter_articles_joins_paragraphs_and_skips_reserve_text(tmp_path: Path) -> None:
    items = articles(12)
    stats = build.ScanStats()
    found = list(build.iter_articles(_write_corpus(tmp_path, items), stats))
    assert [title for title, _ in found] == [title for title, _ in items]
    for (title, paragraphs), (_, original) in zip(found, items, strict=True):
        expected = [] if build.bucket_of(title) == "reserve" else original
        assert paragraphs == expected
    assert stats.rows_read == 24


def _small_quotas(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(build, "PER_CLASS", {"practice": 2, "exam": 2})
    monkeypatch.setattr(build, "ABSENT_MARGIN", {"practice": 1, "exam": 1})
    monkeypatch.setattr(build, "TRAIN_POOL_PER_CLASS", 3)


def test_scan_one_case_per_article_and_leak_drop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _small_quotas(monkeypatch)
    items = articles(300)
    practice = [t for t, _ in items if build.bucket_of(t) == "practice"]
    seeded = next(p for t, p in items if t == practice[0])[0]
    index = ExamIndex()
    index.add("practice:memerag-es:0", f"Texto previo. {seeded} Texto posterior.")
    stats = build.ScanStats()
    chosen = build.scan(_write_corpus(tmp_path, items), index, stats)
    assert stats.leak_dropped["practice"] >= 1
    assert "practice:memerag-es/reverse-shingle" in stats.leak_reasons["practice"]
    assert build.group_of(practice[0]) not in {group for group, _ in chosen["practice"]}
    for bucket, cases in chosen.items():
        groups = [group for group, _ in cases]
        assert len(groups) == len(set(groups)), bucket
        in_bucket = {build.group_of(t) for t, _ in items if build.bucket_of(t) == bucket}
        assert set(groups) <= in_bucket, bucket
    assert {selected.kind for _, selected in chosen["train"]} == {"quantity"}


def _selected_rows(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> dict[str, list[tuple[str, Selected]]]:
    _small_quotas(monkeypatch)
    stats = build.ScanStats()
    return build.scan(_write_corpus(tmp_path, articles(300)), ExamIndex(), stats)


def test_train_cap_counts_filler_copies(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    chosen = _selected_rows(monkeypatch, tmp_path)
    monkeypatch.setattr(build, "TRAIN_CAP", 13)
    rows, summary = build.train_rows(chosen["train"])
    assert summary["total_pairs"] == summary["base_rows"] + summary["filler_copies"] <= 13
    per_class = Counter(row["class"] for row in rows)
    assert set(per_class.values()) == {summary["per_class"]} and set(per_class) == set(CLASSES)
    labels = Counter(row["label"] for row in rows)
    assert labels["supported"] == labels["unsupported"]
    assert all(len(row["premises"]) == 1 and row["type"] == "quantity" for row in rows)


def test_fragment_rows_carry_four_fillers_from_the_bucket(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chosen = _selected_rows(monkeypatch, tmp_path)
    rows, _ = build.fragment_rows("practice", chosen["practice"], 2)
    assert rows
    own = {selected.paragraph for _, selected in chosen["practice"]}
    for row in rows:
        assert len(row["premises"]) == 5
        assert row["premises"][0] in own
        assert all(filler not in row["premises"][0] for filler in row["premises"][1:])
        assert {"id", "source", "hypothesis", "label", "group", "type", "class"} <= set(row)
    counts = Counter(f"{row['type']}:{row['class']}" for row in rows)
    assert all(value <= 2 for value in counts.values())
    originals = {group: selected.sentence for group, selected in chosen["practice"]}
    absent_rows = [row for row in rows if row["class"] == "absent"]
    assert absent_rows
    for row in absent_rows:
        before = extract(originals[row["group"]])
        after = extract(row["hypothesis"])
        changed = [new for old, new in zip(before, after, strict=True) if old.key != new.key]
        assert len(changed) == 1
        assert is_absent(changed[0], atoms(*row["premises"])), row["id"]


def test_scan_drops_leaking_articles_in_every_bucket(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _small_quotas(monkeypatch)
    items = articles(300)
    index = ExamIndex()
    seeded: dict[str, str] = {}
    for bucket in ("train", "practice", "exam"):
        title, paragraphs = next(item for item in items if build.bucket_of(item[0]) == bucket)
        seeded[bucket] = build.group_of(title)
        index.add(f"b1-train:inferes:{bucket}", f"Texto previo. {paragraphs[0]} Texto posterior.")
    stats = build.ScanStats()
    chosen = build.scan(_write_corpus(tmp_path, items), index, stats)
    for bucket, group in seeded.items():
        assert stats.leak_dropped[bucket] >= 1, bucket
        assert "b1-train:inferes/reverse-shingle" in stats.leak_reasons[bucket]
        assert group not in {found for found, _ in chosen[bucket]}
    assert stats.outcome["unfilled"] == 0


def test_b1_train_texts_skip_ragtruth(monkeypatch: pytest.MonkeyPatch) -> None:
    def _haystack(_haystack: object) -> Iterator[tuple[str, str]]:
        yield "b1-train:seahorse", "uno"
        yield "b1-train:ragtruth", "dos"
        yield "b1-train:inferes", "tres"

    monkeypatch.setattr(leak_check, "iter_haystack", _haystack)
    assert [source for source, _ in build.b1_train_texts()] == [
        "b1-train:seahorse",
        "b1-train:inferes",
    ]
    assert leak_check.Q_HAYSTACKS[0].label == "b1-train"


def _case(sentence: str, kind: str = "quantity") -> Selected:
    change = perturb.absent(sentence, 0, atoms(sentence), "a")
    assert change is not None
    return Selected(
        unit_id="wiki-x",
        kind=kind,  # type: ignore[arg-type]
        klass="absent",
        paragraph_index=0,
        paragraph=sentence,
        sentence=sentence,
        change=change,
        seed="a",
    )


def test_check_no_years_fails_the_build_on_a_year() -> None:
    build.check_no_years([_case("La villa resistió 70 días de asedio.")])
    with pytest.raises(ValueError, match="1 filas"):
        build.check_no_years([_case("La villa se fundó en 1712 junto al río.", "date")])
    with pytest.raises(ValueError, match="1 filas"):
        build.check_no_years([_case("La villa se fundó en 1712 junto al río.")])


def _register(monkeypatch: pytest.MonkeyPatch, root: Path, files: list[Path]) -> None:
    entries = [
        ExternalFile(
            dataset_id="eswiki-corpus"
            if path.suffix == ".parquet" and "ragquas" not in str(path)
            else "ragquas",
            relative_path=str(path.relative_to(root)),
            language="es",
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            source="fichero inventado para el test",
        )
        for path in files
    ]
    monkeypatch.setattr(registry, "REGISTRY", tuple(entries))
    monkeypatch.setattr(
        build, "ESWIKI_FILES", tuple(e.relative_path for e in entries if e.dataset_id != "ragquas")
    )


def test_build_twice_gives_identical_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _small_quotas(monkeypatch)
    root = tmp_path / "root"
    corpus = root / "eswiki"
    corpus.mkdir(parents=True)
    paths = _write_corpus(corpus, articles(300))
    ragquas = root / build.RAGQUAS_FILE
    ragquas.parent.mkdir(parents=True)
    answer = "Según el censo, la villa tenía 300 vecinos y 12 molinos en total."
    pq.write_table(
        pa.Table.from_pylist(
            [{"answer": answer, "context_1": paragraph(0)[:200] + " 300 vecinos y 12 molinos."}]
        ),
        ragquas,
    )
    _register(monkeypatch, root, [*paths, ragquas])

    def _q2(_root: Path | None = None) -> Iterator[tuple[str, str]]:
        yield "mface-summary", "Un resumen inventado que no está en ningún artículo."

    def _b1() -> Iterator[tuple[str, str]]:
        yield "b1-train:inferes", "Una premisa inventada que no está en ningún artículo."

    monkeypatch.setattr(leak_check, "q2_texts", _q2)
    monkeypatch.setattr(build, "b1_train_texts", _b1)
    first = build.build(tmp_path / "out1", root)
    second = build.build(tmp_path / "out2", root)
    for name in build.OUTPUTS:
        one = (tmp_path / "out1" / name).read_bytes()
        assert one == (tmp_path / "out2" / name).read_bytes()
        assert first["outputs"][name]["sha256"] == hashlib.sha256(one).hexdigest()
    manifest = json.loads((tmp_path / "out1" / "manifest.json").read_text())
    assert manifest["outputs"] == first["outputs"]
    assert first["outputs"] == second["outputs"]
    dumped = json.dumps(first, ensure_ascii=False)
    assert "Ribanova" not in dumped and answer not in dumped


def test_check_no_years_rejects_era_text_even_without_a_year_slot() -> None:
    with pytest.raises(ValueError):
        build.check_no_years([_case("La villa tenía 70 casas en el 752 Ab urbe condita.")])
    with pytest.raises(ValueError):
        build.check_no_years([_case('Hubo 70 casas; su denominación "394" es moderna.')])
