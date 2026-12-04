"""Control anti-fuga externo: ningún sellado mezclado con conjuntos externos.

Una fuga (leak) aquí significa que un texto o identificador reservado para el
examen final (sellado) aparece también en un conjunto externo de medida. Si
pasara, la nota del examen quedaría inflada: el sistema ya habría visto la
respuesta.

El control compara cada caso y pasaje externo contra los sellados de dos
formas: por identificador exacto y por huella SHA-256 del texto normalizado
(minúsculas, NFKC, sin puntuación, espacios colapsados). Los sellados solo se
leen para calcular huellas: nunca se imprime ni se escribe su contenido, solo
conteos e identificadores externos.

Sellados revisados: `test.csv` de InferES (si está descargado), las filas de
temas 6 y 10 de `train.csv` (reserva que nunca se usa), `eval/eu_nli_test.yaml`,
las reservas quemadas de `eval/check_nli_leak.py` (`BURNT_GLOBS`) y la
partición `reserve` de XQuAD-es.

Uso:

```sh
uv run python -m eval.external.leak_check          # pasada completa
uv run python -m eval.external.leak_check --fast  # sin corpus (puerta)
```
"""

from __future__ import annotations

import argparse
import csv
import glob
import hashlib
import logging
import sys
import time
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

import yaml  # type: ignore[import-untyped]

from eval.check_nli_leak import BURNT_GLOBS
from eval.external import loaders
from eval.external.registry import default_root

logger = logging.getLogger(__name__)

REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[2]
INFERES_TRAIN_TOPICS: Final[frozenset[str]] = frozenset({"6", "10"})
MAX_OFFENDERS_SHOWN: Final[int] = 100
# Un texto normalizado más corto no identifica una fuga: cadenas como "1" o
# "charles darwin" aparecen por azar en cualquier corpus. Solo las huellas de
# textos con al menos esta longitud cuentan como coincidencia.
MIN_TEXT_CHARS: Final[int] = 40


@dataclass(frozen=True, slots=True)
class SealedSets:
    """Lo sellado, en forma comparable: ids exactos y huellas de texto."""

    ids: frozenset[str]
    text_hashes: frozenset[str]
    sources: tuple[str, ...]


@dataclass
class ScanStats:
    """Conteo de lo revisado (solo conteos, nunca contenido sellado)."""

    cases: int = 0
    passages: int = 0
    corpus_seconds: float = 0.0

    @property
    def total(self) -> int:
        """Casos más pasajes revisados."""
        return self.cases + self.passages


def _punctuation_table() -> dict[int, None]:
    """Tabla para borrar puntuación con `str.translate` (rápido, en C).

    Se construye una sola vez: todos los puntos de código Unicode cuya
    categoría empieza por `P` (puntuación, incluidos guiones y comillas).
    """
    return {
        code: None for code in range(0x110000) if unicodedata.category(chr(code)).startswith("P")
    }


_PUNCT_TABLE: Final[dict[int, None]] = _punctuation_table()


def normalize_text(text: str) -> str:
    """Minúsculas, NFKC, sin puntuación y con espacios colapsados.

    NFKC (forma de compatibilidad Unicode) une variantes del mismo carácter;
    la puntuación se quita por categoría Unicode (todo lo `P*`) para que dos
    textos que solo difieren en comas o puntos den la misma huella.
    """
    folded = unicodedata.normalize("NFKC", text).lower()
    return " ".join(folded.translate(_PUNCT_TABLE).split())


def text_hash(text: str) -> str:
    """SHA-256 del texto normalizado (vacía si es irrelevante para fugas).

    Devuelve cadena vacía cuando el texto normalizado queda vacío o tiene
    menos de `MIN_TEXT_CHARS` caracteres: un fragmento tan corto coincide por
    azar y no prueba ninguna fuga.
    """
    normalized = normalize_text(text)
    if len(normalized) < MIN_TEXT_CHARS:
        return ""
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _add_texts(target: set[str], texts: Iterable[str]) -> None:
    """Añade huellas no vacías al conjunto sellado."""
    for text in texts:
        digest = text_hash(text)
        if digest:
            target.add(digest)


def load_inferes_train_reserve(train_path: Path) -> tuple[set[str], set[str]]:
    """Filas de temas 6 y 10 de `train.csv`: reserva que nunca se usa."""
    ids: set[str] = set()
    hashes: set[str] = set()
    with train_path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            if row.get("Topic") not in INFERES_TRAIN_TOPICS:
                continue
            row_id = str(row.get("ID", ""))
            ids.add(f"inferes-{row_id}")
            ids.add(row_id)
            _add_texts(hashes, (str(row.get("Premise", "")), str(row.get("Hypothesis", ""))))
    return ids, hashes


