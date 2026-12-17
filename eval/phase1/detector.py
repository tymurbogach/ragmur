"""F03: LettuceDetect como segunda llave del verificador, o solo.

Plan y puertas, escritos antes de medir: ``eval/results/f-2026-12-17/verifier-plan.md``.

    python -m eval.phase1.detector score --lang es --half A
    python -m eval.phase1.detector select --lang es
    python -m eval.phase1.detector exam --lang es      # mitad B, una lectura

Las notas por frase se guardan fuera de Git. Ningún paso imprime texto de las filas.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Literal, cast

from eval.external import memerag
from eval.external.messirve import REPO_ROOT
from eval.phase1.router_metrics import mcnemar_one_sided
from eval.phase1.topk import mcnemar_p

logger = logging.getLogger(__name__)

Lang = Literal["es", "en"]
OUT: Final = REPO_ROOT / "eval" / ".datasets" / "final" / "detector"
RESULTS: Final = REPO_ROOT / "eval" / "results" / "f-2026-12-17"
RAW: Final = Path.home() / ".local/share/ragmur/external-benchmarks/memerag"
MAX_LENGTH: Final = 4096


@dataclass(frozen=True)
class Detector:
    name: str
    repo: str
    revision: str


DETECTORS: Final[dict[Lang, tuple[Detector, ...]]] = {
    "es": (
        Detector(
            "210m",
            "KRLabsOrg/lettucedect-210m-eurobert-es-v1",
            "7698129a608994d734762a116f6ed770f27a7d24",
        ),
        Detector(
            "610m",
            "KRLabsOrg/lettucedect-610m-eurobert-es-v1",
            "ca0708200518d7a820119dfa2c06af63aaa7f25b",
        ),
    ),
    "en": (
        Detector(
            "base",
            "KRLabsOrg/lettucedect-base-modernbert-en-v1",
            "bbd77832f52f9bd87546a3924c032467921f5c34",
        ),
        Detector(
            "large",
            "KRLabsOrg/lettucedect-large-modernbert-en-v1",
            "22296c700ef0ba4ab3e5c9afffa0185caaf61e52",
        ),
    ),
}

# Plantillas de LettuceDetect (MIT): el modelo se entrenó con este formato exacto.
PASSAGE: Final = {"es": "pasaje", "en": "passage"}
QA_PROMPT: Final = {
    "es": (
        "Responde a la siguiente pregunta brevemente:\n{question}\n"
        "Ten en cuenta que tu respuesta debe basarse únicamente en los siguientes {count} "
        "pasajes:\n{context}\n"
        "Si los pasajes no contienen la información necesaria para responder a la pregunta, "
        'por favor responde con: "No se puede responder con base en los pasajes '
        'proporcionados."\nSalida: '
    ),
    "en": (
        "Briefly answer the following question:\n{question}\n"
        "Bear in mind that your response should be strictly based on the following {count} "
        "passages:\n{context}\n"
        "In case the passages do not contain the necessary information to answer the question, "
        'please reply with: "Unable to answer based on given passages."\noutput:'
    ),
}
SUMMARY_PROMPT: Final = {
    "es": "Resume el siguiente texto:\n{context}\nSalida: ",
    "en": "Summarize the following text:\n{context}\noutput:",
}


@dataclass(frozen=True)
class Baseline:
    """Verificador de producción: fichero de notas ya medidas y su umbral de verde."""

    scores: Path
    threshold: float


BASELINES: Final[dict[Lang, Baseline]] = {
    "es": Baseline(REPO_ROOT / "training/.out/q/b1-fp16/exam_memerag_es.scores.json", 0.80116),
    "en": Baseline(
        REPO_ROOT / "training/.out/m/exam-en-minicheck/exam_memerag_en.scores.json", 0.9582
    ),
}


def build_prompt(lang: Lang, premises: Sequence[str], question: str | None) -> str:
    context = "\n".join(f"{PASSAGE[lang]} {i}: {p}" for i, p in enumerate(premises, start=1))
    if question is None:
        return SUMMARY_PROMPT[lang].format(context=context)
    return QA_PROMPT[lang].format(question=question, count=len(premises), context=context)


def load_rows(lang: Lang, half: memerag.Half, *, allow_exam: bool) -> list[memerag.Sentence]:
    if lang == "es":
        return memerag.load_half(half, allow_exam=allow_exam)
    filename, sha256 = memerag.REFERENCES["memerag_en"]
    return memerag.load_half(
        half,
        allow_exam=allow_exam,
        filename=filename,
        sha256=sha256,
        split_path=memerag.EN_SPLIT_PATH,
    )


def questions_by_group(lang: Lang) -> dict[str, str]:
    out: dict[str, str] = {}
    with (RAW / f"{lang}.jsonl").open(encoding="utf-8") as stream:
        for row in map(json.loads, stream):
            out[str(row["query_id"])] = str(row["query"])
    return out


def question_for(questions: Mapping[str, str], query_id: str) -> str:
    for key in (query_id, query_id.rsplit(":", 1)[-1], query_id.rsplit("-", 1)[-1]):
        if key in questions:
            return questions[key]
    raise SystemExit(f"no encuentro la pregunta de {query_id}")


def score_rows(
    detector: Detector,
    lang: Lang,
    rows: Sequence[memerag.Sentence],
    questions: Mapping[str, str] | None,
    device: str,
) -> dict[str, float]:
    import torch
    from transformers import AutoModelForTokenClassification, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(detector.repo, revision=detector.revision)
    model = AutoModelForTokenClassification.from_pretrained(
        detector.repo, revision=detector.revision, trust_remote_code=False
    )
    model.to(device)
    model.eval()
    out: dict[str, float] = {}
    started = time.perf_counter()
    for number, row in enumerate(rows, start=1):
        question = None if questions is None else question_for(questions, row.query_id)
        encoded = tokenizer(
            build_prompt(lang, row.premises, question),
            row.hypothesis,
            truncation="only_first",
            max_length=MAX_LENGTH,
            return_tensors="pt",
        )
        answer = torch.tensor([s == 1 for s in encoded.sequence_ids(0)])
        with torch.inference_mode():
            logits = model(**encoded.to(device)).logits[0].float().cpu()
        out[row.id] = float(torch.softmax(logits, dim=-1)[answer, 1].max())
        if number % 50 == 0:
            elapsed = time.perf_counter() - started
            logger.warning("%s: %d/%d frases, %.0f s", detector.name, number, len(rows), elapsed)
    return out


def variants(lang: Lang) -> list[tuple[Detector, bool]]:
    return [(d, with_q) for d in DETECTORS[lang] for with_q in (False, True)]


def scores_path(lang: Lang, half: memerag.Half, detector: Detector, with_question: bool) -> Path:
    suffix = "question" if with_question else "plain"
    return OUT / f"{lang}.{half}.{detector.name}.{suffix}.json"


def baseline_accepts(lang: Lang, rows: Sequence[memerag.Sentence]) -> dict[str, bool]:
    baseline = BASELINES[lang]
    stored = {r["id"]: r for r in json.loads(baseline.scores.read_text("utf-8"))["rows"]}
    return {row.id: stored[row.id]["entailment"] >= baseline.threshold for row in rows}


def rates(rows: Sequence[memerag.Sentence], green: Mapping[str, bool]) -> tuple[float, float]:
    """``(falso apoyo, recall)`` en porcentaje."""
    bad = [row.id for row in rows if row.label == "not_supported"]
    good = [row.id for row in rows if row.label == "supported"]
    return (
        100 * sum(green[i] for i in bad) / len(bad),
        100 * sum(green[i] for i in good) / len(good),
    )


def decide(
    mode: str, threshold: float, scores: Mapping[str, float], base: Mapping[str, bool]
) -> dict[str, bool]:
    if mode == "double":
        return {i: base[i] and scores[i] < threshold for i in scores}
    return {i: scores[i] < threshold for i in scores}


def best_setting(
    lang: Lang,
    rows: Sequence[memerag.Sentence],
    base: Mapping[str, bool],
    candidates: Mapping[str, Mapping[str, float]],
) -> dict[str, Any]:
    """Mejor ``(variante, modo, t)`` en la mitad A según la regla del idioma."""
    base_fs, base_recall = rates(rows, base)
    best: dict[str, Any] | None = None
    best_key: tuple[float, float] = (0.0, 0.0)
    per_variant: dict[str, dict[str, Any]] = {}
    for name, scores in candidates.items():
        for mode in ("double", "alone"):
            for step in range(1, 100):
                threshold = step / 100
                fs, recall = rates(rows, decide(mode, threshold, scores, base))
                if lang == "es":
                    if recall < base_recall - 4:
                        continue
                    key = (-fs, recall)
                else:
                    if fs > base_fs:
                        continue
                    key = (recall, -fs)
                found = {
                    "variant": name,
                    "mode": mode,
                    "threshold": threshold,
                    "fs": round(fs, 1),
                    "recall": round(recall, 1),
                }
                label = f"{name} {mode}"
                previous = per_variant.get(label)
                if previous is None or key > previous["_key"]:
                    per_variant[label] = {**found, "_key": key}
                if best is None or key > best_key:
                    best, best_key = found, key
    table = [{k: v for k, v in row.items() if k != "_key"} for row in per_variant.values()]
    gain = 0.0
    if best is not None:
        gain = base_fs - best["fs"] if lang == "es" else best["recall"] - base_recall
    needed = 8 if lang == "es" else 10
    return {
        "lang": lang,
        "baseline": {"fs": round(base_fs, 1), "recall": round(base_recall, 1)},
        "best": best,
        "gain_points": round(gain, 1),
        "read_exam": best is not None and gain >= needed,
        "table": table,
    }


def exam_verdict(
    lang: Lang,
    rows: Sequence[memerag.Sentence],
    base: Mapping[str, bool],
    after: Mapping[str, bool],
) -> dict[str, Any]:
    base_fs, base_recall = rates(rows, base)
    fs, recall = rates(rows, after)
    target = "not_supported" if lang == "es" else "supported"
    ids = [row.id for row in rows if row.label == target]
    if lang == "es":
        won = sum(base[i] and not after[i] for i in ids)
        lost = sum(after[i] and not base[i] for i in ids)
        passes = base_fs - fs >= 5 and base_recall - recall <= 6
    else:
        won = sum(after[i] and not base[i] for i in ids)
        lost = sum(base[i] and not after[i] for i in ids)
        passes = recall - base_recall >= 6 and fs - base_fs <= 3
    p = mcnemar_one_sided(won, lost)
    return {
        "lang": lang,
        "n": len(rows),
        "baseline": {"fs": round(base_fs, 1), "recall": round(base_recall, 1)},
        "candidate": {"fs": round(fs, 1), "recall": round(recall, 1)},
        "won": won,
        "lost": lost,
        "p_one_sided": p,
        "p_two_sided": mcnemar_p(won, lost),
        "passes": bool(passes and p < 0.05),
    }


def selection_path(lang: Lang) -> Path:
    return RESULTS / f"verifier-{lang}-selection.json"


def run_score(lang: Lang, half: memerag.Half, device: str) -> None:
    rows = load_rows(lang, half, allow_exam=half == "B")
    questions = questions_by_group(lang)
    OUT.mkdir(parents=True, exist_ok=True)
    wanted = variants(lang)
    if half == "B":
        chosen = json.loads(selection_path(lang).read_text("utf-8"))
        if not chosen["read_exam"]:
            raise SystemExit("la mitad A no llegó a la puerta: la mitad B no se lee")
        name = chosen["best"]["variant"]
        wanted = [(d, q) for d, q in wanted if variant_name(d, q) == name]
    for detector, with_question in wanted:
        target = scores_path(lang, half, detector, with_question)
        if target.is_file():
            continue
        scores = score_rows(detector, lang, rows, questions if with_question else None, device)
        target.write_text(json.dumps(scores), "utf-8")


def variant_name(detector: Detector, with_question: bool) -> str:
    return f"{detector.name}+question" if with_question else detector.name


def run_select(lang: Lang) -> None:
    rows = load_rows(lang, "A", allow_exam=False)
    candidates = {
        variant_name(d, q): json.loads(scores_path(lang, "A", d, q).read_text("utf-8"))
        for d, q in variants(lang)
    }
    result = best_setting(lang, rows, baseline_accepts(lang, rows), candidates)
    text = json.dumps(result, indent=2) + "\n"
    selection_path(lang).write_text(text, "utf-8")
    sys.stdout.write(text)


def run_exam(lang: Lang) -> None:
    target = RESULTS / f"verifier-{lang}-exam.json"
    if target.is_file():
        raise SystemExit(f"la mitad B de {lang} ya se leyó: {target.name}")
    chosen = json.loads(selection_path(lang).read_text("utf-8"))
    if not chosen["read_exam"]:
        raise SystemExit("la mitad A no llegó a la puerta: la mitad B no se lee")
    best = chosen["best"]
    detector, with_question = next(
        (d, q) for d, q in variants(lang) if variant_name(d, q) == best["variant"]
    )
    rows = load_rows(lang, "B", allow_exam=True)
    scores = json.loads(scores_path(lang, "B", detector, with_question).read_text("utf-8"))
    base = baseline_accepts(lang, rows)
    result = exam_verdict(lang, rows, base, decide(best["mode"], best["threshold"], scores, base))
    text = json.dumps({**result, "setting": best}, indent=2) + "\n"
    target.write_text(text, "utf-8")
    sys.stdout.write(text)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.detector")
    parser.add_argument("command", choices=["score", "select", "exam"])
    parser.add_argument("--lang", choices=["es", "en"], required=True)
    parser.add_argument("--half", choices=["A", "B"], default="A")
    parser.add_argument("--device", default="cpu")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s")
    lang = cast(Lang, args.lang)
    if args.command == "score":
        run_score(lang, cast(memerag.Half, args.half), args.device)
    elif args.command == "select":
        run_select(lang)
    else:
        run_exam(lang)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
