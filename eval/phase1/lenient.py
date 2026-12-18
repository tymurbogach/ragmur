"""Corrector tolerante del ciclo G (G1) y su prueba de falsos aciertos.

La contención literal (``topk.has_gold``) da por mala una respuesta correcta que
cambia el género o el número («oscuros» frente a «oscuras») o que es más corta
que una respuesta humana de una frase. Este corrector es un programa con reglas
fijas, escritas en ``eval/results/g-2026-12-18/plan.md`` antes de medir ninguna
palanca. Se informa al lado de la contención literal, nunca en su lugar.

``check`` mide los dos correctores sobre las respuestas de producción del ciclo F y
cuántas respuestas acepta el tolerante si se emparejan con la pregunta equivocada.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections.abc import Mapping, Sequence
from typing import Any, Final

from eval.reader.scoring import contains_span, normalize_es, token_f1

SEED: Final = 20261218
MIN_LETTERS: Final = 4
LONG_GOLD_WORDS: Final = 4
SHORT_ANSWER_WORDS: Final = 2
MIN_F1: Final = 0.5
MAX_FALSE_ACCEPT: Final = 0.01
ENDING: Final = re.compile(r"(os|as|es|o|a|s)$")
# Negativas dichas con palabras en vez de `NO_INFO`. Lista fija; solo se cuentan.
VERBAL_NO: Final = re.compile(
    r"no (se )?(especifica|menciona|contiene|indica|incluye|proporciona)|no hay informaci"
    r"|no se encuentra|no (aparece|consta)"
    r"|(does not|doesn't|do not) (mention|specify|contain|provide|say)"
    r"|not (mentioned|specified|provided)|no information",
    re.IGNORECASE,
)
# Las respuestas de producción del ciclo F que hoy son la base de cada idioma.
BASELINE: Final = {"es": "answers.mlqa.4b.jsonl", "en": "answers.mlqa.4b-l.jsonl"}


def light(text: str) -> str:
    """Texto normalizado sin la terminación ligera de género y número."""
    return " ".join(
        ENDING.sub("", word) if len(word) >= MIN_LETTERS else word
        for word in normalize_es(text).split()
    )


def lenient(answer: str, golds: Sequence[str]) -> bool:
    """Acierto tolerante: contención sin género ni número, respuesta corta o F1 alto."""
    said = light(answer)
    if not said:
        return False
    for gold in golds:
        expected = light(gold)
        if contains_span(said, expected):
            return True
        long_gold = len(expected.split()) >= LONG_GOLD_WORDS
        if long_gold and len(said.split()) >= SHORT_ANSWER_WORDS and contains_span(expected, said):
            return True
    return token_f1(answer, list(golds)) >= MIN_F1


def verbal_no(answer: str) -> bool:
    """La respuesta dice con palabras que el dato no está."""
    return bool(VERBAL_NO.search(answer))


def false_accept_rate(
    answers: Sequence[str], golds: Sequence[Sequence[str]], seed: int = SEED
) -> float:
    """Parte de respuestas aceptadas al emparejarlas con la respuesta humana de otra pregunta."""
    if len(answers) != len(golds) or len(answers) < 2:
        raise ValueError("hacen falta dos o más respuestas, cada una con sus respuestas humanas")
    order = list(range(len(answers)))
    random.Random(seed).shuffle(order)
    # Rotar la permutación garantiza que ninguna respuesta se queda con su pregunta.
    partner = {order[i]: order[(i + 1) % len(order)] for i in range(len(order))}
    accepted = sum(lenient(answers[i], golds[partner[i]]) for i in range(len(answers)))
    return accepted / len(answers)


def check() -> dict[str, Any]:
    from eval.phase1 import final, topk
    from eval.phase1.final_score import RESULTS, plain

    out: dict[str, Any] = {}
    for lang, name in BASELINE.items():
        folder = final.folder(lang)
        questions = json.loads((folder / "questions.json").read_text("utf-8"))
        by_id: Mapping[str, Mapping[str, Any]] = {
            row["id"]: row for row in final.read_jsonl(folder / name)
        }
        texts: list[str] = []
        all_golds: list[list[str]] = []
        strict = tolerant = verbal = 0
        for question in questions:
            row = by_id[question["id"]]
            text = "" if row["abstained"] else plain(row["answer"] or "", lang)
            golds = [plain(gold, lang) for gold in question["golds"]]
            texts.append(text)
            all_golds.append(golds)
            hit = any(topk.has_gold(text, gold) for gold in golds)
            strict += hit
            tolerant += hit or lenient(text, golds)
            verbal += bool(text) and verbal_no(text)
        total = len(questions)
        rate = false_accept_rate(
            [t for t in texts if t], [g for t, g in zip(texts, all_golds, strict=True) if t]
        )
        out[lang] = {
            "answers": name,
            "n": total,
            "strict_percent": round(100 * strict / total, 1),
            "lenient_percent": round(100 * tolerant / total, 1),
            "verbal_no": verbal,
            "false_accept_percent": round(100 * rate, 2),
            "passes": rate <= MAX_FALSE_ACCEPT,
        }
    target = RESULTS.parent / "g-2026-12-18" / "g1-corrector.json"
    target.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", "utf-8")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["check"])
    parser.parse_args()
    sys.stdout.write(json.dumps(check(), indent=2, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