def load_inferes_test(test_path: Path) -> tuple[set[str], set[str]]:
    """Todo `test.csv` de InferES: ids, premisas e hipótesis."""
    ids: set[str] = set()
    hashes: set[str] = set()
    with test_path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            row_id = str(row.get("ID", ""))
            ids.add(f"inferes-{row_id}")
            ids.add(row_id)
            _add_texts(hashes, (str(row.get("Premise", "")), str(row.get("Hypothesis", ""))))
    return ids, hashes


_SEALED_ID_KEYS: Final[frozenset[str]] = frozenset({"id", "document_id", "case_id"})


def _walk_sealed(node: object, ids: set[str], texts: list[str]) -> None:
    """Recoge ids y textos de un YAML sellado con cualquier forma.

    Los quemados mezclan listas de casos y diccionarios (trazas, mapas ciegos):
    en vez de asumir una forma, se recorre todo. Los ids salen de claves
    `id`/`document_id`/`case_id`; los textos, de cualquier otra cadena (las
    cortas se descartan al calcular la huella).
    """
    if isinstance(node, dict):
        for key, value in node.items():
            if key in _SEALED_ID_KEYS and isinstance(value, str) and value:
                ids.add(value)
            else:
                _walk_sealed(value, ids, texts)
    elif isinstance(node, list):
        for item in node:
            _walk_sealed(item, ids, texts)
    elif isinstance(node, str) and node.strip():
        texts.append(node)


def load_yaml_cases(path: Path, *, label: str) -> tuple[set[str], set[str]]:
    """Ids y huellas de un YAML sellado con cualquier forma (EU test, quemados)."""
    ids: set[str] = set()
    texts: list[str] = []
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"no se pudo leer {label} en {path}: {exc}") from exc
    data = yaml.safe_load(raw)
    _walk_sealed(data, ids, texts)
    hashes: set[str] = set()
    _add_texts(hashes, texts)
    return ids, hashes


def load_sealed(repo_root: Path | None = None) -> SealedSets:
    """Construye los conjuntos sellados una sola vez (el lado sellado es pequeño).

    Los ficheros que faltan se saltan con un aviso: el portátil no tiene por
    qué tener descargado `test.csv` de InferES, que también es sellado.
    """
    root = repo_root if repo_root is not None else REPO_ROOT
    ids: set[str] = set()
    hashes: set[str] = set()
    sources: list[str] = []

    def _merge(found: tuple[set[str], set[str]], name: str) -> None:
        found_ids, found_hashes = found
        ids.update(found_ids)
        hashes.update(found_hashes)
        sources.append(f"{name}: {len(found_ids)} ids, {len(found_hashes)} huellas")

    train_path = root / "eval" / ".datasets" / "inferes" / "train.csv"
    if train_path.is_file():
        _merge(load_inferes_train_reserve(train_path), "inferes-train-temas-6-10")
    else:
        logger.warning("sellado ausente (se salta): %s", train_path)

    test_path = root / "eval" / ".datasets" / "inferes" / "test.csv"
    if test_path.is_file():
        _merge(load_inferes_test(test_path), "inferes-test.csv")
    else:
        logger.warning("sellado ausente (se salta): %s", test_path)

    eu_test = root / "eval" / "eu_nli_test.yaml"
    if eu_test.is_file():
        _merge(load_yaml_cases(eu_test, label="eu-test"), "eu_nli_test.yaml")
    else:
        logger.warning("sellado ausente (se salta): %s", eu_test)

    burnt_files = 0
    for pattern in BURNT_GLOBS:
        for match in sorted(glob.glob(str(root / pattern))):
            burnt_ids, burnt_hashes = load_yaml_cases(Path(match), label="quemado")
            ids.update(burnt_ids)
            hashes.update(burnt_hashes)
            burnt_files += 1
    sources.append(f"quemados: {burnt_files} ficheros")

    try:
        from eval.reader import xquad
    except ImportError:
        logger.warning("sin lector xquad, reserva XQuAD no revisada")
    else:
        xpath = xquad.default_dataset_path()
        if xpath.is_file():
            data = xquad.load_dataset(xpath)
            reserve_ids = 0
            for case in xquad.list_cases(data, "reserve", allow_reserve=True):
                ids.add(case.case_id)
                ids.add(case.document_key)
                reserve_ids += 1
                _add_texts(hashes, (case.question, *case.answers))
            sources.append(f"xquad-reserve: {reserve_ids} casos")
        else:
            logger.warning("sellado ausente (se salta): %s", xpath)

    return SealedSets(ids=frozenset(ids), text_hashes=frozenset(hashes), sources=tuple(sources))


