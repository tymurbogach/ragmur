"""Ciclo N: un modelo propio que dice si un fragmento contesta a la pregunta.

Ajuste fino puntual del reordenador de producción con las etiquetas humanas de MIRACL-es
``train``. El modelo nuevo no ordena nada: solo puntúa los 5 fragmentos que ya elige
producción, y su mejor nota sustituye a la del reordenador en el aviso de trampas. Plan,
receta y puertas, fijados antes de entrenar, en ``eval/results/n-2026-12-20/plan.md``.

Comandos, en este orden:

- ``split``: reparte las preguntas en entrenamiento, validación y examen (portátil).
- ``prepare``: pares de entrenamiento y validación, y casos que hay que puntuar.
- En Skynet, ``training/answerable_model.py all`` entrena y puntúa.
- ``gate``: puerta de validación y listón congelado en NoMIRACL-es ``dev``.
- ``exam``: lectura única del examen.
- ``confirm``: NoMIRACL-es ``test``, decidido después de que la puerta no pasara.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any, Final
from uuid import NAMESPACE_OID, uuid4, uuid5

from eval.external.messirve import REPO_ROOT
from eval.phase1 import answerability, final, fresh_traps, panel, reader, writer_g
from eval.phase1.search_ext_data import passage_text
from training import answerable_model

logger = logging.getLogger(__name__)

DATA: Final = REPO_ROOT / "eval" / ".datasets" / "answerable"
RESULTS: Final = REPO_ROOT / "eval" / "results" / "n-2026-12-20"
LANG: Final = "es"
SALT: Final = "ciclo-n:"
BUCKETS: Final = 20
TRAIN_BELOW: Final = 10
VALIDATION_BELOW: Final = 13
# Las mismas medidas de troceado que producción (`ragmur.core.config.Settings`).
CHUNK_SIZE: Final = 800
CHUNK_OVERLAP: Final = 120
MARGIN: Final = 5.0
ALARM_SLACK: Final = 2.0
ALPHA: Final = 0.05
CHECK_CASES: Final = 5
# Conjuntos que se puntúan con el modelo nuevo; ``check`` solo con el base.
CASE_SETS: Final = ("val", "exam", "dev", "nomtest", "sel", "trap")

Row = tuple[list[float], int]


def fold_of(query: str) -> str:
    """Parte de una pregunta por su huella con sal: no depende de ``kind_of``."""
    bucket = int(hashlib.sha256((SALT + query).encode()).hexdigest(), 16) % BUCKETS
    if bucket < TRAIN_BELOW:
        return "train"
    return "validation" if bucket < VALIDATION_BELOW else "exam"


def chunks_of(title: str, text: str) -> list[str]:
    """Trozos de un pasaje con el troceador real, como en ``nomiracl_jobs rank``."""
    from ragmur.ingestion.chunker import split_document
    from ragmur.ingestion.extractors.core import ExtractionResult, Fragment

    full = passage_text(title, text)
    document = split_document(
        ExtractionResult([Fragment(full, {"type": "offset", "start": 0, "end": len(full)})]),
        uuid5(NAMESPACE_OID, full),
        uuid4(),
        None,
        size=CHUNK_SIZE,
        overlap=CHUNK_OVERLAP,
    )
    return [chunk.text for chunk in document.chunks]


def judged(qrels: Iterable[str]) -> dict[str, list[tuple[str, int]]]:
    """Pasajes juzgados de cada pregunta: ``docid`` y etiqueta humana."""
    out: dict[str, list[tuple[str, int]]] = {}
    for line in qrels:
        query, _, docid, label = line.split()
        out.setdefault(query, []).append((docid, int(label)))
    return out


def questions(topics: Iterable[str], blocked: set[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in topics:
        query, question = line.rstrip("\n").split("\t", 1)
        if fresh_traps.normal(question) not in blocked:
            out[query] = question
    return out


def pairs(
    asked: Mapping[str, str],
    labels: Mapping[str, list[tuple[str, int]]],
    corpus: Mapping[str, Mapping[str, str]],
    fold: str,
    pieces: Callable[[str, str], list[str]] = chunks_of,
) -> list[dict[str, Any]]:
    """Pares de una parte con su etiqueta humana.

    Solo pasajes que el troceador deja en un trozo: el texto es el que verá el modelo en
    producción y la etiqueta es limpia. Los largos se quitan con las dos etiquetas, para
    que «sin título» no sea un atajo hacia «no contesta».
    """
    out = []
    for query, question in asked.items():
        if fold_of(query) != fold:
            continue
        for docid, label in labels.get(query, []):
            passage = corpus[docid]
            found = pieces(passage["title"], passage["text"])
            if len(found) != 1:
                continue
            row = {"id": f"{query}#{docid}", "docid": docid, "question": question}
            out.append(row | {"text": found[0], "label": label})
    return out


def fresh_in(fold: str) -> list[dict[str, Any]]:
    return [case for case in fresh_traps.fresh_cases() if fold_of(case["id"]) == fold]


def case_sources() -> dict[str, Callable[[], list[dict[str, Any]]]]:
    return {
        "val": lambda: fresh_in("validation"),
        "exam": lambda: fresh_in("exam"),
        "dev": fresh_traps.dev_cases,
        "nomtest": lambda: [{**case, "golds": []} for case in final.cases(LANG, "test")],
        "sel": lambda: panel.cases(LANG, "sel"),
        "trap": lambda: panel.cases(LANG, "trap"),
    }


def split() -> dict[str, Any]:
    """Reparto fijo de las preguntas y su tamaño, para guardarlo antes de entrenar."""
    asked = questions(fresh_traps.train_topics(), fresh_traps.blocked_questions())
    labels = judged(fresh_traps.train_qrels())
    folds: dict[str, list[str]] = {"train": [], "validation": [], "exam": []}
    for query in sorted(asked):
        if query in labels:
            folds[fold_of(query)].append(query)
    cases = {
        fold: dict(Counter(case["kind"] for case in fresh_in(fold)))
        for fold in ("validation", "exam")
    }
    out = {
        "salt": SALT,
        "buckets": BUCKETS,
        "rule": f"train < {TRAIN_BELOW} <= validation < {VALIDATION_BELOW} <= exam",
        "questions": {fold: len(ids) for fold, ids in folds.items()},
        "ranked_cases": cases,
        "folds": folds,
    }
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "split.json").write_text(json.dumps(out, indent=1) + "\n", "utf-8")
    return {key: value for key, value in out.items() if key != "folds"}


def write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> int:
    count = 0
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            count += 1
    return count


def case_line(which: str, case: Mapping[str, Any]) -> dict[str, Any]:
    texts = [str(chunk["text"]) for chunk in case["chunks"]]
    return {"set": which, "id": case["id"], "question": case["question"], "texts": texts}


def prepare() -> dict[str, Any]:
    asked = questions(fresh_traps.train_topics(), fresh_traps.blocked_questions())
    labels = judged(fresh_traps.train_qrels())
    corpus = fresh_traps.passages({docid for found in labels.values() for docid, _ in found})
    train_rows = pairs(asked, labels, corpus, "train")
    validation = pairs(asked, labels, corpus, "validation")
    DATA.mkdir(parents=True, exist_ok=True)
    out: dict[str, Any] = {
        "train": write_jsonl(DATA / "train.jsonl", train_rows),
        "train_positives": sum(row["label"] for row in train_rows),
        "pairs": write_jsonl(DATA / "pairs.jsonl", validation),
        "pairs_positives": sum(row["label"] for row in validation),
    }
    judged_pairs = sum(len(labels[q]) for q in asked if q in labels and fold_of(q) == "train")
    out["train_judged"] = judged_pairs
    # Mismo texto, juzgado para otra pregunta: no filtra la etiqueta, pero se informa.
    trained = {str(row["docid"]) for row in train_rows}
    nomiracl = {
        line.split()[2]
        for path in sorted((fresh_traps.BENCH / "nomiracl_es" / "qrels").glob("*.tsv"))
        for line in path.read_text("utf-8").splitlines()
        if line.strip()
    }
    out["train_passages_also_in_nomiracl"] = len(trained & nomiracl)
    lines = []
    for which, load in case_sources().items():
        kept = [case for case in load() if answerability.label(case, LANG) is not None]
        lines += [case_line(which, case) for case in kept]
        out[f"cases_{which}"] = len(kept)
    out["cases"] = write_jsonl(DATA / "cases.jsonl", lines)
    check = [case_line("check", case) for case in fresh_in("validation")[:CHECK_CASES]]
    out["check"] = write_jsonl(DATA / "check.jsonl", check)
    return out


def scored(path: Path) -> dict[tuple[str, str], list[float]]:
    return {(row["set"], row["id"]): row["scores"] for row in final.read_jsonl(path)}


def rows(which: str, scores: Mapping[tuple[str, str], list[float]]) -> dict[str, Row]:
    """Por caso: [mejor nota del reordenador, mejor nota del modelo nuevo] y si es trampa."""
    out: dict[str, Row] = {}
    for case in case_sources()[which]():
        target = answerability.label(case, LANG)
        if target is None:
            continue
        best = max(float(chunk["score"]) for chunk in case["chunks"])
        out[case["id"]] = ([best, max(scores[(which, case["id"])])], target)
    return out


def cut_alarm(data: Mapping[str, Row]) -> float:
    good = [f for f, t in data.values() if t == 0]
    return sum(f[0] < writer_g.CUTS[LANG] for f in good) / len(good)


def same_alarm(data: Mapping[str, Row]) -> dict[str, Any]:
    """Corte de hoy frente al modelo nuevo con la misma falsa alarma en estos casos."""
    alarm = cut_alarm(data)
    threshold = reader.threshold_at([f[1] for f, t in data.values() if t == 0], alarm)
    out = answerability.compare(
        data, answerability.under(writer_g.CUTS[LANG]), reader.below(threshold)
    )
    return {"threshold": threshold, **out}


def gain(result: Mapping[str, Any], key: str) -> float:
    part = result[key]
    return float(part["after_percent"]) - float(part["before_percent"])


def wins(result: Mapping[str, Any]) -> bool:
    """Más trampas avisadas, al menos ``MARGIN`` puntos y con McNemar a favor."""
    part = result["traps_warned"]
    return (
        gain(result, "traps_warned") >= MARGIN
        and part["gained"] > part["lost"]
        and part["p"] < ALPHA
    )


def gate() -> dict[str, Any]:
    """Puerta antes del examen y listón congelado en NoMIRACL-es ``dev``."""
    work = DATA / "out"
    chosen = json.loads((work / "select.json").read_text("utf-8"))
    scores = scored(work / "scores.jsonl")
    checks = scored(work / "check.scores.jsonl")
    drift = 0.0
    for case in fresh_in("validation")[:CHECK_CASES]:
        mine = checks[("check", case["id"])]
        production = [float(chunk["score"]) for chunk in case["chunks"]]
        drift = max(drift, *(abs(a - b) for a, b in zip(mine, production, strict=True)))
    out: dict[str, Any] = {
        "select": chosen,
        "base_check_max_difference": drift,
        "validation": {},
    }
    for which in ("val", "dev"):
        result = same_alarm(rows(which, scores))
        result["gain_points"] = round(gain(result, "traps_warned"), 1)
        out["validation"][which] = result
    out["passed"] = all(r["gain_points"] >= MARGIN for r in out["validation"].values())
    dev = rows("dev", scores)
    alarm = cut_alarm(dev)
    out["threshold"] = reader.threshold_at([f[1] for f, t in dev.values() if t == 0], alarm)
    out["matched_false_alarm_percent"] = round(100 * alarm, 2)
    out["model"] = {
        "base": [answerable_model.BASE, answerable_model.BASE_REVISION],
        "epoch": chosen["chosen"],
    }
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "fit.json").write_text(json.dumps(out, indent=2) + "\n", "utf-8")
    return out


def verdict(data: Mapping[str, Row], mlqa: Mapping[str, Row], threshold: float) -> dict[str, Any]:
    """Puertas del examen: misma falsa alarma, listón congelado y MLQA sin daño."""
    cut = answerability.under(writer_g.CUTS[LANG])
    frozen = reader.below(threshold)
    traps = sum(t for _, t in data.values())
    out: dict[str, Any] = {
        "cases": {"traps": traps, "good": len(data) - traps},
        "threshold": threshold,
        "frozen": answerability.compare(data, cut, frozen),
        "same_false_alarm": same_alarm(data),
        "mlqa_frozen": answerability.compare(mlqa, cut, frozen),
    }
    frozen_ok = wins(out["frozen"]) and gain(out["frozen"], "false_alarm") <= ALARM_SLACK
    out["gates"] = {
        "same_false_alarm": wins(out["same_false_alarm"]),
        "frozen": frozen_ok,
        "mlqa_false_alarm": gain(out["mlqa_frozen"], "false_alarm") <= ALARM_SLACK,
    }
    out["passed"] = all(out["gates"].values())
    return out


def mlqa_rows(scores: Mapping[tuple[str, str], list[float]]) -> dict[str, Row]:
    return {**rows("sel", scores), **rows("trap", scores)}


def exam() -> dict[str, Any]:
    fit = json.loads((RESULTS / "fit.json").read_text("utf-8"))
    if not fit["passed"]:
        raise SystemExit("la puerta de validación no pasó: el examen no se abre")
    scores = scored(DATA / "out" / "scores.jsonl")
    out = verdict(rows("exam", scores), mlqa_rows(scores), float(fit["threshold"]))
    test = rows("nomtest", scores)
    cut = answerability.under(writer_g.CUTS[LANG])
    out["nomtest_frozen"] = answerability.compare(test, cut, reader.below(out["threshold"]))
    out["nomtest_same_false_alarm"] = same_alarm(test)
    (RESULTS / "exam.json").write_text(json.dumps(out, indent=2) + "\n", "utf-8")
    return out


def confirm() -> dict[str, Any]:
    """Confirmación decidida por Tymur: NoMIRACL-es ``test`` con el listón de ``fit.json``.

    Corre aunque la puerta de validación no pasara; el examen de MIRACL-es sigue cerrado.
    """
    fit = json.loads((RESULTS / "fit.json").read_text("utf-8"))
    scores = scored(DATA / "out" / "scores.jsonl")
    mlqa = mlqa_rows(scores)
    out = verdict(rows("nomtest", scores), mlqa, float(fit["threshold"]))
    # Sin puerta, añadido tras la primera lectura: trampas de MLQA a igual falsa alarma.
    out["mlqa_same_false_alarm"] = same_alarm(mlqa)
    (RESULTS / "confirm.json").write_text(json.dumps(out, indent=2) + "\n", "utf-8")
    return out


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.answerable")
    parser.add_argument("command", choices=("split", "prepare", "gate", "exam", "confirm"))
    args = parser.parse_args()
    commands: dict[str, Callable[[], dict[str, Any]]] = {
        "split": split,
        "prepare": prepare,
        "gate": gate,
        "exam": exam,
        "confirm": confirm,
    }
    sys.stdout.write(json.dumps(commands[args.command](), indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
