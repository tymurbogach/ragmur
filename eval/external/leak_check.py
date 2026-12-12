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

Pasada anti-fuga 1 del ciclo Q (`--q-exams`, Q00): la dirección contraria.
Los textos de examen nuevos (artículos y resúmenes de mFACE-es, premisas e
hipótesis de la mitad A de esXNLI-es) se comparan con todo lo que B1 vio al
entrenar (`train.jsonl` de Y, copiado en `training/.data/m/`) y con la
práctica del ciclo M (SEAHORSE `validation`, InferES `confirmation` y
MEMERAG-es). Método: contención de tejas de 80 letras como
`training.prepare_y.shared_sources` y, para textos de menos de 80 letras,
hash exacto del texto normalizado contra cada texto y cada frase de lo visto.
Una coincidencia quita la fila del examen y se cuenta por motivo. No es una
puerta: es un filtro. Tarda más que `--fast`, por eso tiene su propia orden.

Uso:

```sh
uv run python -m eval.external.leak_check          # pasada completa
uv run python -m eval.external.leak_check --fast  # sin corpus (puerta)
uv run python -m eval.external.leak_check --q-exams --summary RUTA.json  # Q00
```
"""

from __future__ import annotations

import argparse
import csv
import glob
import hashlib
import json
import logging
import sys
import time
import unicodedata
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

import yaml  # type: ignore[import-untyped]
from training.prepare_y import SHINGLE, SHINGLE_HITS, _letters

from eval.check_nli_leak import BURNT_GLOBS
from eval.external import esxnli, loaders, mface
from eval.external.registry import REGISTRY, default_root
from ragmur.verification.splitter import _split_sentences
from training import prepare_x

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


# --- Pasada anti-fuga 1 del ciclo Q (Q00) -------------------------------------

TRAINING_DATA: Final[Path] = REPO_ROOT / "training" / ".data" / "m"
MANIFEST_Y: Final[Path] = REPO_ROOT / "training" / "data" / "manifest_y.json"
MANIFEST_M: Final[Path] = REPO_ROOT / "training" / "data" / "manifest_m.json"
SEAHORSE_TEST_SOURCE: Final[str] = "seahorse-test"


@dataclass(frozen=True, slots=True)
class Haystack:
    """Un fichero de lo ya visto (entrenamiento o práctica), fijado por su manifiesto.

    `by_source` separa el motivo por la fuente de cada fila (`seahorse`,
    `inferes`, `ragtruth`) en el entrenamiento, que mezcla fuentes.
    """

    label: str
    path: Path
    manifest: Path
    part: str
    by_source: bool = False


Q_HAYSTACKS: Final[tuple[Haystack, ...]] = (
    # B1 = brazo Y1 de M05: filas `seahorse` e `inferes` de este fichero, más sus
    # copias de relleno, que son trozos del inicio de esas mismas premisas. Se
    # recorre entero (también `ragtruth`, del brazo B2): cuesta poco y es más prudente.
    Haystack("b1-train", TRAINING_DATA / "train.jsonl", MANIFEST_Y, "train", by_source=True),
    Haystack(
        "practice:seahorse-validation",
        TRAINING_DATA / "dev_seahorse.jsonl",
        MANIFEST_M,
        "dev_seahorse",
    ),
    Haystack(
        "practice:inferes-confirmation",
        TRAINING_DATA / "dev_inferes.jsonl",
        MANIFEST_M,
        "dev_inferes",
    ),
    Haystack(
        "practice:memerag-es",
        TRAINING_DATA / "exam_memerag_es.jsonl",
        MANIFEST_M,
        "exam_memerag_es",
    ),
)


def q_letters(text: str) -> str:
    """Letras del texto tras NFKC, como `prepare_y._letters` (Q01).

    NFKC une variantes de un mismo carácter (ligaduras, espacios duros, anchos
    completos) antes de quitar lo que no es letra ni cifra.
    """
    return _letters(unicodedata.normalize("NFKC", text))


def exact_key(text: str) -> str:
    """SHA-256 de las letras del texto (sin longitud mínima); vacía si no quedan letras."""
    letters = q_letters(text)
    return hashlib.sha256(letters.encode("utf-8")).hexdigest() if letters else ""


def sampled_shingles(letters: str) -> set[str]:
    """Tejas de `SHINGLE` letras con el paso de `prepare_y.shared_sources` (unas nueve)."""
    if len(letters) < SHINGLE:
        return set()
    step = max(1, (len(letters) - SHINGLE) // 8)
    return {letters[k : k + SHINGLE] for k in range(0, len(letters) - SHINGLE + 1, step)}


def reverse_needed(sampled: int) -> int:
    """Tejas muestreadas de un texto visto que deben estar en UN texto de examen.

    Todas menos una (todas si hay tres o menos): el texto visto está casi entero
    dentro del texto de examen, no solo un trozo que se solapa.
    """
    return sampled if sampled <= SHINGLE_HITS else sampled - 1


def _window_id(window: str) -> int:
    """Huella estable de 8 bytes de una teja (índice inverso, menos memoria)."""
    return int.from_bytes(hashlib.blake2b(window.encode("utf-8"), digest_size=8).digest(), "big")


def _pieces(text: str) -> Iterator[str]:
    """El texto entero y cada frase de cada línea, con el divisor del servicio."""
    yield text
    for line in text.splitlines():
        if line.strip():
            yield from _split_sentences(line)


class ExamIndex:
    """Índice del lado del examen: tejas muestreadas, huellas exactas e índice inverso.

    Dirección directa (texto de examen dentro de lo visto): un texto largo (80
    letras o más) coincide si al menos `min(SHINGLE_HITS, n)` de sus `n` tejas
    muestreadas aparecen en lo visto: con 80 u 81 letras solo hay una o dos tejas
    y el mínimo de tres sería inalcanzable. Un texto corto coincide si su huella
    exacta es la de un texto o una frase de lo visto.

    Dirección inversa (texto visto dentro de un texto de examen, Q01): se
    guardan todas las tejas de cada texto de examen. Un texto visto largo
    coincide si `reverse_needed(n)` de sus `n` tejas muestreadas (todas menos
    una) están en un mismo texto de examen. Un texto visto corto solo coincide si es igual a una
    frase entera del examen, nunca como subcadena.

    Todo se compara sobre las letras tras NFKC (`q_letters`).
    """

    def __init__(self) -> None:
        self._needed: dict[str, int] = {}
        self._shingles: dict[str, list[str]] = {}
        self._short: dict[str, list[str]] = {}
        self._found: dict[str, dict[str, set[str]]] = {}
        self._exact: dict[str, set[str]] = {}
        self._windows: dict[int, list[str]] = {}
        self._exam_pieces: dict[str, list[str]] = {}
        self._reverse: dict[str, set[str]] = {}

    def add(self, key: str, text: str) -> None:
        """Registra un texto de examen bajo una clave (un id, nunca el texto)."""
        letters = q_letters(text)
        if not letters:
            return
        for piece in _pieces(text):
            piece_key = exact_key(piece)
            if piece_key:
                keys = self._exam_pieces.setdefault(piece_key, [])
                if not keys or keys[-1] != key:
                    keys.append(key)
        if len(letters) < SHINGLE:
            self._short.setdefault(exact_key(text), []).append(key)
            return
        shingles = sampled_shingles(letters)
        self._needed[key] = min(SHINGLE_HITS, len(shingles))
        for shingle in shingles:
            self._shingles.setdefault(shingle, []).append(key)
        for start in range(len(letters) - SHINGLE + 1):
            owners = self._windows.setdefault(_window_id(letters[start : start + SHINGLE]), [])
            if not owners or owners[-1] != key:
                owners.append(key)

    @property
    def sizes(self) -> dict[str, int]:
        """Textos largos y cortos registrados."""
        return {
            "long_texts": len(self._needed),
            "short_texts": sum(len(keys) for keys in self._short.values()),
        }

    def _forward_exact(self, text: str) -> set[str]:
        """Claves de textos cortos de examen iguales al texto o a una de sus frases."""
        found: set[str] = set()
        if self._short:
            for piece in _pieces(text):
                found.update(self._short.get(exact_key(piece), ()))
        return found

    def _forward_windows(self, letters: str) -> dict[str, set[str]]:
        """Tejas muestreadas de cada texto de examen que aparecen en estas letras."""
        found: dict[str, set[str]] = {}
        shingles = self._shingles
        if not shingles or len(letters) < SHINGLE:
            return found
        for start in range(len(letters) - SHINGLE + 1):
            window = letters[start : start + SHINGLE]
            if window in shingles:
                for key in shingles[window]:
                    found.setdefault(key, set()).add(window)
        return found

    def _reverse_keys(self, text: str, letters: str) -> tuple[set[str], set[str]]:
        """(por tejas, exactas): textos de examen que contienen este texto visto."""
        if len(letters) < SHINGLE:
            if not letters:
                return set(), set()
            return set(), set(self._exam_pieces.get(exact_key(text), ()))
        shingles = sampled_shingles(letters)
        needed = reverse_needed(len(shingles))
        hits: Counter[str] = Counter()
        for shingle in shingles:
            hits.update(set(self._windows.get(_window_id(shingle), ())))
        return {key for key, count in hits.items() if count >= needed}, set()

    def scan(self, source: str, text: str) -> None:
        """Compara un texto ya visto con el índice y anota los aciertos por fuente."""
        for key in self._forward_exact(text):
            self._exact.setdefault(key, set()).add(source)
        letters = q_letters(text)
        for key, windows in self._forward_windows(letters).items():
            self._found.setdefault(key, {}).setdefault(source, set()).update(windows)
        by_shingle, by_exact = self._reverse_keys(text, letters)
        for key in by_shingle:
            self._reverse.setdefault(key, set()).add(f"{source}/reverse-shingle")
        for key in by_exact:
            self._reverse.setdefault(key, set()).add(f"{source}/reverse-exact")

    def query(
        self, text: str, *, forward: bool = True, reverse: bool = True
    ) -> dict[str, set[str]]:
        """Claves de examen que coinciden con UN texto visto, sin acumular estado.

        Motivos: `shingle`, `exact`, `reverse-shingle` y `reverse-exact`. Sirve
        para decidir texto a texto (pasada anti-fuga 2, artículos de Wikipedia).
        """
        reasons: dict[str, set[str]] = {}
        letters = q_letters(text)
        if forward:
            for key in self._forward_exact(text):
                reasons.setdefault(key, set()).add("exact")
            for key, windows in self._forward_windows(letters).items():
                if len(windows) >= self._needed[key]:
                    reasons.setdefault(key, set()).add("shingle")
        if reverse:
            by_shingle, by_exact = self._reverse_keys(text, letters)
            for key in by_shingle:
                reasons.setdefault(key, set()).add("reverse-shingle")
            for key in by_exact:
                reasons.setdefault(key, set()).add("reverse-exact")
        return reasons

    def matches(self) -> dict[str, set[str]]:
        """Clave → motivos (`fuente/shingle`, `fuente/exact`, `multiple/shingle` o inversos)."""
        reasons: dict[str, set[str]] = {
            key: {f"{source}/exact" for source in sources} for key, sources in self._exact.items()
        }
        for key, by_source in self._found.items():
            needed = self._needed[key]
            hit = {
                f"{source}/shingle" for source, found in by_source.items() if len(found) >= needed
            }
            if not hit and len(set().union(*by_source.values())) >= needed:
                hit = {"multiple/shingle"}
            if hit:
                reasons.setdefault(key, set()).update(hit)
        for key, found in self._reverse.items():
            reasons.setdefault(key, set()).update(found)
        return reasons


def _ids_sha256(ids: Iterable[str]) -> str:
    """Huella de los ids como `training.prepare_x.describe`."""
    return hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()


def iter_haystack(haystack: Haystack) -> Iterator[tuple[str, str]]:
    """(fuente, texto) de premisas e hipótesis, tras comprobar la huella del manifiesto.

    Falla si el fichero no es el que el manifiesto describe: entonces no sería
    lo que B1 vio o lo que se practicó.
    """
    manifest = json.loads(haystack.manifest.read_text(encoding="utf-8"))
    expected = manifest["parts"][haystack.part]["ids_sha256"]
    rows: list[dict[str, Any]] = []
    with haystack.path.open(encoding="utf-8") as handle:
        rows = [json.loads(line) for line in handle]
    found = _ids_sha256(str(row["id"]) for row in rows)
    if found != expected:
        raise ValueError(f"{haystack.path} no coincide con {haystack.manifest} ({haystack.part})")
    seen: set[bytes] = set()
    for row in rows:
        source = f"{haystack.label}:{row['source']}" if haystack.by_source else haystack.label
        for text in (*row["premises"], row["hypothesis"]):
            digest = hashlib.sha1(f"{source}\x00{text}".encode()).digest()
            if digest in seen:
                continue
            seen.add(digest)
            yield source, str(text)


def seahorse_test_articles(data_root: Path | None = None) -> tuple[list[str], dict[str, int]]:
    """Artículos XLSum de SEAHORSE `test` (examen M06), por la regla de línea de prepare_x."""
    base = data_root if data_root is not None else prepare_x.DEFAULT_DATA_DIR
    rows = prepare_x.read_seahorse(base / "seahorse" / "test.tsv")
    wanted = {row["gem_id"] for row in rows if row["gem_id"].startswith("xlsum_spanish-")}
    found = prepare_x.xlsum_articles(base / "xlsum_es", wanted)
    return [article for article, _ in found.values()], {
        "xlsum_gem_ids": len(wanted),
        "articles_joined": len(found),
    }


def _labels(items: Iterable[str]) -> dict[str, int]:
    counts = Counter(items)
    return {name: counts[name] for name in sorted(counts)} | {"total": sum(counts.values())}


@dataclass(frozen=True, slots=True)
class QExams:
    """Exámenes del ciclo Q tras la pasada 1, y sus recuentos (sin texto)."""

    mface: list[mface.MfacePair]
    esxnli_a: list[esxnli.EsxnliPair]
    summary: dict[str, Any]


def filter_exams(
    mface_pairs: list[mface.MfacePair],
    esxnli_pairs: list[esxnli.EsxnliPair],
    seen: Iterable[tuple[str, str]],
    *,
    extra_docs: frozenset[str] = frozenset(),
) -> tuple[list[mface.MfacePair], list[esxnli.EsxnliPair], dict[str, Any]]:
    """Quita las filas de examen que coinciden con lo visto y cuenta cada motivo.

    `extra_docs` son artículos de mFACE que la comprobación de SEAHORSE `test`
    encontró por texto fuera de la lista fija: se quitan con ese motivo.
    """
    index = ExamIndex()
    for doc_id in sorted({pair.doc_id for pair in mface_pairs}):
        article = next(pair.article for pair in mface_pairs if pair.doc_id == doc_id)
        index.add(f"mface:article:{doc_id}", article)
    for pair in mface_pairs:
        index.add(f"mface:summary:{pair.pair_id}", pair.summary)
    for prompt_id in sorted({pair.prompt_id for pair in esxnli_pairs}):
        premise = next(pair.premise for pair in esxnli_pairs if pair.prompt_id == prompt_id)
        index.add(f"esxnli:premise:{prompt_id}", premise)
    for es_pair in esxnli_pairs:
        index.add(f"esxnli:hypothesis:{es_pair.pair_id}", es_pair.hypothesis)
    texts_scanned: Counter[str] = Counter()
    for source, text in seen:
        index.scan(source, text)
        texts_scanned[source] += 1
    matched = index.matches()
    for doc_id in extra_docs:
        matched.setdefault(f"mface:article:{doc_id}", set()).add(f"{SEAHORSE_TEST_SOURCE}/shingle")

    mface_kept: list[mface.MfacePair] = []
    mface_reasons: Counter[str] = Counter()
    for pair in mface_pairs:
        reasons = matched.get(f"mface:article:{pair.doc_id}", set()) | matched.get(
            f"mface:summary:{pair.pair_id}", set()
        )
        if reasons:
            mface_reasons.update(reasons)
        else:
            mface_kept.append(pair)
    es_kept: list[esxnli.EsxnliPair] = []
    es_reasons: Counter[str] = Counter()
    for es_pair in esxnli_pairs:
        reasons = matched.get(f"esxnli:premise:{es_pair.prompt_id}", set()) | matched.get(
            f"esxnli:hypothesis:{es_pair.pair_id}", set()
        )
        if reasons:
            es_reasons.update(reasons)
        else:
            es_kept.append(es_pair)
    summary: dict[str, Any] = {
        "index": index.sizes,
        "texts_scanned": dict(sorted(texts_scanned.items())),
        "matched_exam_texts": {
            "mface_articles": sum(1 for key in matched if key.startswith("mface:article:")),
            "mface_summaries": sum(1 for key in matched if key.startswith("mface:summary:")),
            "esxnli_premises": sum(1 for key in matched if key.startswith("esxnli:premise:")),
            "esxnli_hypotheses": sum(1 for key in matched if key.startswith("esxnli:hypothesis:")),
        },
        "mface": {
            "dropped_pairs": len(mface_pairs) - len(mface_kept),
            "dropped_pairs_by_reason": dict(sorted(mface_reasons.items())),
            "kept": _labels(pair.label for pair in mface_kept),
            "kept_unanimous": _labels(pair.label for pair in mface_kept if pair.unanimous),
            "kept_articles": len({pair.doc_id for pair in mface_kept}),
        },
        "esxnli_a": {
            "dropped_pairs": len(esxnli_pairs) - len(es_kept),
            "dropped_pairs_by_reason": dict(sorted(es_reasons.items())),
            "kept": _labels(pair.label for pair in es_kept),
            "kept_by_gold_label": _labels(pair.gold_label for pair in es_kept),
            "kept_prompts": len({pair.prompt_id for pair in es_kept}),
        },
    }
    return mface_kept, es_kept, summary


def check_seahorse_test(articles: dict[str, str], seahorse_articles: Iterable[str]) -> set[str]:
    """`doc_id` de mFACE cuyo artículo coincide por tejas con un artículo de SEAHORSE `test`."""
    index = ExamIndex()
    for doc_id, article in articles.items():
        index.add(doc_id, article)
    for article in seahorse_articles:
        index.scan(SEAHORSE_TEST_SOURCE, article)
    return set(index.matches())


def q_exams(
    root: Path | None = None,
    *,
    haystacks: tuple[Haystack, ...] = Q_HAYSTACKS,
) -> QExams:
    """Pasada anti-fuga 1 del ciclo Q: los exámenes limpios y sus recuentos.

    Es la única vía para obtener las filas de examen del ciclo Q: los recuentos
    del informe y las filas que se puntúen salen de la misma función.
    """
    mface_pairs, mface_counts = mface._load_pairs(root)
    seahorse_articles, seahorse_join = seahorse_test_articles(root)
    by_text = check_seahorse_test(mface.load_articles(root), seahorse_articles)
    fixed = mface.SEAHORSE_TEST_DOCS
    extra = frozenset(by_text - fixed)
    es_pairs = esxnli._exam_pairs(root)

    def _seen() -> Iterator[tuple[str, str]]:
        for haystack in haystacks:
            yield from iter_haystack(haystack)

    mface_kept, es_kept, leak = filter_exams(mface_pairs, es_pairs, _seen(), extra_docs=extra)
    summary: dict[str, Any] = {
        "sources": [
            {"dataset_id": e.dataset_id, "file": e.relative_path, "sha256": e.sha256}
            for e in REGISTRY
            if e.relative_path in (mface.RELATIVE_PATH, esxnli.RELATIVE_PATH)
        ],
        "method": {
            "shingle_letters": SHINGLE,
            "shingle_hits": SHINGLE_HITS,
            "short_text_rule": f"exact sha256 of letters when fewer than {SHINGLE} letters",
            "haystacks": [
                {"label": h.label, "file": str(h.path.relative_to(REPO_ROOT)), "part": h.part}
                for h in haystacks
            ],
        },
        "mface": mface_counts.as_dict(),
        "seahorse_test_check": {
            **seahorse_join,
            "mface_docs_matched_by_text": len(by_text),
            "fixed_docs": len(fixed),
            "fixed_docs_confirmed_by_text": len(by_text & fixed),
            "extra_docs_found_by_text": len(extra),
            "agrees_with_fixed_list": by_text == fixed,
        },
        "esxnli": {
            "half_salt": esxnli.HALF_SALT,
            "by_half": esxnli.counts(root),
        },
        "leak_pass_1": leak,
    }
    logger.info("anti-fuga Q: mface %d pares, esxnli A %d pares", len(mface_kept), len(es_kept))
    return QExams(mface=mface_kept, esxnli_a=es_kept, summary=summary)


# --- Pasada anti-fuga 2 del ciclo Q (Q01) -------------------------------------

PRACTICE_HAYSTACKS: Final[tuple[Haystack, ...]] = Q_HAYSTACKS[1:]


def q2_texts(
    root: Path | None = None, *, practice: tuple[Haystack, ...] = PRACTICE_HAYSTACKS
) -> Iterator[tuple[str, str]]:
    """(fuente, texto) de exámenes y práctica del ciclo Q para la pasada anti-fuga 2.

    Textos de mFACE-es (artículos y resúmenes), de la mitad A de esXNLI-es
    (premisas e hipótesis) y de la práctica del ciclo M (SEAHORSE `validation`,
    InferES `confirmation` y MEMERAG-es, con su manifiesto comprobado). Se toman
    ANTES de la pasada 1: un conjunto mayor es más prudente. Solo sirven para
    calcular huellas: sin etiquetas, no se pueden puntuar. La mitad B de esXNLI
    no se lee.
    """
    mface_pairs, _ = mface._load_pairs(root)
    for _, article in sorted({(pair.doc_id, pair.article) for pair in mface_pairs}):
        yield "mface-article", article
    for pair in mface_pairs:
        yield "mface-summary", pair.summary
    es_pairs = esxnli._exam_pairs(root)
    for _, premise in sorted({(pair.prompt_id, pair.premise) for pair in es_pairs}):
        yield "esxnli-a-premise", premise
    for es_pair in es_pairs:
        yield "esxnli-a-hypothesis", es_pair.hypothesis
    for haystack in practice:
        yield from iter_haystack(haystack)


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada: 0 en verde, 1 listando ids ofensores."""
    parser = argparse.ArgumentParser(description="Control anti-fuga de conjuntos externos.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--fast",
        action="store_true",
        help="solo consultas, afirmaciones e ids (sin pasajes del corpus)",
    )
    mode.add_argument(
        "--q-exams",
        action="store_true",
        help="pasada anti-fuga 1 del ciclo Q: exámenes nuevos contra lo que vio B1",
    )
    parser.add_argument(
        "--summary", type=Path, help="con --q-exams: escribe aquí los recuentos en JSON"
    )
    args = parser.parse_args(argv)

    if args.q_exams:
        started = time.monotonic()
        result = q_exams()
        summary = result.summary | {"seconds": round(time.monotonic() - started, 1)}
        text = json.dumps(summary, indent=2, ensure_ascii=False) + "\n"
        if args.summary is not None:
            args.summary.parent.mkdir(parents=True, exist_ok=True)
            args.summary.write_text(text, encoding="utf-8")
        sys.stdout.write(text)
        return 0
    if args.summary is not None:
        parser.error("--summary solo vale con --q-exams")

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
