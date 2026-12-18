"""Notas del marcador del ciclo F (S1 a S5 y S8) y comparación pareada antes/después.

``score --system before`` puntúa un sistema: escribe el resumen en
``eval/results/f-2026-12-17/`` y el resultado caso a caso en ``eval/.datasets/final/``.
``compare before after`` cruza dos sistemas ya puntuados caso a caso.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from eval.external.messirve import REPO_ROOT
from eval.nli_run import wilson_interval
from eval.phase1 import final, topk
from eval.phase1.lenient import lenient
from eval.phase1.topk import mcnemar_p
from eval.reader.scoring import token_f1

RESULTS: Final = REPO_ROOT / "eval" / "results" / "f-2026-12-17"
CITATION: Final = re.compile(r"\[\d+(?:\s*,\s*\d+)*\]")
ENGLISH_ARTICLES: Final = re.compile(r"\b(a|an|the)\b")

Outcomes = dict[str, dict[str, Any]]
Warner = Callable[[Mapping[str, Any]], bool]


def cut_warner(cut: float) -> Warner:
    from ragmur_answer.client.core import Chunk
    from ragmur_answer.generation.evidence import is_weak

    def warned(case: Mapping[str, Any]) -> bool:
        chunks = [Chunk("", "", "", {}, "", c["score"], "reranker") for c in case["chunks"]]
        return bool(is_weak(chunks, cut))

    return warned


@dataclass(frozen=True)
class System:
    writer: str
    warner: Callable[[], Warner]


SYSTEMS: Final[dict[str, System]] = {
    "before": System(writer="4b", warner=lambda: cut_warner(0.75)),
    # Solo para comparar MLQA-en: el aviso de `after` se mide en `eval.phase1.doubt`.
    "after": System(writer="4b-r", warner=lambda: cut_warner(1.75)),
}


def plain(text: str, lang: str) -> str:
    """Quita las marcas de cita y, en inglés, los artículos (como hace SQuAD)."""
    text = CITATION.sub(" ", text)
    return ENGLISH_ARTICLES.sub(" ", text.lower()) if lang == "en" else text


def mlqa_outcomes(
    questions: Sequence[Mapping[str, Any]], answers: Sequence[Mapping[str, Any]], lang: str
) -> Outcomes:
    by_id = {row["id"]: row for row in answers}
    missing = [q["id"] for q in questions if q["id"] not in by_id]
    if missing:
        raise SystemExit(f"faltan {len(missing)} respuestas de MLQA-{lang}")
    out: Outcomes = {}
    for question in questions:
        row = by_id[question["id"]]
        text = plain(row["answer"] or "", lang)
        golds = [plain(gold, lang) for gold in question["golds"]]
        out[question["id"]] = {
            "answered": not row["abstained"],
            "correct": any(topk.has_gold(text, gold) for gold in golds),
            "lenient": not row["abstained"] and lenient(text, golds),
            "f1": token_f1(text, golds),
            "seconds": row["seconds"],
        }
    return out


def nomiracl_outcomes(
    cases: Sequence[Mapping[str, Any]], answers: Sequence[Mapping[str, Any]], warned: Warner
) -> Outcomes:
    by_id = {row["id"]: row for row in answers}
    missing = [case["id"] for case in cases if case["id"] not in by_id]
    if missing:
        raise SystemExit(f"faltan {len(missing)} respuestas de NoMIRACL")
    out: Outcomes = {}
    for case in cases:
        row = by_id[case["id"]]
        answered = not row["abstained"]
        warning = answered and warned(case)
        out[case["id"]] = {
            "kind": case["kind"],
            "answered": answered,
            "warned": warning,
            "cited_relevant": bool(row["cited_relevant"]),
            "unwarned": answered and not warning,
        }
    return out


def share(count: int, total: int) -> dict[str, Any]:
    low, high = (wilson_interval(count, total) if total else None) or (0.0, 0.0)
    return {
        "count": count,
        "n": total,
        "percent": round(100 * count / total, 1) if total else None,
        "ci95": [round(100 * low, 1), round(100 * high, 1)],
    }


def percentile(values: Sequence[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, math.ceil(q * len(ordered)) - 1)]


def summarize_mlqa(outcomes: Outcomes) -> dict[str, Any]:
    rows = list(outcomes.values())
    seconds = [row["seconds"] for row in rows]
    return {
        "containment": share(sum(row["correct"] for row in rows), len(rows)),
        "lenient": share(sum(row["correct"] or row["lenient"] for row in rows), len(rows)),
        "answered": share(sum(row["answered"] for row in rows), len(rows)),
        "mean_f1": round(statistics.fmean(row["f1"] for row in rows), 4),
        "p50_seconds": round(percentile(seconds, 0.50), 2),
        "p95_seconds": round(percentile(seconds, 0.95), 2),
    }


def summarize_nomiracl(outcomes: Outcomes) -> dict[str, Any]:
    traps = [row for row in outcomes.values() if row["kind"] == "trap"]
    good = [
        row
        for row in outcomes.values()
        if row["kind"] != "trap" and row["answered"] and row["cited_relevant"]
    ]
    answerable = [row for row in outcomes.values() if row["kind"] != "trap"]
    return {
        "traps_answered": share(sum(row["answered"] for row in traps), len(traps)),
        "traps_unwarned": share(sum(row["unwarned"] for row in traps), len(traps)),
        "false_alarms": share(sum(row["warned"] for row in good), len(good)),
        "answerable_citing_relevant": share(len(good), len(answerable)),
    }


def paired_flag(before: Outcomes, after: Outcomes, key: str, ids: Sequence[str]) -> dict[str, Any]:
    turned_on = sum(not before[i][key] and after[i][key] for i in ids)
    turned_off = sum(before[i][key] and not after[i][key] for i in ids)
    return {
        "n": len(ids),
        "before": sum(before[i][key] for i in ids),
        "after": sum(after[i][key] for i in ids),
        "turned_on": turned_on,
        "turned_off": turned_off,
        "p": mcnemar_p(turned_on, turned_off),
    }


def compare_outcomes(name: str, before: Outcomes, after: Outcomes) -> dict[str, Any]:
    if before.keys() != after.keys():
        raise SystemExit(f"{name}: los dos sistemas no tienen los mismos casos")
    ids = sorted(before)
    if name.endswith("mlqa"):
        diffs = [after[i]["f1"] - before[i]["f1"] for i in ids]
        error = statistics.stdev(diffs) / math.sqrt(len(diffs)) if len(diffs) > 1 else 0.0
        mean = statistics.fmean(diffs)
        return {
            "correct": paired_flag(before, after, "correct", ids),
            "answered": paired_flag(before, after, "answered", ids),
            "f1_diff": round(mean, 4),
            "f1_diff_ci95": [round(mean - 1.96 * error, 4), round(mean + 1.96 * error, 4)],
        }
    traps = [i for i in ids if before[i]["kind"] == "trap"]
    rest = [i for i in ids if before[i]["kind"] != "trap"]
    return {
        "traps_answered": paired_flag(before, after, "answered", traps),
        "traps_unwarned": paired_flag(before, after, "unwarned", traps),
        "warned_on_answerable": paired_flag(before, after, "warned", rest),
    }


def exam_name(lang: str, which: str) -> str:
    return f"{lang}-{which}"


def score(system: str, sets: Sequence[tuple[str, str]]) -> None:
    spec = SYSTEMS[system]
    summary: dict[str, Any] = {"system": system, "writer": spec.writer, "exams": {}}
    for lang, which in sets:
        answers = final.read_jsonl(final.answers_path(lang, which, spec.writer))
        if which == "mlqa":
            questions = json.loads((final.folder(lang) / "questions.json").read_text("utf-8"))
            outcomes = mlqa_outcomes(questions, answers, lang)
            figures = summarize_mlqa(outcomes)
        else:
            outcomes = nomiracl_outcomes(final.cases(lang, which), answers, spec.warner())
            figures = summarize_nomiracl(outcomes)
        name = exam_name(lang, which)
        summary["exams"][name] = figures
        dump = final.DATA / "scores" / f"{system}.{name}.json"
        dump.parent.mkdir(parents=True, exist_ok=True)
        dump.write_text(json.dumps(outcomes), "utf-8")
    text = json.dumps(summary, indent=2, ensure_ascii=False) + "\n"
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"{system}.json").write_text(text, "utf-8")
    sys.stdout.write(text)


def compare(before: str, after: str, sets: Sequence[tuple[str, str]]) -> None:
    out: dict[str, Any] = {}
    for lang, which in sets:
        name = exam_name(lang, which)
        loaded = [
            json.loads((final.DATA / "scores" / f"{s}.{name}.json").read_text("utf-8"))
            for s in (before, after)
        ]
        out[name] = compare_outcomes(name, loaded[0], loaded[1])
    text = json.dumps(out, indent=2) + "\n"
    (RESULTS / f"{before}-vs-{after}.json").write_text(text, "utf-8")
    sys.stdout.write(text)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.final_score")
    commands = parser.add_subparsers(dest="command", required=True)
    scoring = commands.add_parser("score")
    scoring.add_argument("--system", choices=sorted(SYSTEMS), required=True)
    scoring.add_argument("--sets", nargs="+", required=True)
    comparing = commands.add_parser("compare")
    comparing.add_argument("before")
    comparing.add_argument("after")
    comparing.add_argument("--sets", nargs="+", required=True)
    args = parser.parse_args()
    if args.command == "score":
        score(args.system, final.pairs(args.sets))
    else:
        compare(args.before, args.after, final.pairs(args.sets))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
