"""Ciclo E: examen de trampas nuevo con MIRACL-es ``train`` y una combinación fija.

Construye casos con pasajes juzgados por personas, los trocea y reordena en Skynet con
los modelos reales (como NoMIRACL) y compara el corte de hoy con una regresión logística
sobre la mejor nota del reordenador y la nota del lector. Plan y puertas, fijados antes
de mirar nada, en ``eval/results/e-2026-12-20/plan.md``.

Comandos, en este orden:

- ``prepare``: casos de MIRACL-es ``train`` (portátil).
- ``rank``: trocear y reordenar (Skynet; pide ``router_remote up`` antes y ``down`` después).
- ``reader-prepare`` y ``reader-merge``: notas del lector, calculadas con
  ``eval.phase1.reader_model`` en la GPU.
- ``fit``: ajuste en NoMIRACL-es ``dev`` y listón congelado.
- ``exam``: lectura única del examen.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import logging
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Final

import numpy as np

from eval.external.messirve import REPO_ROOT
from eval.phase1 import answerability, final, nomiracl, reader, reader_model, writer_g

logger = logging.getLogger(__name__)

BENCH: Final = Path.home() / ".local/share/ragmur/external-benchmarks"
MIRACL: Final = BENCH / "miracl_es_qrels/miracl-v1.0-es"
CORPUS: Final = BENCH / "miracl_es_corpus/miracl-corpus-v1.0-es"
DATA: Final = REPO_ROOT / "eval" / ".datasets" / "fresh_traps"
RESULTS: Final = REPO_ROOT / "eval" / "results" / "e-2026-12-20"
LANG: Final = "es"
MIN_NEGATIVES: Final = 3


def normal(question: str) -> str:
    return " ".join(question.lower().split())


def kind_of(query: str) -> str:
    """Tipo por huella: par, trampa; impar, contestable."""
    return "trap" if int(hashlib.sha256(query.encode()).hexdigest(), 16) % 2 == 0 else "answerable"


def build(
    topics: Iterable[str],
    qrels: Iterable[str],
    corpus: Mapping[str, Mapping[str, str]],
    blocked: set[str],
) -> list[dict[str, Any]]:
    """Casos del plan: la trampa solo lleva pasajes juzgados no relevantes."""
    judged: dict[str, list[dict[str, Any]]] = {}
    for line in qrels:
        query, _, docid, label = line.split()
        passage = corpus[docid]
        judged.setdefault(query, []).append(
            {
                "docid": docid,
                "label": int(label),
                "title": passage["title"],
                "text": passage["text"],
            }
        )
    cases = []
    for line in topics:
        query, question = line.rstrip("\n").split("\t", 1)
        if normal(question) in blocked or query not in judged:
            continue
        passages = judged[query]
        negatives = [p for p in passages if not p["label"]]
        if len(negatives) < MIN_NEGATIVES:
            continue
        kind = kind_of(query)
        if kind == "trap":
            passages = negatives
        elif not any(p["label"] for p in passages):
            continue
        cases.append({"id": query, "kind": kind, "question": question, "passages": passages})
    return cases


def train_qrels() -> list[str]:
    return (MIRACL / "qrels" / "qrels.miracl-v1.0-es-train.tsv").read_text("utf-8").splitlines()


def train_topics() -> list[str]:
    return (MIRACL / "topics" / "topics.miracl-v1.0-es-train.tsv").read_text("utf-8").splitlines()


def passages(wanted: set[str]) -> dict[str, dict[str, str]]:
    """Pasajes del corpus de MIRACL-es por ``docid``; falla si falta alguno."""
    corpus: dict[str, dict[str, str]] = {}
    for shard in sorted(CORPUS.glob("docs-*.jsonl.gz")):
        with gzip.open(shard, "rt", encoding="utf-8") as stream:
            for row in map(json.loads, stream):
                if row["docid"] in wanted:
                    corpus[row["docid"]] = row
    missing = wanted - set(corpus)
    if missing:
        raise SystemExit(f"faltan {len(missing)} pasajes en el corpus")
    return corpus


def blocked_questions() -> set[str]:
    """Las preguntas que también están en NoMIRACL-es no cuentan como nuevas."""
    return {
        normal(case["question"]) for split in ("dev", "test") for case in final.cases(LANG, split)
    }


def prepare() -> int:
    qrels = train_qrels()
    corpus = passages({line.split()[2] for line in qrels})
    cases = build(train_topics(), qrels, corpus, blocked_questions())
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "cases.json").write_text(json.dumps(cases, ensure_ascii=False), "utf-8")
    return len(cases)


def rank() -> None:
    nomiracl.run_job("rank", DATA / "cases.json", DATA / "ranked.json")


def fresh_cases() -> list[dict[str, Any]]:
    ranked = json.loads((DATA / "ranked.json").read_text("utf-8"))
    return [{**case, "golds": []} for case in ranked if nomiracl.usable(case)]


def dev_cases() -> list[dict[str, Any]]:
    return [{**case, "golds": []} for case in final.cases(LANG, "dev")]


SOURCES: Final = {"dev": dev_cases, "fresh": fresh_cases}


def reader_prepare(out: Path) -> int:
    count = 0
    with out.open("w", encoding="utf-8") as handle:
        for which, load in SOURCES.items():
            for case in load():
                if answerability.label(case, LANG) is None:
                    continue
                texts = [str(chunk["text"]) for chunk in case["chunks"]]
                line = {"set": f"{LANG}:{which}", "id": case["id"], "question": case["question"]}
                handle.write(json.dumps({**line, "texts": texts}) + "\n")
                count += 1
    return count


def reader_merge(computed: Path) -> int:
    """Pasa las notas del lector a la caché de cada conjunto (``es.dev``, ``es.fresh``)."""
    count = 0
    for row in final.read_jsonl(computed):
        lang, _, which = str(row["set"]).partition(":")
        if which not in SOURCES:
            raise SystemExit(f"conjunto desconocido: {row['set']}")
        with reader.cache_path(lang, which).open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"id": row["id"], "scores": row["scores"]}) + "\n")
        count += 1
    return count


def rows(which: str) -> dict[str, tuple[list[float], int]]:
    """Por caso: [mejor nota del reordenador, nota del lector] y si es trampa."""
    path = reader.cache_path(LANG, which)
    scores = {row["id"]: max(row["scores"]) for row in final.read_jsonl(path)}
    out: dict[str, tuple[list[float], int]] = {}
    for case in SOURCES[which]():
        target = answerability.label(case, LANG)
        if target is None:
            continue
        best = max(float(chunk["score"]) for chunk in case["chunks"])
        out[case["id"]] = ([best, scores[case["id"]]], target)
    return out


def matched_threshold(probabilities: list[float], alarm: float) -> float:
    """Listón que avisa (probabilidad >= listón) en la parte ``alarm`` de las buenas."""
    ordered = sorted(probabilities, reverse=True)
    count = round(alarm * len(ordered))
    return ordered[count - 1] if count else ordered[0] + 1e-9


def cut_alarm(data: Mapping[str, tuple[list[float], int]]) -> float:
    good = [f for f, t in data.values() if t == 0]
    return sum(f[0] < writer_g.CUTS[LANG] for f in good) / len(good)


def fit() -> dict[str, Any]:
    data = rows("dev")
    x = np.asarray([f for f, _ in data.values()])
    y = np.asarray([t for _, t in data.values()], dtype=float)
    mean, scale, weights = answerability.fit_logistic(x, y)
    model: dict[str, Any] = {
        "features": ["best", "reader"],
        "mean": mean.tolist(),
        "scale": scale.tolist(),
        "weights": weights.tolist(),
        "fit": "NoMIRACL-es dev",
        "fit_cases": {"traps": int(y.sum()), "good": int(len(y) - y.sum())},
        "reader": [reader_model.MODEL, reader_model.REVISION],
    }
    alarm = cut_alarm(data)
    good = [answerability.probability(model, f) for f, t in data.values() if t == 0]
    model["threshold"] = matched_threshold(good, alarm)
    model["matched_false_alarm_percent"] = round(100 * alarm, 2)
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "combo-fit.json").write_text(json.dumps(model, indent=2) + "\n", "utf-8")
    return model


def exam() -> dict[str, Any]:
    model = json.loads((RESULTS / "combo-fit.json").read_text("utf-8"))
    data = rows("fresh")
    cut = answerability.under(writer_g.CUTS[LANG])
    alarm = cut_alarm(data)
    good = [f for f, t in data.values() if t == 0]
    matched = matched_threshold([answerability.probability(model, f) for f in good], alarm)
    reader_alone = reader.threshold_at([f[1] for f in good], alarm)
    out = {
        "cases": {
            "traps": sum(t for _, t in data.values()),
            "good": len(good),
        },
        "cut_false_alarm_percent": round(100 * alarm, 2),
        "frozen": answerability.compare(data, cut, answerability.over(model, model["threshold"])),
        "same_false_alarm": answerability.compare(data, cut, answerability.over(model, matched)),
        "reader_alone_same_false_alarm": answerability.compare(
            data, cut, reader.below(reader_alone)
        ),
    }
    (RESULTS / "combo-exam.json").write_text(json.dumps(out, indent=2) + "\n", "utf-8")
    return out


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.fresh_traps")
    choices = ("prepare", "rank", "reader-prepare", "reader-merge", "fit", "exam")
    parser.add_argument("command", choices=choices)
    parser.add_argument("--file", type=Path, help="fichero del lector (preparado o calculado)")
    args = parser.parse_args()
    if args.command in ("reader-prepare", "reader-merge") and args.file is None:
        parser.error("los comandos del lector piden --file")
    result: Any
    if args.command == "prepare":
        result = {"cases": prepare()}
    elif args.command == "rank":
        rank()
        result = {"usable": len(fresh_cases())}
    elif args.command == "reader-prepare":
        result = {"prepared": reader_prepare(args.file)}
    elif args.command == "reader-merge":
        result = {"merged": reader_merge(args.file)}
    elif args.command == "fit":
        result = fit()
    else:
        result = exam()
    sys.stdout.write(json.dumps(result, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
