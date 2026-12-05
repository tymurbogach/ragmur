"""Detector de idioma mínimo (español o inglés) sin dependencias ni modelo.

Cuenta palabras funcionales (artículos, preposiciones, pronombres) de cada
idioma. Las palabras que existen en los dos idiomas ("a", "me", "son", "he")
no figuran en las listas. Si no hay evidencia suficiente, devuelve `other` y el
llamador usa el verificador multilingüe, que es el comportamiento seguro.
"""

import re
from typing import Literal

Language = Literal["en", "es", "other"]

_WORDS = re.compile(r"[^\W\d_]+", re.UNICODE)
MIN_HITS = 2
MIN_RATIO = 2.0

_ENGLISH_WORDS = """the of and to in is are was were be been being that this these those with
    for on by as it its they them their she his her we our you your not or but which who whom
    what when where why how from into than then there here have has had do does did will
    would can could should may might must about after before over under between during
    also if so such only other more most some any all both each"""
_ENGLISH = frozenset(_ENGLISH_WORDS.split())
_SPANISH_WORDS = """el la los las un una unos unas de del al y o que en es son era eran fue
    fueron ser sido siendo este esta estos estas ese esa esos esas con para por como se su sus lo le
    les nos nuestro nuestra tu tus yo ella ellos ellas pero cual cuales quien quienes
    qué cuándo dónde cómo desde hacia entre sobre durante tras también si así solo otros
    otras más muy todo todos toda todas cada hay ha han había habían tiene tienen tenía
    puede pueden debe deben según ya"""
_SPANISH = frozenset(_SPANISH_WORDS.split())


def detect_language(text: str) -> Language:
    """Devuelve `en`, `es` u `other` según las palabras funcionales del texto."""
    words = [word.lower() for word in _WORDS.findall(text)]
    english = sum(1 for word in words if word in _ENGLISH)
    spanish = sum(1 for word in words if word in _SPANISH)
    if english >= MIN_HITS and english >= MIN_RATIO * max(spanish, 1) and english > spanish:
        return "en"
    if spanish >= MIN_HITS and spanish >= MIN_RATIO * max(english, 1) and spanish > english:
        return "es"
    return "other"
