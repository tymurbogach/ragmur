"""Tests del cargador de esXNLI-es con un TSV inventado (ningún dato real)."""

from __future__ import annotations

import hashlib
from hashlib import sha256
from pathlib import Path

import pytest
from eval.external.esxnli import SealedReserveError
from eval.external.registry import ExternalFile

from eval.external import esxnli, registry

HEADER = [
    "language",
    "gold_label",
    "sentence1_binary_parse",
    "sentence2_binary_parse",
    "sentence1_parse",
    "sentence2_parse",
    "sentence1",
    "sentence2",
    "promptID",
    "pairID",
    "genre",
    "label1",
    "label2",
    "label3",
    "label4",
    "label5",
    "sentence1_tokenized",
    "sentence2_tokenized",
    "match",
]
GOLDS = ("entailment", "neutral", "contradiction")
PROMPTS = [str(100 + n) for n in range(24)]


def _line(lang: str, gold: str, premise: str, hypothesis: str, prompt: str, pair: str) -> str:
    values = dict.fromkeys(HEADER, "")
    values |= {
        "language": lang,
        "gold_label": gold,
        "sentence1": premise,
        "sentence2": hypothesis,
        "promptID": prompt,
        "pairID": pair,
        "genre": "newspaper" if int(prompt) % 2 else "economy",
        "label1": gold,
        "label2": "-",
    }
    return "\t".join(values[name] for name in HEADER)


def _write(root: Path) -> bytes:
    lines = ["\t".join(HEADER)]
    for prompt in PROMPTS:
        # Una comilla suelta: con las comillas de CSV activas se comería el tabulador.
        premise = f'Premisa inventada "{prompt} sobre un tema'
        for number, gold in enumerate(GOLDS):
            pair = f"{prompt}{number}"
            lines.append(_line("es", gold, premise, f"Hipótesis {gold}.", prompt, pair))
            lines.append(_line("en", gold, "Made-up premise", "Made-up hypothesis", prompt, "x"))
    path = root / esxnli.RELATIVE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path.read_bytes()


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    content = _write(tmp_path)
    entry = ExternalFile(
        dataset_id="esxnli",
        relative_path=esxnli.RELATIVE_PATH,
        language="es",
        sha256=sha256(content).hexdigest(),
        source="fichero inventado para el test",
    )
    monkeypatch.setattr(registry, "REGISTRY", (entry,))
    return tmp_path


def test_half_salt_is_pinned() -> None:
    # Cambiar la sal cambia las mitades: la B dejaría de estar sellada.
    assert esxnli.HALF_SALT == "ragmur-q-2026-12-12:esxnli:"


def test_half_is_a_salted_sha256_of_the_prompt() -> None:
    for prompt in PROMPTS:
        digest = hashlib.sha256(f"{esxnli.HALF_SALT}{prompt}".encode()).hexdigest()
        expected = "A" if int(digest, 16) % 2 == 0 else "B"
        assert esxnli.half_of_prompt(prompt) == expected
        assert esxnli.half_of_prompt(prompt) == esxnli.half_of_prompt(prompt)


def test_exam_pairs_map_labels_and_keep_fields(root: Path) -> None:
    pairs = esxnli._exam_pairs(root)
    assert pairs
    assert {pair.half for pair in pairs} == {"A"}
    for pair in pairs:
        assert pair.label == ("supported" if pair.gold_label == "entailment" else "unsupported")
        assert pair.premise.startswith('Premisa inventada "')
        assert pair.genre in {"newspaper", "economy"}
        assert pair.pair_id.startswith("esxnli-es-")


def test_halves_are_disjoint_by_prompt_and_keep_prompts_whole(root: Path) -> None:
    half_a = esxnli._exam_pairs(root)
    half_b = esxnli.reserve_pairs(root, allow_reserve=True)
    prompts_a = {pair.prompt_id for pair in half_a}
    prompts_b = {pair.prompt_id for pair in half_b}
    assert prompts_a and prompts_b
    assert not prompts_a & prompts_b
    assert prompts_a | prompts_b == set(PROMPTS)
    # Las tres hipótesis de una premisa van juntas.
    assert len(half_a) == 3 * len(prompts_a)
    assert len(half_b) == 3 * len(prompts_b)


def test_half_b_is_guarded(root: Path) -> None:
    with pytest.raises(SealedReserveError):
        esxnli.reserve_pairs(root)


def test_counts_by_half_and_class(root: Path) -> None:
    counts = esxnli.counts(root)
    prompts_a = len({pair.prompt_id for pair in esxnli._exam_pairs(root)})
    assert counts["A"]["prompts"] == prompts_a
    assert counts["A"]["entailment"] == counts["A"]["neutral"] == prompts_a
    assert counts["A"]["unsupported"] == 2 * prompts_a
    assert counts["A"]["total"] + counts["B"]["total"] == 3 * len(PROMPTS)
    assert all(isinstance(value, int) for half in counts.values() for value in half.values())
