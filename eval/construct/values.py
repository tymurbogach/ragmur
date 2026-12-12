"""Valores de una frase en español: cantidades y fechas (Q01). Puro: sin E/S.

Un **valor** es un dato que se puede cambiar en una frase sin tocar nada más:

- **Cantidad** (`quantity`): un número que no es un año. Formatos: `1500`,
  `1.500`, `15 000` (espacio duro), `1,5` y enteros escritos en letra menores de
  1.000.000 (`mil quinientos`), con un conversor propio. Puede llevar `%` o un
  multiplicador (`3 millones`): el valor comparado es el número por el
  multiplicador.
- **Fecha** (`date`): un año suelto entre 1000 y 2100 (`year`) o un día con mes
  (`daymonth`, «3 de mayo», «tres de mayo», «3/5/1990»), con año opcional.

Los valores se comparan ya interpretados: `1.500`, `mil quinientos` y `1500`
valen lo mismo. Ante la duda, un valor se **excluye** con un motivo y nunca se
cambia: marcadores de comparación o aproximación («más de», «hacia», «década»…),
extremos de «entre … y …», rangos, números pegados a letras o símbolos, ordinales
y números de cuatro cifras entre 1000 y 2100 que no se sabe si son años.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from fractions import Fraction
from typing import Final, Literal

Kind = Literal["quantity", "date"]
Subtype = Literal["integer", "decimal", "year", "daymonth"]

YEAR_MIN: Final[int] = 1000
YEAR_MAX: Final[int] = 2100
WORDS_LIMIT: Final[int] = 1_000_000

MONTHS: Final[tuple[str, ...]] = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)
MONTH_NUMBER: Final[dict[str, int]] = {name: index + 1 for index, name in enumerate(MONTHS)} | {
    "setiembre": 9
}
DAYS_IN_MONTH: Final[tuple[int, ...]] = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)

# Marcadores de comparación o aproximación (plan Q01). Un valor justo detrás
# de uno de ellos (con artículos o «de» de por medio) no se cambia nunca.
MARKERS: Final[tuple[str, ...]] = (
    "más de",
    "más del",
    "menos de",
    "menos del",
    "al menos",
    "como mínimo",
    "como máximo",
    "hasta",
    "unos",
    "unas",
    "cerca de",
    "cerca del",
    "alrededor de",
    "alrededor del",
    "en torno a",
    "en torno al",
    "por encima de",
    "por encima del",
    "por debajo de",
    "por debajo del",
    "superior a",
    "superior al",
    "inferior a",
    "inferior al",
    "casi",
    "aproximadamente",
    "aprox.",
    "hacia",
    "antes de",
    "antes del",
    "después de",
    "después del",
    "desde",
    "a partir de",
    "a partir del",
    "a finales de",
    "a finales del",
    "a principios de",
    "a principios del",
    "a mediados de",
    "a mediados del",
    "finales de",
    "finales del",
    "principios de",
    "principios del",
    "mediados de",
    "mediados del",
    "comienzos de",
    "comienzos del",
    "fines de",
    "fines del",
    "década",
    "décadas",
    "siglo",
    "siglos",
    "los años",
    "mayor de",
    "menor de",
    # Misma clase de patrones (comparación o aproximación), añadidos en Q01.
    "mayores de",
    "menores de",
    "superiores a",
    "inferiores a",
    "por lo menos",
    "cuando menos",
    "como poco",
    "como mucho",
    "a lo sumo",
    "más o menos",
    "un máximo de",
    "un mínimo de",
    "máximo de",
    "mínimo de",
    "supera",
    "superan",
    "superaba",
    "superó",
    "superaron",
    "excede",
    "exceden",
    "excedía",
    "excedió",
    "sobrepasa",
    "sobrepasan",
    "sobrepasaba",
    "sobrepasó",
    "ronda",
    "rondaba",
    "rondan",
    "roza",
    "rozaba",
)
TRAILING_MARKERS: Final[tuple[str, ...]] = (
    "o más",
    "o menos",
    "aproximadamente",
    "aprox.",
    "como mínimo",
    "como máximo",
    "y pico",
    "o así",
    "más o menos",
    "y tantos",
)
APPROX_SYMBOLS: Final[str] = "~≈<>≤≥±+"
_ARTICLES: Final[str] = r"(?:el|la|los|las|lo|del|de|al|a|un|una)"

# --- Números escritos en letra -------------------------------------------------

_UNITS: Final[tuple[str, ...]] = (
    "",
    "uno",
    "dos",
    "tres",
    "cuatro",
    "cinco",
    "seis",
    "siete",
    "ocho",
    "nueve",
)
_TEN_TO_29: Final[dict[int, str]] = {
    10: "diez",
    11: "once",
    12: "doce",
    13: "trece",
    14: "catorce",
    15: "quince",
    16: "dieciséis",
    17: "diecisiete",
    18: "dieciocho",
    19: "diecinueve",
    20: "veinte",
    21: "veintiuno",
    22: "veintidós",
    23: "veintitrés",
    24: "veinticuatro",
    25: "veinticinco",
    26: "veintiséis",
    27: "veintisiete",
    28: "veintiocho",
    29: "veintinueve",
}
_TENS: Final[dict[int, str]] = {
    3: "treinta",
    4: "cuarenta",
    5: "cincuenta",
    6: "sesenta",
    7: "setenta",
    8: "ochenta",
    9: "noventa",
}
_HUNDREDS: Final[dict[int, str]] = {
    1: "ciento",
    2: "doscientos",
    3: "trescientos",
    4: "cuatrocientos",
    5: "quinientos",
    6: "seiscientos",
    7: "setecientos",
    8: "ochocientos",
    9: "novecientos",
}

_UNIT_WORDS: Final[dict[str, int]] = {word: n for n, word in enumerate(_UNITS) if word} | {
    "un": 1,
    "una": 1,
}
_TEEN_WORDS: Final[dict[str, int]] = {word: n for n, word in _TEN_TO_29.items()} | {
    "veintiún": 21,
    "veintiuna": 21,
}
_TENS_WORDS: Final[dict[str, int]] = {word: n * 10 for n, word in _TENS.items()}
_HUNDRED_WORDS: Final[dict[str, int]] = (
    {word: n * 100 for n, word in _HUNDREDS.items()}
    | {word.replace("ientos", "ientas"): n * 100 for n, word in _HUNDREDS.items() if n > 1}
    | {"cien": 100}
)
_ALL_NUMBER_WORDS: Final[frozenset[str]] = frozenset(
    {*_UNIT_WORDS, *_TEEN_WORDS, *_TENS_WORDS, *_HUNDRED_WORDS, "mil"}
)


def _below_hundred(n: int) -> str:
    if n < 10:
        return _UNITS[n]
    if n < 30:
        return _TEN_TO_29[n]
    tens, unit = divmod(n, 10)
    return _TENS[tens] + (f" y {_UNITS[unit]}" if unit else "")


def _below_thousand(n: int, feminine: bool) -> str:
    if n == 100:
        return "cien"
    hundreds, rest = divmod(n, 100)
    parts: list[str] = []
    if hundreds:
        word = _HUNDREDS[hundreds]
        parts.append(word.replace("ientos", "ientas") if feminine else word)
    if rest:
        parts.append(_below_hundred(rest))
    return " ".join(parts)


def to_words(n: int, *, feminine: bool = False) -> str:
    """Entero entre 1 y 999.999 en letra (forma completa: «uno», «veintiuno»).

    `feminine` pone en femenino las centenas («doscientas»). La concordancia de
    «uno» ante un sustantivo («veintiún», «veintiuna») no se resuelve aquí:
    `needs_apocope` marca esos números para no usarlos en positivos difíciles.
    """
    if not 0 < n < WORDS_LIMIT:
        raise ValueError(f"fuera de rango para letra: {n}")
    thousands, rest = divmod(n, 1000)
    parts: list[str] = []
    if thousands == 1:
        parts.append("mil")
    elif thousands:
        parts.append(f"{_below_thousand(thousands, feminine)} mil")
    if rest:
        parts.append(_below_thousand(rest, feminine))
    return " ".join(parts)


def needs_apocope(n: int) -> bool:
    """El número en letra acaba un grupo en «uno» (cambia ante sustantivo: «veintiún»)."""
    thousands, rest = divmod(n, 1000)
    groups = [rest] + ([thousands] if thousands > 1 else [])
    return any(group % 10 == 1 and group % 100 != 11 for group in groups if group)


def _parse_below_thousand(tokens: list[str], index: int) -> tuple[int, int]:
    """(valor, siguiente índice) de un grupo menor de mil; valor 0 si no hay grupo."""
    value = 0
    if index < len(tokens) and tokens[index] in _HUNDRED_WORDS:
        word = tokens[index]
        value = _HUNDRED_WORDS[word]
        index += 1
        if word == "cien":
            return value, index
    if index < len(tokens):
        word = tokens[index]
        if word in _TEEN_WORDS:
            return value + _TEEN_WORDS[word], index + 1
        if word in _TENS_WORDS:
            value += _TENS_WORDS[word]
            index += 1
            if (
                index + 1 < len(tokens)
                and tokens[index] == "y"
                and tokens[index + 1] in _UNIT_WORDS
            ):
                value += _UNIT_WORDS[tokens[index + 1]]
                index += 2
            return value, index
        if word in _UNIT_WORDS:
            return value + _UNIT_WORDS[word], index + 1
    return value, index


def parse_words(text: str) -> int | None:
    """Valor de un número escrito en letra (menor de 1.000.000), o `None` si no es válido."""
    tokens = text.split()
    if not tokens:
        return None
    first, index = _parse_below_thousand(tokens, 0)
    if index < len(tokens) and tokens[index] == "mil":
        if first == 0 and index != 0:
            return None
        thousands = first or 1
        if thousands >= 1000:
            return None
        rest, index = _parse_below_thousand(tokens, index + 1)
        value = thousands * 1000 + rest
    else:
        value = first
    if index != len(tokens) or value == 0:
        return None
    return value


# --- Valores y huecos ----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Slot:
    """Un valor encontrado en una frase.

    `start`/`end` delimitan la parte que se puede reescribir: el número (sin `%`
    ni multiplicador) en cantidades; la expresión entera en fechas de día y mes.
    `number` es el número escrito; `value` el valor comparado (por el
    multiplicador). En `daymonth`, `day`, `month` y `year` (o `None`). `tail`
    es el final tras el multiplicador y el `%` (para los marcadores de detrás).
    """

    kind: Kind
    subtype: Subtype
    start: int
    end: int
    text: str
    form: str
    number: Fraction
    value: Fraction
    multiplier: int = 1
    percent: bool = False
    decimals: int = 0
    group_sep: str = ""
    day: int = 0
    month: int = 0
    year: int | None = None
    month_word: str = ""
    tail: int = 0
    excluded: str | None = None

    @property
    def eligible(self) -> bool:
        """Se puede cambiar (no tiene motivo de exclusión)."""
        return self.excluded is None

    @property
    def key(self) -> tuple[object, ...]:
        """Lo que identifica el valor interpretado (tipo, subtipo y valor)."""
        if self.subtype == "daymonth":
            return (self.kind, self.subtype, self.day, self.month, self.year)
        return (self.kind, self.subtype, self.value, self.percent)

    @property
    def shape(self) -> tuple[object, ...]:
        """Forma comparable para un intercambio: mismo subtipo, `%` y multiplicador."""
        return (self.kind, self.subtype, self.percent, self.multiplier)


_MONTH_RE: Final[str] = "|".join(sorted(MONTH_NUMBER, key=len, reverse=True))
_DAY_WORDS: Final[dict[str, int]] = {to_words(day): day for day in range(1, 32)} | {"primero": 1}
_DAY_WORDS_RE: Final[str] = "|".join(
    re.escape(word) for word in sorted(_DAY_WORDS, key=len, reverse=True)
)
DAYMONTH_RE: Final[re.Pattern[str]] = re.compile(
    rf"(?<![\w.,/\-\u2013])(?P<day>\d{{1,2}}|{_DAY_WORDS_RE})\s+de\s+(?P<month>{_MONTH_RE})"
    rf"(?:\s+(?:de|del)\s+(?P<year>\d{{4}}))?(?![\w])"
)
_SLASH_DATE: Final[re.Pattern[str]] = re.compile(
    r"(?<![\w./\-\u2013])(?P<day>\d{1,2})/(?P<month>\d{1,2})/(?P<year>\d{4})(?![\w/])"
)
_RAW_NUMBER: Final[re.Pattern[str]] = re.compile(r"\d+(?:[.,]\d+)*")
_SPACE_GROUP: Final[re.Pattern[str]] = re.compile(r"[ \u00a0\u202f\u2009]\d{3}(?![\d.,]\d)(?!\d)")
_WORD_NUMBER_TOKEN: Final[str] = "|".join(
    re.escape(word) for word in sorted(_ALL_NUMBER_WORDS, key=len, reverse=True)
)
_UNIT_TOKEN: Final[str] = "|".join(
    re.escape(word) for word in sorted(_UNIT_WORDS, key=len, reverse=True)
)
_WORD_RUN: Final[re.Pattern[str]] = re.compile(
    rf"(?<![\w\-])(?:{_WORD_NUMBER_TOKEN})(?:\s+(?:{_WORD_NUMBER_TOKEN})"
    rf"|\s+y\s+(?:{_UNIT_TOKEN}))*(?![\w\-])"
)
_MULTIPLIER: Final[re.Pattern[str]] = re.compile(
    r"\s+(mil\s+millones|millones|millón|mil\s+billones|billones|billón|mil)(?![\w])"
)
_MULTIPLIERS: Final[dict[str, int]] = {
    "mil millones": 10**9,
    "millones": 10**6,
    "millón": 10**6,
    "mil billones": 10**15,
    "billones": 10**12,
    "billón": 10**12,
    "mil": 1000,
}
_PERCENT: Final[re.Pattern[str]] = re.compile(r"\s?%|\s+por\s+cien(?:to)?(?![\w])")
_MARKER_RE: Final[re.Pattern[str]] = re.compile(
    r"(?:^|(?<=[\s(«\"“¡¿]))(?P<marker>"
    + "|".join(re.escape(m) for m in sorted(MARKERS, key=len, reverse=True))
    + rf")(?:\s+(?:{_ARTICLES}|año|años|{_MONTH_RE}))*\s*[(«\"“]?\s*$",
    re.IGNORECASE,
)
_TRAILING_RE: Final[re.Pattern[str]] = re.compile(
    r"\s*(?P<marker>"
    + "|".join(re.escape(m) for m in sorted(TRAILING_MARKERS, key=len, reverse=True))
    + r")(?![\w])",
    re.IGNORECASE,
)
_ENTRE_RE: Final[re.Pattern[str]] = re.compile(
    rf"(?:^|(?<=[\s(«\"“¡¿]))entre(?:\s+{_ARTICLES})*\s*$", re.IGNORECASE
)
_ENTRE_NEAR: Final[re.Pattern[str]] = re.compile(
    r"(?:^|(?<=[\s(«\"“¡¿]))entre(?:\s+[\w.%]+){0,3}\s*$", re.IGNORECASE
)
_FROM_RE: Final[re.Pattern[str]] = re.compile(r"(?:^|(?<=\s))(?:de|del)\s*$", re.IGNORECASE)
_BETWEEN_AND: Final[re.Pattern[str]] = re.compile(
    rf"^\s*(?:%\s*)?(?:y|e|a|al)\s+(?:{_ARTICLES}\s+)*$", re.IGNORECASE
)
_BETWEEN_TO: Final[re.Pattern[str]] = re.compile(
    rf"^\s*(?:%\s*)?(?:a|al|hasta)\s+(?:{_ARTICLES}\s+)*$", re.IGNORECASE
)
_BETWEEN_OR: Final[re.Pattern[str]] = re.compile(
    # «dos o tres», «dos o en tres», «dos o por lo menos tres»: hasta tres palabras.
    r"^\s*(?:%\s*)?(?:o|u)\s+(?:[^\W\d_]+\s+){0,3}$",
    re.IGNORECASE,
)
_BETWEEN_DASH: Final[re.Pattern[str]] = re.compile(r"^\s*(?:%\s*)?[-\u2013\u2014/]\s*$")
# Palabras que pueden seguir a un año sin que parezca una cantidad («en 1990 los…»).
_YEAR_CUES: Final[frozenset[str]] = frozenset(
    {
        "en",
        "el",
        "de",
        "del",
        "año",
        "desde",
        "hasta",
        "hacia",
        "durante",
        "entre",
        "tras",
        "antes",
        "después",
        "verano",
        "invierno",
        "otoño",
        "primavera",
    }
)
_YEAR_FOLLOWERS: Final[frozenset[str]] = frozenset(
    {
        "y",
        "e",
        "o",
        "u",
        "a",
        "al",
        "en",
        "de",
        "del",
        "se",
        "el",
        "la",
        "los",
        "las",
        "lo",
        "le",
        "les",
        "con",
        "por",
        "para",
        "que",
        "cuando",
        "fue",
        "era",
        "es",
        "como",
        "tras",
        "hasta",
        "desde",
        "sin",
        "su",
        "sus",
        "un",
        "una",
        "ya",
        "no",
        "durante",
        "entre",
        "aunque",
        "pero",
        "sobre",
        "hizo",
        "tuvo",
        "había",
        "ha",
        "han",
        "fueron",
    }
)


_UNITS_AFTER: Final[frozenset[str]] = frozenset(
    {
        "km",
        "m",
        "cm",
        "mm",
        "kg",
        "g",
        "t",
        "ha",
        "l",
        "ml",
        "mw",
        "kw",
        "kv",
        "hz",
        "msnm",
        "km²",
        "m²",
    }
)


def days_ok(day: int, month: int, year: int | None) -> bool:
    if not 1 <= month <= 12 or day < 1 or day > DAYS_IN_MONTH[month - 1]:
        return False
    if month == 2 and day == 29 and year is not None:
        return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    return True


def _marker_before(text: str, start: int) -> str | None:
    """Motivo de exclusión por lo que hay justo antes del valor, o `None`."""
    before = text[max(0, start - 60) : start]
    stripped = before.rstrip()
    if stripped and stripped[-1] in APPROX_SYMBOLS and len(before) - len(stripped) <= 1:
        return "approx_symbol"
    match = _MARKER_RE.search(before)
    if match:
        return f"marker:{match.group('marker').lower()}"
    if _ENTRE_RE.search(before):
        return "entre"
    return None


def _marker_after(text: str, end: int) -> str | None:
    match = _TRAILING_RE.match(text, end)
    return f"trailing:{match.group('marker').lower()}" if match else None


_IDENTIFIER_CUES: Final[frozenset[str]] = frozenset(
    {
        "número",
        "números",
        "núm",
        "nº",
        "n.º",
        "no",
        "nro",
        "release",
        "versión",
        "version",
        "capítulo",
        "cap",
        "artículo",
        "art",
        "página",
        "páginas",
        "pág",
        "págs",
        "p",
        "pp",
        "vol",
        "volumen",
        "tomo",
        "libro",
        "ley",
        "decreto",
        "calle",
        "avenida",
        "carrera",
        "ruta",
        "carretera",
        "autopista",
        "línea",
        "canal",
        "puerta",
        "sala",
        "código",
        "modelo",
        "serie",
        "grupo",
        "fila",
        "puesto",
        "edición",
        "temporada",
        "episodio",
        "división",
        "liga",
        "nivel",
        "grado",
        "fase",
        "ronda",
        "jornada",
        "dorsal",
        "opus",
        "op",
        "tipo",
        "clase",
        "categoría",
        "sección",
        "apartado",
        "párrafo",
        "figura",
        "fig",
        "tabla",
        "cuadro",
        "nota",
        "escena",
        "acto",
        "kilómetro",
        "km",
        "acepción",
        "posición",
    }
)
# Palabras en -s que pueden ir justo antes de una cantidad («son 3, …», «los 3, …»).
_PLURAL_OK: Final[frozenset[str]] = frozenset(
    {
        "los",
        "las",
        "sus",
        "unos",
        "unas",
        "más",
        "menos",
        "ambos",
        "tras",
        "pues",
        "además",
        "es",
        "son",
        "fueron",
        "eran",
        "estos",
        "estas",
        "esos",
        "esas",
        "otros",
        "otras",
        "mis",
        "tus",
        "nuestros",
        "nuestras",
        "vuestros",
        "vuestras",
        "aquellos",
        "aquellas",
        "tenemos",
        "somos",
        "hemos",
        "has",
    }
)
_PREVIOUS_WORD: Final[re.Pattern[str]] = re.compile(r"(\S+)\s+$")


def _identifier(text: str, start: int, tail: int) -> str | None:
    """Número que nombra algo (n.º 8, Windows 7, glumas 5;) y no cuenta nada."""
    match = _PREVIOUS_WORD.search(text[max(0, start - 40) : start])
    if match is None:
        return None
    word = match.group(1)
    bare = word.lower().rstrip(".")
    if bare in _IDENTIFIER_CUES or word.lower() in _IDENTIFIER_CUES:
        return "identifier"
    word_start = start - len(match.group(0))
    before = text[:word_start].rstrip()
    if word[:1].isupper() and word.isalpha() and before and before[-1] not in '.!?:«"“(':
        return "name_number"
    following = text[tail : tail + 2].lstrip()
    if (
        bare.isalpha()
        and bare.endswith("s")
        and bare not in _PLURAL_OK
        and following[:1] in (";", ",", ":")
    ):
        return "postposed"
    return None


def _attached(text: str, start: int, end: int) -> str | None:
    """Número pegado a letras, guiones, barras, horas u ordinales."""
    prev = text[start - 1] if start > 0 else " "
    nxt = text[end] if end < len(text) else " "
    after = text[end : end + 3]
    if prev.isalnum() or prev in "_#$€£§@\\":
        return "attached"
    if prev in "-\u2013\u2014/:" or (prev in ".," and start > 1 and text[start - 2].isalnum()):
        return "attached"
    if nxt in "ºª°" or after[:2] in (".º", ".ª"):
        return "ordinal"
    if nxt == "." and len(after) > 1 and (after[1].isalpha() or after[1] in "°ºª"):
        # «el 213.er día», «el 35.° puesto»: ordinal con punto.
        return "ordinal"
    if nxt.isalnum() or nxt in "_@+\u00d7*=^":
        return "attached"
    if nxt in "-\u2013\u2014/:" and len(after) > 1 and after[1].isalnum():
        return "attached"
    return None


def _merge_space_groups(text: str, start: int, end: int) -> int:
    """Une `15 000` (espacio o espacio duro) en un solo número."""
    raw = text[start:end]
    if not raw.isdigit() or len(raw) > 3:
        return end
    cursor = end
    while True:
        match = _SPACE_GROUP.match(text, cursor)
        if not match:
            return cursor
        cursor = match.end()


def _digits_reading(raw: str) -> tuple[str, Fraction | None, int, str]:
    """(forma, número, decimales, separador de miles) de un número con cifras."""
    compact = re.sub(r"[ \u00a0\u202f\u2009]", "", raw)
    seps = {ch for ch in raw if ch in " \u00a0\u202f\u2009"}
    if seps:
        sep = seps.pop() if len(seps) == 1 else ""
        if not sep or not re.fullmatch(r"\d{1,3}(?:[ \u00a0\u202f\u2009]\d{3})+", raw):
            return "malformed", None, 0, ""
        return "grouped_space", Fraction(int(compact)), 0, sep
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", raw):
        return "grouped_dot", Fraction(int(raw.replace(".", ""))), 0, "."
    match = re.fullmatch(r"(\d{1,3}(?:\.\d{3})+|\d+),(\d+)", raw)
    if match:
        integer, decimals = match.group(1), match.group(2)
        if "." not in integer and len(decimals) == 3:
            return "ambiguous_comma", None, 0, ""
        whole = int(integer.replace(".", ""))
        return (
            "decimal_comma",
            Fraction(whole) + Fraction(int(decimals), 10 ** len(decimals)),
            len(decimals),
            "." if "." in integer else "",
        )
    if re.fullmatch(r"\d+\.\d+", raw):
        return "decimal_point", None, 0, ""
    if raw.isdigit():
        if len(raw) > 1 and raw[0] == "0":
            return "leading_zero", None, 0, ""
        return "digits", Fraction(int(raw)), 0, ""
    return "malformed", None, 0, ""


_YEAR_BEFORE: Final[re.Pattern[str]] = re.compile(
    r"(?:\baño|\baños|\bdenominación(?:\s+como)?)\s*[\"«“]?\s*$", re.IGNORECASE
)
_YEAR_AFTER: Final[re.Pattern[str]] = re.compile(
    r"\s*(?:a\.\s?C\.|d\.\s?C\.|a\.\s?de\s?C\.|d\.\s?de\s?C\.|a\.\s?n\.\s?e\.|"
    r"d\.\s?n\.\s?e\.|AUC\b|Ab\s+[Uu]rbe\s+[Cc]ondita|\(?\s*«\s*Ab\s+[Uu]rbe|"
    r"[\"«“]?\s*[Aa]nno\s+[Dd]omini)"
)


def strong_year_cue(text: str, start: int, end: int) -> bool:
    """«el año 70», «495 a. C.», «752 Ab urbe condita»: el número es un año sea cual sea."""
    if _YEAR_BEFORE.search(text[max(0, start - 40) : start]):
        return True
    return _YEAR_AFTER.match(text, end) is not None


def _year_cue(text: str, start: int, end: int) -> bool:
    """Un número de cuatro cifras entre 1000 y 2100 se lee como año."""
    before = text[:start].rstrip()
    if before.endswith("("):
        return True
    previous = re.search(r"([\wáéíóúñü]+)\s*$", before)
    if not previous or previous.group(1).lower() not in _YEAR_CUES:
        return False
    return _year_follows(text, end)


_MONTH_AFTER: Final[re.Pattern[str]] = re.compile(
    rf"\s+de\s+(?:{_MONTH_RE})(?![\w])", re.IGNORECASE
)
_WORD_YEAR_BEFORE: Final[re.Pattern[str]] = re.compile(
    r"(?:\b(?:en|desde|hasta|hacia|para|antes\s+de|después\s+de)\s+el|\bdel)\s+$",
    re.IGNORECASE,
)
_MONTH_BEFORE: Final[re.Pattern[str]] = re.compile(rf"\b(?:{_MONTH_RE})\s+de\s+$", re.IGNORECASE)


def word_year_cue(text: str, start: int, end: int) -> bool:
    """«en el novecientos cuarenta y seis», «de mayo de mil ochocientos»: un año en palabras."""
    before = text[max(0, start - 20) : start]
    if _MONTH_BEFORE.search(before):
        return True
    if not _WORD_YEAR_BEFORE.search(before):
        return False
    return _year_follows(text, end)


def _year_follows(text: str, end: int) -> bool:
    """Lo que sigue al número no lo hace cantidad (ni plural ni unidad)."""
    following = re.match(r"\s*([\wáéíóúñü²³]+)", text[end:])
    if following is None:
        return True
    word = following.group(1)
    if not word.islower() or word in _YEAR_FOLLOWERS:
        return True
    # «de 1500 soldados», «de 1200 km»: un plural o una unidad detrás es una cantidad.
    return not word.endswith("s") and word not in _UNITS_AFTER


def _quantity_extras(text: str, end: int) -> tuple[int, bool, int]:
    """(multiplicador, `%`, final) tras el número."""
    multiplier = 1
    cursor = end
    match = _MULTIPLIER.match(text, cursor)
    if match:
        multiplier = _MULTIPLIERS[" ".join(match.group(1).split())]
        cursor = match.end()
    percent_match = _PERCENT.match(text, cursor)
    if percent_match:
        cursor = percent_match.end()
    return multiplier, percent_match is not None, cursor


def _overlaps(spans: list[tuple[int, int]], start: int, end: int) -> bool:
    return any(start < s_end and s_start < end for s_start, s_end in spans)


def extract(text: str) -> list[Slot]:
    """Todos los valores de un texto, en orden, con su motivo de exclusión si lo hay."""
    slots: list[Slot] = []
    taken: list[tuple[int, int]] = []
    for match in _SLASH_DATE.finditer(text):
        day, month, year = (int(match.group(n)) for n in ("day", "month", "year"))
        excluded = None if days_ok(day, month, year) else "invalid_date"
        if not YEAR_MIN <= year <= YEAR_MAX:
            excluded = "invalid_date"
        slots.append(
            Slot(
                kind="date",
                subtype="daymonth",
                start=match.start(),
                end=match.end(),
                text=match.group(0),
                form="slash",
                number=Fraction(day),
                value=Fraction(day),
                day=day,
                month=month,
                year=year,
                excluded=excluded,
            )
        )
        taken.append((match.start(), match.end()))
    for match in DAYMONTH_RE.finditer(text):
        if _overlaps(taken, match.start(), match.end()):
            continue
        raw_day = match.group("day")
        day = int(raw_day) if raw_day.isdigit() else _DAY_WORDS[raw_day]
        month = MONTH_NUMBER[match.group("month")]
        long_year = int(match.group("year")) if match.group("year") else None
        excluded = None if days_ok(day, month, long_year) else "invalid_date"
        if long_year is not None and not YEAR_MIN <= long_year <= YEAR_MAX:
            excluded = "invalid_date"
        if raw_day.isdigit() and len(raw_day) == 2 and raw_day[0] == "0":
            excluded = "leading_zero"
        slots.append(
            Slot(
                kind="date",
                subtype="daymonth",
                start=match.start(),
                end=match.end(),
                text=match.group(0),
                form="long_digits" if raw_day.isdigit() else "long_words",
                number=Fraction(day),
                value=Fraction(day),
                day=day,
                month=month,
                year=long_year,
                month_word=match.group("month"),
                excluded=excluded,
            )
        )
        taken.append((match.start(), match.end()))
    for match in _RAW_NUMBER.finditer(text):
        start = match.start()
        if _overlaps(taken, start, match.end()):
            continue
        end = _merge_space_groups(text, start, match.end())
        if _overlaps(taken, start, end):
            continue
        raw = text[start:end]
        form, number, decimals, sep = _digits_reading(raw)
        multiplier, percent, tail = _quantity_extras(text, end)
        # El multiplicador y el «por ciento» son parte del valor, no otro número.
        taken.append((start, tail))
        excluded = _attached(text, start, end) or _identifier(text, start, tail)
        subtype: Subtype = "decimal" if decimals else "integer"
        kind: Kind = "quantity"
        if number is None:
            excluded = excluded or form
            number = Fraction(0)
        elif form == "digits" and multiplier == 1 and not percent:
            in_range = len(raw) == 4 and YEAR_MIN <= int(raw) <= YEAR_MAX
            strong = strong_year_cue(text, start, end)
            if in_range and (strong or _year_cue(text, start, end)):
                kind, subtype = "date", "year"
            elif in_range:
                excluded = excluded or "year_like"
            elif strong:
                # Un año fuera de 1000-2100 («el año 70», «495 a. C.»): ni fecha ni cantidad.
                excluded = excluded or "year_outside_range"
            elif _year_cue(text, start, end):
                # «en 711, los musulmanes…»: un número corto con pista de año.
                excluded = excluded or "year_like_short"
        slots.append(
            Slot(
                kind=kind,
                subtype=subtype,
                start=start,
                end=end,
                text=raw,
                form=form,
                number=number,
                value=number * multiplier,
                multiplier=multiplier,
                percent=percent,
                decimals=decimals,
                group_sep=sep,
                tail=tail,
                excluded=excluded,
            )
        )
    for match in _WORD_RUN.finditer(text):
        if _overlaps(taken, match.start(), match.end()):
            continue
        raw = match.group(0)
        value = parse_words(" ".join(raw.split()))
        multiplier, percent, tail = _quantity_extras(text, match.end())
        taken.append((match.start(), tail))
        if value == 1:
            continue  # «un», «una», «uno»: casi siempre artículo o pronombre.
        number = Fraction(value or 0)
        slots.append(
            Slot(
                kind="quantity",
                subtype="integer",
                start=match.start(),
                end=match.end(),
                text=raw,
                form="words",
                number=number,
                value=number * multiplier,
                multiplier=multiplier,
                percent=percent,
                tail=tail,
                excluded=(
                    "word_list"
                    if value is None
                    else "year_like_short"
                    if not percent
                    and multiplier == 1
                    and (
                        word_year_cue(text, match.start(), match.end())
                        or strong_year_cue(text, match.start(), match.end())
                    )
                    else None
                ),
            )
        )
    slots.sort(key=lambda slot: slot.start)
    marked: list[Slot] = []
    for slot in slots:
        if slot.excluded is None or slot.excluded == "year_like_short":
            # Un marcador explica mejor la exclusión que la pista de año corto.
            marker = _marker_before(text, slot.start) or _marker_after(text, slot.tail or slot.end)
            slot = replace(slot, excluded=marker or slot.excluded)
        if (
            slot.kind == "quantity"
            and slot.excluded in (None, "year_like_short")
            and _MONTH_AFTER.match(text, slot.end)
        ):
            # «el seis de Noviembre»: día de una fecha que la expresión de fechas no lee.
            slot = replace(slot, excluded="date_like")
        marked.append(slot)
    return _exclude_ranges(text, marked)


_ONE_OR: Final[re.Pattern[str]] = re.compile(r"(?<![\w])(?:un|una|uno)\s+(?:o|u)\s+$", re.I)


def _exclude_ranges(text: str, slots: list[Slot]) -> list[Slot]:
    """Extremos de «entre … y …», de «de … a …» y alternativas «dos o tres»."""
    result = list(slots)
    for index in range(1, len(result)):
        first, second = result[index - 1], result[index]
        between = text[(first.tail or first.end) : second.start]
        if _BETWEEN_AND.match(between) and (
            first.excluded == "entre"
            or _ENTRE_NEAR.search(text[max(0, first.start - 60) : first.start])
        ):
            # «entre unos 300 y 500»: el primer extremo lleva otro motivo, el segundo también cae.
            result[index - 1] = replace(first, excluded=first.excluded or "entre")
            result[index] = replace(second, excluded="entre")
        elif _BETWEEN_TO.match(between) and _FROM_RE.search(text[: first.start]):
            result[index - 1] = replace(first, excluded="range")
            result[index] = replace(second, excluded="range")
        elif _BETWEEN_DASH.match(between):
            result[index - 1] = replace(first, excluded=first.excluded or "range")
            result[index] = replace(second, excluded=second.excluded or "range")
        elif _BETWEEN_OR.match(between) and first.kind == second.kind:
            result[index - 1] = replace(first, excluded=first.excluded or "alternative")
            result[index] = replace(second, excluded="alternative")
    for index, slot in enumerate(result):
        # «una o dos rondas»: el «una» no es un hueco (valor 1), pero sí una alternativa.
        if slot.excluded is None and _ONE_OR.search(text[max(0, slot.start - 12) : slot.start]):
            result[index] = replace(slot, excluded="alternative")
    return result


@dataclass(frozen=True, slots=True)
class Atoms:
    """Todo valor presente en un texto, para comprobar que uno nuevo está ausente.

    `numbers` junta cualquier número (cantidades, años, días, también los
    excluidos, con todas las lecturas posibles de los ambiguos y con y sin
    multiplicador). `daymonths` junta los pares (día, mes).
    """

    numbers: frozenset[Fraction]
    daymonths: frozenset[tuple[int, int]]


def atoms(*texts: str) -> Atoms:
    """Valores presentes en uno o más textos (tras interpretarlos)."""
    numbers: set[Fraction] = set()
    daymonths: set[tuple[int, int]] = set()
    for text in texts:
        for slot in extract(text):
            if slot.subtype == "daymonth":
                daymonths.add((slot.day, slot.month))
                numbers.add(Fraction(slot.day))
                if slot.year is not None:
                    numbers.add(Fraction(slot.year))
            else:
                numbers.update((slot.number, slot.value))
        for match in _RAW_NUMBER.finditer(text):
            raw = match.group(0)
            for reading in (raw.replace(".", "").replace(",", "."), raw.replace(",", "")):
                try:
                    numbers.add(Fraction(reading))
                except ValueError:
                    continue
            for part in re.split(r"[.,]", raw):
                if part:
                    numbers.add(Fraction(int(part)))
        for match in _WORD_RUN.finditer(text):
            for word in match.group(0).split():
                for table in (_UNIT_WORDS, _TEEN_WORDS, _TENS_WORDS, _HUNDRED_WORDS):
                    if word in table:
                        numbers.add(Fraction(table[word]))
    return Atoms(numbers=frozenset(numbers), daymonths=frozenset(daymonths))


def looks_like_year(text: str, slot: Slot) -> bool:
    """El valor de `slot` en `text` es (o parece) un año.

    Comprobación final de los datos de entrenamiento (solo cantidades). Es un año
    una fecha, un entero sin `%` con pista fuerte («el año 70», «495 a. C.») o un
    entero en cifras sin separador ni multiplicador que tiene una pista normal
    («en 711,», «(1990)») o está entre 1000 y 2100, y un número en palabras tras
    «en el», «del» o «mes de» («en el novecientos once»). Los decimales, porcentajes y
    números con separador de miles no se leen como años.
    """
    if slot.kind == "date":
        return True
    if slot.percent or slot.number.denominator != 1:
        return False
    if strong_year_cue(text, slot.start, slot.end):
        return True
    if slot.form == "words" and slot.multiplier == 1:
        return word_year_cue(text, slot.start, slot.end)
    if slot.form != "digits" or slot.group_sep or slot.multiplier != 1:
        return False
    return _year_cue(text, slot.start, slot.end) or YEAR_MIN <= slot.number <= YEAR_MAX


def is_absent(slot: Slot, present: Atoms) -> bool:
    """El valor del hueco no aparece en ningún texto de `present`."""
    if slot.subtype == "daymonth":
        return (slot.day, slot.month) not in present.daymonths
    return slot.value not in present.numbers and slot.number not in present.numbers
