"""Datos del ciclo H (verificador LLM): MEMERAG-es en dos mitades y dos referencias en inglés.

Una fila es una frase de una respuesta escrita por una IA, con los fragmentos que la
acompañaban y la etiqueta de un experto. Las filas salen de `training/.data/m/`, que
son exactamente las que ya puntuó B1. Así el LLM y el NLI reciben la misma entrada.
La huella SHA-256 de cada fichero está fijada aquí y en `training/PLAN.md`.

MEMERAG-es se parte por pregunta (`query_id`) en dos mitades. La mitad A es práctica.
La mitad B es el examen y solo se entrega si se pide con `allow_exam=True`
(`DECISIONS.md` §3.71).

`python -m eval.external.memerag` comprueba las huellas y el reparto guardado en
`memerag_split.json`. Con `--write` lo regenera. Solo imprime recuentos y huellas:
nunca texto de filas.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal, TypedDict

REPO = Path(__file__).resolve().parents[2]
ROWS_DIR = REPO / "training" / ".data" / "m"
SPLIT_PATH = Path(__file__).with_name("memerag_split.json")
EN_SPLIT_PATH = Path(__file__).with_name("memerag_en_split.json")
SEED = "20261215"

Half = Literal["A", "B"]
Label = Literal["supported", "not_supported"]
Reference = Literal["memerag_en", "ragtruth"]

# Fichero y SHA-256 medido el 2026-12-15.
MEMERAG_ES: tuple[str, str] = (
    "exam_memerag_es.jsonl",
    "e255aba36aad04b08dd62265c0666004702bd9ad02c4d641ba14c46069aa2f53",
)
REFERENCES: dict[Reference, tuple[str, str]] = {
    "memerag_en": (
        "exam_memerag_en.jsonl",
        "1dca0bc228c3e570d525adf298109f9e02236ca05f4fd9f6d593652e3982b1fb",
    ),
    "ragtruth": (
        "exam_ragtruth.jsonl",
        "17060a347056d84e41a1e12aa007d4cbdd2a060fb003d1af34fe6a3f1dbd20b5",
    ),
}


class HalfInfo(TypedDict):
    """Recuentos, huella e ids de una mitad."""

    questions: int
    sentences: int
    not_supported: int
    sha256: str
    query_ids: list[str]


class SealedExamError(Exception):
    """Se pidió la mitad de examen sin permiso explícito."""


class DataError(Exception):
    """Falta un fichero, su huella no coincide o el reparto guardado no cuadra."""


@dataclass(frozen=True)
class Sentence:
    """Una frase etiquetada. `label` reduce todo lo no respaldado a `not_supported`."""

    id: str
    query_id: str
    premises: tuple[str, ...]
    hypothesis: str
    label: Label


def read_rows(path: Path, sha256: str) -> list[Sentence]:
    """Lee un fichero de filas y comprueba que su huella empieza por `sha256`."""
    if not path.is_file():
        raise DataError(f"missing: {path.name} (se genera con training/prepare_x.py)")
    content = path.read_bytes()
    actual = hashlib.sha256(content).hexdigest()
    if not actual.startswith(sha256):
        raise DataError(f"hash mismatch: {path.name} (expected {sha256}, got {actual})")
    rows = []
    for line in content.decode("utf-8").splitlines():
        record = json.loads(line)
        rows.append(
            Sentence(
                id=record["id"],
                query_id=record["group"],
                premises=tuple(record["premises"]),
                hypothesis=record["hypothesis"],
                label="supported" if record["label"] == "supported" else "not_supported",
            )
        )
    return rows


def split_queries(rows: Sequence[Sentence]) -> dict[Half, list[str]]:
    """Reparte las preguntas en A y B, equilibrando las frases sin respaldo.

    Las preguntas se ordenan de más a menos frases sin respaldo y, a igualdad, por
    el hash de la semilla y el `query_id`. Cada una va a la mitad con menos frases
    sin respaldo; las que no tienen ninguna, a la mitad con menos preguntas.
    """
    unsupported: dict[str, int] = {}
    for row in rows:
        unsupported.setdefault(row.query_id, 0)
        unsupported[row.query_id] += row.label == "not_supported"

    def order(query_id: str) -> tuple[int, str]:
        digest = hashlib.sha256(f"{SEED}:{query_id}".encode()).hexdigest()
        return -unsupported[query_id], digest

    halves: dict[Half, list[str]] = {"A": [], "B": []}
    totals: dict[Half, int] = {"A": 0, "B": 0}
    for query_id in sorted(unsupported, key=order):
        count = unsupported[query_id]
        half: Half = min(
            ("A", "B"),
            key=lambda name: (totals[name] if count else 0, len(halves[name])),
        )
        halves[half].append(query_id)
        totals[half] += count
    return {name: sorted(ids) for name, ids in halves.items()}


def digest(rows: Sequence[Sentence]) -> str:
    """Huella de un grupo de filas, independiente de su orden."""
    lines = [
        json.dumps(asdict(row), ensure_ascii=False, sort_keys=True)
        for row in sorted(rows, key=lambda row: row.id)
    ]
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def describe(rows: Sequence[Sentence]) -> dict[Half, HalfInfo]:
    """Reparto completo: ids, recuentos y huella de cada mitad."""
    halves = split_queries(rows)
    result: dict[Half, HalfInfo] = {}
    for half, query_ids in halves.items():
        chosen = set(query_ids)
        members = [row for row in rows if row.query_id in chosen]
        result[half] = {
            "questions": len(query_ids),
            "sentences": len(members),
            "not_supported": sum(row.label == "not_supported" for row in members),
            "sha256": digest(members),
            "query_ids": query_ids,
        }
    return result


def load_half(
    half: Half,
    *,
    allow_exam: bool = False,
    rows_dir: Path = ROWS_DIR,
    split_path: Path = SPLIT_PATH,
    filename: str = MEMERAG_ES[0],
    sha256: str = MEMERAG_ES[1],
) -> list[Sentence]:
    """Filas de una mitad de MEMERAG, comprobadas contra el reparto guardado.

    Por defecto es MEMERAG-es. MEMERAG-en (ciclo F) se pide con `filename`, `sha256` y
    `split_path=EN_SPLIT_PATH`; en inglés la mitad B solo es ciega para candidatos nuevos,
    porque MiniCheck ya se midió sobre el conjunto entero.
    """
    if half == "B" and not allow_exam:
        raise SealedExamError("la mitad B es el examen del ciclo H: se lee una sola vez, en H04")
    rows = read_rows(rows_dir / filename, sha256)
    stored = json.loads(split_path.read_text(encoding="utf-8"))[half]
    chosen = set(stored["query_ids"])
    members = [row for row in rows if row.query_id in chosen]
    if digest(members) != stored["sha256"]:
        raise DataError(f"la mitad {half} no coincide con {split_path.name}")
    return members


def load_reference(name: Reference, *, rows_dir: Path = ROWS_DIR) -> list[Sentence]:
    """Referencia en inglés (se compara con MiniCheck, no decide nada)."""
    filename, sha256 = REFERENCES[name]
    return read_rows(rows_dir / filename, sha256)


def main(argv: list[str] | None = None) -> int:
    """Comprueba o regenera el reparto. Imprime solo recuentos y huellas."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("--write", action="store_true", help="regenera memerag_split.json")
    args = parser.parse_args(argv)
    splits = [("es", MEMERAG_ES, SPLIT_PATH), ("en", REFERENCES["memerag_en"], EN_SPLIT_PATH)]
    for lang, (filename, sha256), split_path in splits:
        described = describe(read_rows(ROWS_DIR / filename, sha256))
        if args.write:
            split_path.write_text(json.dumps(described, indent=2) + "\n", encoding="utf-8")
        elif json.loads(split_path.read_text(encoding="utf-8")) != described:
            sys.stderr.write(f"el reparto guardado de {lang} no coincide con las filas\n")
            return 1
        for half, info in described.items():
            counts = {key: value for key, value in info.items() if key != "query_ids"}
            sys.stdout.write(f"{lang} {half}: {json.dumps(counts)}\n")
    for name in REFERENCES:
        sys.stdout.write(f"{name}: {len(load_reference(name))} frases\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
