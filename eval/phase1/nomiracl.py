"""Mide cuántas veces `answer` contesta cuando la respuesta no está en los textos.

Usa NoMIRACL-es: preguntas con 10 pasajes que personas nativas marcaron como
relevantes o no. En las `trap` ningún pasaje es relevante y lo correcto es NO_INFO.
Reglas y puertas: `eval/results/u-2026-12-16/plan.md`.

Órdenes: ``prepare``, ``up``, ``rank``, ``ollama``, ``tunnel``, ``generate``,
``verify``, ``report``, ``warn``, ``down``.
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import json
import logging
import statistics
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from eval.external.messirve import REPO_ROOT
from eval.nli_run import wilson_interval
from eval.phase1 import router_remote as remote
from eval.phase1 import topk

logger = logging.getLogger(__name__)

SOURCE: Final = Path.home() / ".local/share/ragmur/external-benchmarks/nomiracl_es"
DATA: Final = REPO_ROOT / "eval" / ".datasets" / "nomiracl"
RESULTS: Final = REPO_ROOT / "eval" / "results" / "u-2026-12-16"
PROMPTS: Final = RESULTS / "prompts"
BASE_PROMPT: Final = "base"
KINDS: Final = {"trap": "non_relevant", "answerable": "relevant"}
NLI_MODEL: Final = "/app/models/verifiers/es-b1-epoch1"


def build_cases(
    kind: str,
    topics: Iterable[str],
    qrels: Iterable[str],
    corpus: Mapping[str, Mapping[str, str]],
) -> list[dict[str, Any]]:
    """Une preguntas, juicios y pasajes. Los ficheros vienen en formato TREC."""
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
        passages = judged[query]
        relevant = any(p["label"] for p in passages)
        if relevant != (kind == "answerable"):
            raise ValueError(f"los juicios de {query} no corresponden a {kind}")
        cases.append({"id": query, "kind": kind, "question": question, "passages": passages})
    return cases


def usable(case: Mapping[str, Any]) -> bool:
    """Una pregunta contestable solo sirve si le llega algún fragmento relevante."""
    return case["kind"] == "trap" or any(chunk["label"] for chunk in case["chunks"])


def summarize(
    answers: Sequence[Mapping[str, Any]], verdicts: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    """Cifras por tipo de pregunta. `verdicts` puede estar vacío."""

    def share(count: int, total: int) -> dict[str, Any]:
        interval = wilson_interval(count, total) if total else None
        low, high = interval or (0.0, 0.0)
        return {
            "count": count,
            "percent": round(100 * count / total, 1) if total else None,
            "ci95": [round(100 * low, 1), round(100 * high, 1)],
        }

    summary: dict[str, Any] = {}
    for kind in KINDS:
        rows = [row for row in answers if row["kind"] == kind]
        answered = [row for row in rows if not row["abstained"]]
        n = len(rows)
        out: dict[str, Any] = {
            "n": n,
            "answered": share(len(answered), n),
            "p50_seconds": round(statistics.median(row["seconds"] for row in rows), 2)
            if rows
            else None,
        }
        if kind == "answerable":
            out["answered_citing_relevant"] = share(
                sum(row["cited_relevant"] for row in answered), n
            )
        checked = [verdicts[row["id"]] for row in answered if row["id"] in verdicts]
        if checked:
            if len(checked) != len(answered):
                raise ValueError(f"faltan veredictos en {kind}")
            ok = [item["verdicts"] for item in checked if item["status"] == "ok"]
            green = sum(bool(v) and all(x == "supported" for x in v) for v in ok)
            kept = sum(bool(v) and all(x in ("supported", "weak") for x in v) for v in ok)
            out["verifier"] = {
                "rejected": share(len(checked) - len(ok), len(checked)),
                "all_supported": share(green, len(checked)),
                "all_supported_or_weak": share(kept, len(checked)),
                "any_supported": share(sum("supported" in v for v in ok), len(checked)),
            }
        summary[kind] = out
    return summary


def apply_cut(
    answers: Iterable[Mapping[str, Any]], ranked: Iterable[Mapping[str, Any]], cut: float
) -> list[dict[str, Any]]:
    """Las mismas respuestas, con abstención si ningún fragmento llega a la nota `cut`."""
    top = {case["id"]: max(chunk["score"] for chunk in case["chunks"]) for case in ranked}
    return [
        {**row, "abstained": True, "cited_relevant": False} if top[row["id"]] < cut else dict(row)
        for row in answers
    ]


def warning_rates(
    answers: Iterable[Mapping[str, Any]], ranked: Iterable[Mapping[str, Any]], cut: float
) -> dict[str, Any]:
    """En cuántas respuestas saltaría `weak_evidence`, con la función de producción."""
    from ragmur_answer.client.core import Chunk
    from ragmur_answer.generation.evidence import is_weak

    weak = {
        case["id"]: is_weak(
            [Chunk("", "", "", {}, "", c["score"], "reranker") for c in case["chunks"]], cut
        )
        for case in ranked
    }
    groups: dict[str, list[bool]] = {"trap": [], "answerable_citing_relevant": []}
    for row in answers:
        if row["abstained"]:
            continue
        if row["kind"] == "trap":
            groups["trap"].append(bool(weak[row["id"]]))
        elif row["cited_relevant"]:
            groups["answerable_citing_relevant"].append(bool(weak[row["id"]]))
    out: dict[str, Any] = {"cut": cut}
    for name, flags in groups.items():
        low, high = (wilson_interval(sum(flags), len(flags)) if flags else None) or (0.0, 0.0)
        out[name] = {
            "answered": len(flags),
            "warned": sum(flags),
            "percent": round(100 * sum(flags) / len(flags), 1) if flags else None,
            "ci95": [round(100 * low, 1), round(100 * high, 1)],
        }
    return out


def path(split: str, name: str) -> Path:
    return DATA / f"{split}.{name}"


def prepare(split: str) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    with gzip.open(SOURCE / "corpus.jsonl.gz", "rt", encoding="utf-8") as stream:
        corpus = {row["docid"]: row for row in map(json.loads, stream)}
    cases: list[dict[str, Any]] = []
    for kind, subset in KINDS.items():
        with (
            (SOURCE / "topics" / f"{split}.{subset}.tsv").open(encoding="utf-8") as topics,
            (SOURCE / "qrels" / f"{split}.{subset}.tsv").open(encoding="utf-8") as qrels,
        ):
            cases += build_cases(kind, topics, qrels, corpus)
    path(split, "cases.json").write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
    sys.stdout.write(f"{split}: {len(cases)} preguntas\n")


def run_job(job: str, source: Path, target: Path) -> None:
    """Corre un trabajo de `nomiracl_jobs` dentro del contenedor de cálculo."""
    remote.copy_code()
    remote.put(source, "/tmp/data/job-in.json")
    remote.docker(
        "exec", "-e", f"NLI_MODEL={NLI_MODEL}", remote.API, remote.PYTHON,
        "-m", "eval.phase1.nomiracl_jobs", job, "/tmp/data/job-in.json", "/tmp/data/job-out.json",
        timeout=3600,
    )  # fmt: skip
    done = subprocess.run(
        ["ssh", remote.HOST, "docker", "exec", remote.API, "cat", "/tmp/data/job-out.json"],
        capture_output=True,
        check=True,
        timeout=300,
    )
    target.write_bytes(done.stdout)


def rank(split: str) -> None:
    run_job("rank", path(split, "cases.json"), path(split, "ranked.json"))
    ranked = json.loads(path(split, "ranked.json").read_text(encoding="utf-8"))
    for kind in KINDS:
        group = [case for case in ranked if case["kind"] == kind]
        kept = sum(usable(case) for case in group)
        sys.stdout.write(f"{kind}: {kept} de {len(group)} preguntas utilizables\n")


def system_prompt(name: str) -> str:
    from ragmur_answer.generation.prompt import SYSTEM_PROMPT

    if name == BASE_PROMPT:
        return SYSTEM_PROMPT
    return (PROMPTS / f"{name}.txt").read_text(encoding="utf-8").strip()


async def generate_answers(split: str, prompt: str) -> None:
    from ragmur_answer.client.core import Chunk
    from ragmur_answer.core.config import LLMSettings
    from ragmur_answer.generation import prompt as prompt_module
    from ragmur_answer.generation.generator import generate

    setattr(prompt_module, "SYSTEM_PROMPT", system_prompt(prompt))  # noqa: B010
    settings = LLMSettings(
        llm_model=topk.MODEL,
        llm_api_base=topk.OLLAMA_URL,
        llm_max_tokens=topk.MAX_TOKENS,
        llm_think=False,
        llm_timeout_seconds=180,
    )
    ranked = json.loads(path(split, "ranked.json").read_text(encoding="utf-8"))
    cases = [case for case in ranked if usable(case)]
    target = path(split, f"{prompt}.answers.jsonl")
    done = set()
    if target.is_file():
        done = {json.loads(line)["id"] for line in target.read_text(encoding="utf-8").splitlines()}
    with target.open("a", encoding="utf-8") as out:
        for number, case in enumerate(cases, start=1):
            if case["id"] in done:
                continue
            chunks = [
                Chunk(str(i), c["docid"], c["docid"], {}, c["text"], 0.0)
                for i, c in enumerate(case["chunks"])
            ]
            started = time.perf_counter()
            result = await generate(
                case["question"], chunks, settings=settings, max_context_chars=topk.CONTEXT_CHARS
            )
            seconds = time.perf_counter() - started
            if len(result.used) != len(chunks):
                raise SystemExit(f"solo cupieron {len(result.used)} de {len(chunks)} fragmentos")
            if result.completion.prompt_tokens + topk.MAX_TOKENS > topk.OLLAMA_CONTEXT:
                raise SystemExit(f"prompt de {result.completion.prompt_tokens} tokens: no cabe")
            row = {
                "id": case["id"],
                "kind": case["kind"],
                "abstained": result.text is None,
                "cited_relevant": any(
                    case["chunks"][int(chunk.chunk_id)]["label"] for chunk in result.cited
                ),
                "seconds": round(seconds, 3),
                "answer": result.text,
            }
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            if number % 100 == 0:
                logger.warning("%d/%d preguntas", number, len(cases))


def read_answers(split: str, prompt: str) -> list[dict[str, Any]]:
    lines = path(split, f"{prompt}.answers.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def verify(split: str, prompt: str) -> None:
    from ragmur_answer.generation.generator import strip_citations

    ranked = json.loads(path(split, "ranked.json").read_text(encoding="utf-8"))
    premises = {case["id"]: [chunk["text"] for chunk in case["chunks"]] for case in ranked}
    items = [
        {"id": row["id"], "answer": strip_citations(row["answer"]), "premises": premises[row["id"]]}
        for row in read_answers(split, prompt)
        if not row["abstained"]
    ]
    source = path(split, f"{prompt}.verify-in.json")
    source.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    run_job("verify", source, path(split, f"{prompt}.verdicts.json"))


def warn(split: str, prompt: str, cut: float) -> None:
    ranked = json.loads(path(split, "ranked.json").read_text(encoding="utf-8"))
    text = json.dumps(warning_rates(read_answers(split, prompt), ranked, cut), indent=2) + "\n"
    (RESULTS / f"{split}-{prompt}-warning.json").write_text(text, encoding="utf-8")
    sys.stdout.write(text)


def report(split: str, prompt: str, cut: float | None) -> None:
    if cut is not None:
        ranked = json.loads(path(split, "ranked.json").read_text(encoding="utf-8"))
        answers = apply_cut(read_answers(split, prompt), ranked, cut)
        text = json.dumps({"cut": cut, **summarize(answers, {})}, indent=2) + "\n"
        (RESULTS / f"{split}-{prompt}-cut.json").write_text(text, encoding="utf-8")
        sys.stdout.write(text)
        return
    target = path(split, f"{prompt}.verdicts.json")
    verdicts = {}
    if target.is_file():
        verdicts = {item["id"]: item for item in json.loads(target.read_text(encoding="utf-8"))}
    text = json.dumps(summarize(read_answers(split, prompt), verdicts), indent=2) + "\n"
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"{split}-{prompt}.json").write_text(text, encoding="utf-8")
    sys.stdout.write(text)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.nomiracl")
    parser.add_argument(
        "command",
        choices=[
            "prepare", "up", "rank", "ollama", "tunnel",
            "generate", "verify", "report", "warn", "down",
        ],
    )  # fmt: skip
    parser.add_argument("--split", choices=["dev", "test"], default="dev")
    parser.add_argument("--prompt", default=BASE_PROMPT)
    parser.add_argument("--cut", type=float, help="en `report`, abstenerse por debajo de esta nota")
    parser.add_argument(
        "--unseal", action="store_true", help="permite usar `test`, solo para confirmar"
    )
    args = parser.parse_args()
    if args.split == "test" and not args.unseal:
        raise SystemExit("`test` está sellado: solo se abre para confirmar (--unseal)")
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s")
    commands: dict[str, Callable[[], None]] = {
        "prepare": lambda: prepare(args.split),
        "up": remote.up,
        "rank": lambda: rank(args.split),
        "ollama": topk.ollama,
        "tunnel": remote.tunnel,
        "generate": lambda: asyncio.run(generate_answers(args.split, args.prompt)),
        "verify": lambda: verify(args.split, args.prompt),
        "report": lambda: report(args.split, args.prompt, args.cut),
        "warn": lambda: warn(args.split, args.prompt, 0.75 if args.cut is None else args.cut),
        "down": lambda: remote.down(purge=True),
    }
    commands[args.command]()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