@dataclass
class _Checker:
    """Acumula ofensores comparando ids y huellas contra lo sellado."""

    sealed: SealedSets
    offenders: list[str] = field(default_factory=list)
    _seen: set[str] = field(default_factory=set)

    def check(self, item_id: str, *texts: str) -> None:
        """Un id o texto externo que coincide con lo sellado es ofensor."""
        if item_id in self._seen:
            return
        hit = item_id in self.sealed.ids
        if not hit:
            for text in texts:
                digest = text_hash(text)
                if digest and digest in self.sealed.text_hashes:
                    hit = True
                    break
        if hit:
            self._seen.add(item_id)
            self.offenders.append(item_id)


def find_overlaps(
    sealed: SealedSets,
    *,
    include_corpus: bool,
    root: Path | None = None,
    min_normalised_len: int = 0,
) -> tuple[list[str], ScanStats]:
    """Compara cada caso (y pasaje, si se pide) contra lo sellado, en streaming.

    `min_normalised_len` salta pasajes cortos (ruido como títulos de una
    palabra) en la pasada del corpus; solo se usa si la pasada completa es
    demasiado lenta.
    """
    base = root if root is not None else default_root()
    checker = _Checker(sealed=sealed)
    stats = ScanStats()

    def _check_case(item_id: str, *texts: str) -> None:
        checker.check(item_id, *texts)
        stats.cases += 1

    for miracl_case in loaders.iter_miracl_cases(base):
        _check_case(miracl_case.case_id, miracl_case.query)
        for doc_id in miracl_case.relevant_ids:
            checker.check(f"miracl-es-dev:doc:{doc_id}")
    for mldr_case in loaders.iter_mldr_cases("dev", base):
        _check_case(mldr_case.case_id, mldr_case.query)
    for mldr_case in loaders.iter_mldr_cases("test", base):
        _check_case(mldr_case.case_id, mldr_case.query)
    for uni_case in loaders.iter_unidoc_cases(base):
        _check_case(uni_case.case_id, uni_case.question, uni_case.answer)
    for split in ("merged_dev", "merged_test", "test_ood"):
        for attr_case in loaders.iter_attributionbench_cases(split, base):
            _check_case(attr_case.case_id, attr_case.claim, attr_case.document)
    for split in ("dev", "test"):
        for aggr_case in loaders.iter_llm_aggrefact_cases(split, base):
            _check_case(aggr_case.case_id, aggr_case.claim, aggr_case.document)

    if include_corpus:
        started = time.monotonic()
        for passage in loaders.iter_miracl_corpus(base):
            if min_normalised_len and len(normalize_text(passage.text)) < min_normalised_len:
                continue
            checker.check(f"miracl-es:passage:{passage.doc_id}", passage.text)
            stats.passages += 1
        for passage in loaders.iter_mldr_corpus(base):
            if min_normalised_len and len(normalize_text(passage.text)) < min_normalised_len:
                continue
            checker.check(f"mldr-es:passage:{passage.doc_id}", passage.text)
            stats.passages += 1
        stats.corpus_seconds = time.monotonic() - started

    return sorted(checker.offenders), stats


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada: 0 en verde, 1 listando ids ofensores."""
    parser = argparse.ArgumentParser(description="Control anti-fuga de conjuntos externos.")
    parser.add_argument(
        "--fast",
        action="store_true",
        help="solo consultas, afirmaciones e ids (sin pasajes del corpus)",
    )
    args = parser.parse_args(argv)

    sealed = load_sealed()
    offenders, stats = find_overlaps(sealed, include_corpus=not args.fast)
    if offenders:
        shown = offenders[:MAX_OFFENDERS_SHOWN]
        for offender in shown:
            sys.stdout.write(f"fuga: {offender}\n")
        if len(offenders) > len(shown):
            sys.stdout.write(f"fuga: ... y {len(offenders) - len(shown)} más\n")
        return 1
    sys.stdout.write(f"anti-fuga externa en verde: {stats.total} casos revisados\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
