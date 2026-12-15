"""Ciclo H: puntúa el verificador LLM frente a B1 y aplica las reglas preinscritas.

Las reglas están en `training/PLAN.md`, «Ciclo H, H02». Cada frase se juzga con
`judge_sentence`, la misma función que usa el servicio. B1 no se vuelve a ejecutar:
sus puntuaciones ya existen.

    python -m training.select_h practice [--only L1,R1]   # puntúa la mitad A
    python -m training.select_h report                    # cifras y elección
    python -m training.select_h guards                    # guardas del elegido
    python -m training.select_h freeze                    # fija la elección
    python -m training.select_h exam                      # mitad B, una lectura

Las respuestas del LLM se guardan en `training/.out/h/` (fuera de Git) para poder
reanudar. Los resúmenes sin texto van a `eval/results/h-2026-12-15/`. Ningún paso
imprime texto de las filas.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import os
import sqlite3
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Final, Literal

import httpx
from dotenv import dotenv_values
from pydantic import SecretStr

from eval.external import memerag
from ragmur_answer.core.config import LLMSettings
from ragmur_answer.llm.provider import LLMError, LLMRateLimited
from ragmur_answer.verification.judge import PROMPT_SHA256, judge_sentence
from training.stats_h import (
    Comparison,
    Outcome,
    cohen_kappa,
    compare,
    pass_probability,
    wilson,
)

logger = logging.getLogger(__name__)

REPO: Final = Path(__file__).resolve().parents[1]
TRAINING: Final = REPO / "training"
OUT: Final = TRAINING / ".out" / "h"
RESULTS: Final = REPO / "eval" / "results" / "h-2026-12-15"
SELECTION: Final = TRAINING / "h_selection.json"
# Ficheros que no pueden tener cambios sin commit al leer el examen.
FROZEN: Final = (
    "training/select_h.py",
    "training/stats_h.py",
    "training/h_selection.json",
    "eval/external/memerag.py",
    "services/answer/src/ragmur_answer/verification/judge.py",
    "services/answer/src/ragmur_answer/llm/provider.py",
)

B1_THRESHOLD: Final = 0.80116
MIN_LEGIBLE: Final = 0.98
MIN_PASS_PROBABILITY: Final = 0.80
GUARD_FS_MARGIN: Final = 0.02
GUARD_RECALL_MARGIN: Final = 0.05
LOCAL_BASE: Final = "http://127.0.0.1:11435"
LOCAL_PROMPT_LIMIT: Final = 7_900
MAX_FAILURES: Final = 10
MAX_RATE_WAITS: Final = 40
MAX_WAIT_SECONDS: Final = 900.0

# Nombre del conjunto de guarda: filas, puntuaciones de B1 y SHA-256 de cada fichero.
GUARDS: Final[dict[str, tuple[str, str, str, str]]] = {
    "guard_eu": (
        ".data/m/guard_eu.jsonl",
        "aae6f99cb3a0bb3e",
        ".out/m/exam-es-b1e1/guard_eu.scores.json",
        "f2a72032e3529679",
    ),
    "constructed": (
        ".data/q/practice_constructed.jsonl",
        "d513bf715eec6e11",
        ".out/q/b1-fp16/practice_constructed.scores.json",
        "540d07e3c5a136f4",
    ),
    "esxnli_a": (
        ".data/q/exam_esxnli_a.jsonl",
        "a23d7017e15b458e",
        ".out/q/exam/b1-fp16/exam_esxnli_a.scores.json",
        "e42d2d25dcf0ff8b",
    ),
}
MEMERAG_SCORES: Final = (".out/q/b1-fp16/exam_memerag_es.scores.json", "7190da9870436c92")


@dataclass(frozen=True)
class Candidate:
    """Un modelo que puede juzgar. `eligible`: puede adoptarse (solo los locales)."""

    id: str
    model: str
    route: Literal["ollama", "groq", "opencode-go", "gemini"]

    @property
    def eligible(self) -> bool:
        return self.route == "ollama"


CANDIDATES: Final = {
    item.id: item
    for item in (
        Candidate("L1", "ollama_chat/qwen3.5:4b", "ollama"),
        Candidate("L2", "ollama_chat/qwen3.5:9b", "ollama"),
        Candidate("L3", "ollama_chat/gemma4:e4b", "ollama"),
        Candidate("R1", "groq/openai/gpt-oss-120b", "groq"),
        Candidate("R2", "groq/qwen/qwen3.8-27b", "groq"),
        Candidate("R3", "openai/qwen3.8-flash", "opencode-go"),
        Candidate("R4", "openai/deepseek-v4.1-flash", "opencode-go"),
        Candidate("R5", "openai/glm-5.3-flash", "opencode-go"),
        Candidate("R6", "gemini/gemini-3.8-flash", "gemini"),
    )
}
# A igualdad, gana el más barato de desplegar.
COST_ORDER: Final = ("L1", "D1", "L3", "D3", "L2", "D2")


@dataclass(frozen=True)
class Row:
    """Una frase etiquetada con sus fragmentos."""

    id: str
    group: str
    premises: tuple[str, ...]
    hypothesis: str
    supported: bool

    @property
    def fingerprint(self) -> str:
        data = json.dumps([self.premises, self.hypothesis], ensure_ascii=False)
        return hashlib.sha256(data.encode("utf-8")).hexdigest()[:16]


Records = dict[str, dict[str, Any]]


class RunError(Exception):
    """La ejecución no es válida o falta un requisito."""


def _checked(relative: str, sha256: str) -> str:
    content = (TRAINING / relative).read_bytes()
    if not hashlib.sha256(content).hexdigest().startswith(sha256):
        raise RunError(f"hash mismatch: {relative}")
    return content.decode("utf-8")


def load_rows(name: str, *, exam: bool = False) -> list[Row]:
    """Filas de `A`, `B` o de una guarda. `B` pide `exam=True`."""
    if name in ("A", "B"):
        half: memerag.Half = "A" if name == "A" else "B"
        return [
            Row(r.id, r.query_id, r.premises, r.hypothesis, r.label == "supported")
            for r in memerag.load_half(half, allow_exam=exam)
        ]
    relative, sha256, _, _ = GUARDS[name]
    records = [json.loads(line) for line in _checked(relative, sha256).splitlines()]
    return [
        Row(
            r["id"],
            str(r["group"]),
            tuple(r["premises"]),
            r["hypothesis"],
            r["label"] == "supported",
        )
        for r in records
    ]


def b1_accepts(name: str, rows: Sequence[Row]) -> dict[str, bool]:
    """Si B1 da por apoyada cada frase (entailment por encima de su umbral)."""
    relative, sha256 = MEMERAG_SCORES if name in ("A", "B") else GUARDS[name][2:]
    scores = {r["id"]: r for r in json.loads(_checked(relative, sha256))["rows"]}
    return {row.id: scores[row.id]["entailment"] >= B1_THRESHOLD for row in rows}


def _stored_key(integration: str) -> str:
    path = Path.home() / ".local/share/opencode/opencode.db"
    database = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        row = database.execute(
            "select value from credential where integration_id=? order by active desc",
            (integration,),
        ).fetchone()
    finally:
        database.close()
    if row is None:
        raise RunError(f"no hay clave guardada de {integration}")
    return str(json.loads(row[0])["key"])


def settings_for(candidate: Candidate) -> LLMSettings:
    """Ajustes preinscritos. Las claves se leen aquí y no se guardan en ningún sitio."""
    values: dict[str, Any] = {
        "llm_model": candidate.model,
        "llm_timeout_seconds": 180,
        "llm_max_retries": 2,
    }
    if candidate.route == "ollama":
        values |= {"llm_api_base": LOCAL_BASE, "llm_think": False, "llm_max_tokens": 1024}
        return LLMSettings(_env_file=None, **values)
    values["llm_max_tokens"] = 4096
    if candidate.route == "groq":
        values["llm_api_key"] = SecretStr(_stored_key("groq"))
    elif candidate.route == "gemini":
        key = os.environ.get("GEMINI_API_KEY") or _stored_key("google")
        values["llm_api_key"] = SecretStr(key)
    else:
        go_key = dotenv_values(REPO / ".env").get("LLM_API_KEY")
        if not go_key:
            raise RunError("falta LLM_API_KEY de OpenCode Go en .env")
        values |= {
            "llm_api_key": SecretStr(go_key),
            "llm_api_base": "https://opencode.ai/inference/go/openai/v1",
            "llm_extra_headers": {
                "x-opencode-session": "ragmur-cycle-h",
                "User-Agent": "rag-answer/0.1",
            },
        }
    return LLMSettings(_env_file=None, **values)


def cache_path(candidate: str, name: str) -> Path:
    return OUT / name / f"{candidate}-{PROMPT_SHA256[:12]}.jsonl"


def read_cache(candidate: str, name: str, rows: Sequence[Row]) -> Records:
    """Respuestas guardadas cuya entrada no ha cambiado."""
    path = cache_path(candidate, name)
    if not path.is_file():
        return {}
    wanted = {row.id: row.fingerprint for row in rows}
    records: Records = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        if wanted.get(record["id"]) == record["input"]:
            records[record["id"]] = record
    return records


async def score(
    candidate: Candidate, name: str, rows: Sequence[Row], settings: LLMSettings
) -> Records:
    """Juzga las filas que faltan. Un error de red o de cuota no se guarda."""
    records = read_cache(candidate.id, name, rows)
    pending = [row for row in rows if row.id not in records]
    path = cache_path(candidate.id, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    failures = waits = 0
    started = time.monotonic()
    with path.open("a", encoding="utf-8") as handle:
        index = 0
        while index < len(pending):
            row = pending[index]
            try:
                judgement = await judge_sentence(row.hypothesis, row.premises, settings=settings)
            except LLMRateLimited as exc:
                wait = exc.retry_after or 30.0
                waits += 1
                if wait > MAX_WAIT_SECONDS or waits > MAX_RATE_WAITS:
                    _say(f"{candidate.id} {name}: cuota agotada")
                    break
                await asyncio.sleep(wait)
                continue
            except LLMError as exc:
                failures += 1
                if failures >= MAX_FAILURES:
                    _say(f"{candidate.id} {name}: abandonado tras {type(exc).__name__}")
                    break
                await asyncio.sleep(min(2.0**failures, 60.0))
                continue
            failures = waits = 0
            index += 1
            if candidate.route == "ollama" and judgement.prompt_tokens >= LOCAL_PROMPT_LIMIT:
                raise RunError(f"contexto truncado en {candidate.id}: ejecución inválida")
            record = {"id": row.id, "input": row.fingerprint, **asdict(judgement)}
            records[row.id] = record
            handle.write(json.dumps(record) + "\n")
            handle.flush()
            if index % 50 == 0 or index == len(pending):
                elapsed = time.monotonic() - started
                _say(f"{candidate.id} {name}: {len(records)}/{len(rows)} ({elapsed:.0f} s)")
    return records


def outcomes(
    rows: Sequence[Row], base: Mapping[str, bool], records: Records, *, both: bool = False
) -> list[Outcome]:
    """Une B1 y el LLM. Con `both`, el candidato pide que los dos digan apoyada."""
    result = []
    for row in rows:
        accepted = records[row.id]["verdict"] == "supported"
        if both:
            accepted = accepted and base[row.id]
        result.append(Outcome(row.group, row.supported, base[row.id], accepted))
    return result


def legible_share(records: Records) -> float:
    return sum(r["legible"] for r in records.values()) / len(records) if records else 0.0


def _percentile(values: Sequence[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))]


def describe(items: Sequence[Outcome], records: Records) -> dict[str, Any]:
    """Cifras de un candidato en un conjunto, sin texto."""
    result: Comparison = compare(items)
    accepted_bad = sum(o.candidate for o in items if not o.supported)
    accepted_good = sum(o.candidate for o in items if o.supported)
    latencies = [r["latency_ms"] for r in records.values()]
    kappa, low, high = cohen_kappa(items)
    return {
        **asdict(result),
        "passes": result.passes,
        "fs_95": wilson(accepted_bad, result.negatives),
        "recall_95": wilson(accepted_good, result.positives),
        "kappa": kappa,
        "kappa_95": (low, high),
        "legible": legible_share(records),
        "latency_p50_ms": _percentile(latencies, 0.5),
        "latency_p95_ms": _percentile(latencies, 0.95),
        "max_prompt_tokens": max(r["prompt_tokens"] for r in records.values()),
        "models": sorted({r["model"] for r in records.values()}),
    }


def eligible(figures: Mapping[str, Any]) -> bool:
    return bool(
        figures["legible"] >= MIN_LEGIBLE
        and figures["fs"] < figures["base_fs"]
        and figures["recall"] >= figures["base_recall"] - GUARD_RECALL_MARGIN
        and figures.get("pass_probability", 0.0) >= MIN_PASS_PROBABILITY
    )


def choose(figures: Mapping[str, Mapping[str, Any]]) -> tuple[str | None, str | None]:
    """El elegido entre L y D, y la referencia remota descriptiva."""
    winners = [name for name in figures if name in COST_ORDER and eligible(figures[name])]
    winner = min(
        winners,
        key=lambda n: (figures[n]["fs"], -figures[n]["recall"], COST_ORDER.index(n)),
        default=None,
    )
    remotes = [
        name
        for name, f in figures.items()
        if name.startswith("R")
        and f["complete"]
        and f["legible"] >= MIN_LEGIBLE
        and f["recall"] >= f["base_recall"] - GUARD_RECALL_MARGIN
    ]
    remote = min(remotes, key=lambda n: (figures[n]["fs"], -figures[n]["recall"], n), default=None)
    return winner, remote


def _say(text: str) -> None:
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def _write(name: str, data: Mapping[str, Any]) -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"{name}.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _ollama_facts() -> dict[str, Any]:
    """Versión, huella de cada modelo local y contexto cargado."""
    with httpx.Client(base_url=LOCAL_BASE, timeout=10) as client:
        tags = client.get("/api/tags").json()["models"]
        loaded = client.get("/api/ps").json().get("models", [])
        version = client.get("/api/version").json()["version"]
    return {
        "version": version,
        "digests": {m["name"]: m["digest"][:12] for m in tags},
        "loaded_context": {m["name"]: m.get("context_length") for m in loaded},
    }


async def _score_all(names: Sequence[str], sets: Sequence[str], *, exam: bool = False) -> None:
    """Un candidato detrás de otro dentro de cada vía; las vías, en paralelo."""
    routes: dict[str, list[Candidate]] = {}
    for name in names:
        routes.setdefault(CANDIDATES[name].route, []).append(CANDIDATES[name])
    data = {name: load_rows(name, exam=exam) for name in sets}

    async def lane(candidates: list[Candidate]) -> None:
        for candidate in candidates:
            settings = settings_for(candidate)
            for name, rows in data.items():
                await score(candidate, name, rows, settings)

    await asyncio.gather(*(lane(items) for items in routes.values()))


def step_report() -> dict[str, Any]:
    """Cifras de la mitad A de todo lo puntuado y la elección según las reglas."""
    rows = load_rows("A")
    base = b1_accepts("A", rows)
    figures: dict[str, dict[str, Any]] = {}
    incomplete: dict[str, int] = {}
    for candidate in CANDIDATES.values():
        records = read_cache(candidate.id, "A", rows)
        if len(records) != len(rows):
            incomplete[candidate.id] = len(records)
            continue
        variants = [(candidate.id, False)]
        if candidate.eligible:
            variants.append(("D" + candidate.id[1:], True))
        for name, both in variants:
            items = outcomes(rows, base, records, both=both)
            figures[name] = {**describe(items, records), "complete": True}
            if candidate.eligible:
                figures[name]["pass_probability"] = pass_probability(items)
    winner, remote = choose(figures)
    report = {
        "half": "A",
        "prompt_sha256": PROMPT_SHA256,
        "figures": figures,
        "incomplete": incomplete,
        "winner": winner,
        "remote_reference": remote,
    }
    _write("practice", report)
    for name, f in sorted(figures.items()):
        probability = f.get("pass_probability")
        _say(
            f"{name}: FS {f['fs']:.3f} (B1 {f['base_fs']:.3f}) recall {f['recall']:.3f} "
            f"(B1 {f['base_recall']:.3f}) legible {f['legible']:.3f} kappa {f['kappa']:.2f} "
            f"p {f['p_value']:.4f} p95 {f['latency_p95_ms']:.0f} ms"
            + ("" if probability is None else f" aprobar {probability:.2f}")
        )
    _say(f"incompletos: {incomplete}")
    _say(f"elegido: {winner} | referencia remota: {remote}")
    return report


async def step_guards() -> dict[str, Any]:
    """El elegido no puede empeorar a B1 en ninguna guarda."""
    winner = step_report()["winner"]
    if winner is None:
        raise RunError("no hay elegido: inutilidad")
    model = "L" + winner[1:]
    await _score_all([model], list(GUARDS))
    result: dict[str, Any] = {"candidate": winner, "sets": {}}
    for name in GUARDS:
        rows = load_rows(name)
        records = read_cache(model, name, rows)
        if len(records) != len(rows):
            raise RunError(f"guarda incompleta: {name} {len(records)}/{len(rows)}")
        items = outcomes(rows, b1_accepts(name, rows), records, both=winner.startswith("D"))
        figures = describe(items, records)
        figures["ok"] = (
            figures["fs"] <= figures["base_fs"] + GUARD_FS_MARGIN
            and figures["recall"] >= figures["base_recall"] - GUARD_RECALL_MARGIN
        )
        result["sets"][name] = figures
        _say(
            f"{name}: FS {figures['fs']:.3f} (B1 {figures['base_fs']:.3f}) recall "
            f"{figures['recall']:.3f} (B1 {figures['base_recall']:.3f}) ok {figures['ok']}"
        )
    result["ok"] = all(s["ok"] for s in result["sets"].values())
    _write("guards", result)
    _say(f"guardas: {result['ok']}")
    return result


def step_freeze() -> None:
    """Fija el elegido y la referencia remota. Después hay que hacer commit."""
    practice = json.loads((RESULTS / "practice.json").read_text(encoding="utf-8"))
    guards = json.loads((RESULTS / "guards.json").read_text(encoding="utf-8"))
    if practice["winner"] is None or guards["candidate"] != practice["winner"]:
        raise RunError("no hay elegido con guardas medidas")
    if not guards["ok"]:
        raise RunError("las guardas fallan: la mitad B no se lee")
    selection = {
        "winner": practice["winner"],
        "remote_reference": practice["remote_reference"],
        "prompt_sha256": PROMPT_SHA256,
    }
    SELECTION.write_text(json.dumps(selection, indent=2) + "\n", encoding="utf-8")
    _say(f"fijado: {selection['winner']} y {selection['remote_reference']}")


def _git(*args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(REPO), *args], check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


def check_frozen() -> dict[str, str]:
    """Todo lo que decide el examen tiene que estar en un commit."""
    if not SELECTION.is_file():
        raise RunError("falta la elección fijada (freeze)")
    if _git("status", "--porcelain", "--", *FROZEN):
        raise RunError("hay cambios sin commit en el código o en la elección")
    _git("ls-files", "--error-unmatch", "--", *FROZEN)
    selection: dict[str, str] = json.loads(SELECTION.read_text(encoding="utf-8"))
    if selection["prompt_sha256"] != PROMPT_SHA256:
        raise RunError("el prompt cambió después de la práctica")
    return selection


async def step_exam() -> None:
    """Una lectura de la mitad B. Se puede reanudar, no repetir ni cambiar."""
    if (RESULTS / "exam.json").exists():
        raise RunError("el examen ya se leyó")
    selection = check_frozen()
    lock_path = OUT / "exam-lock.json"
    identity = hashlib.sha256(SELECTION.read_bytes()).hexdigest()
    if lock_path.exists():
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        if lock["selection"] != identity:
            raise RunError("el candado es de otra elección: el examen solo vale una vez")
    else:
        OUT.mkdir(parents=True, exist_ok=True)
        lock = {"selection": identity, "commit": _git("rev-parse", "HEAD")}
        lock_path.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")
    winner, remote = selection["winner"], selection["remote_reference"]
    model = "L" + winner[1:]
    await _score_all([model, *([remote] if remote else [])], ["B"], exam=True)
    rows = load_rows("B", exam=True)
    base = b1_accepts("B", rows)
    records = read_cache(model, "B", rows)
    if len(records) != len(rows):
        raise RunError(f"examen incompleto ({len(records)}/{len(rows)}): reanudar")
    figures = describe(outcomes(rows, base, records, both=winner.startswith("D")), records)
    figures["passes"] = figures["passes"] and figures["legible"] >= MIN_LEGIBLE
    report: dict[str, Any] = {"lock": lock, "winner": winner, "figures": figures}
    if remote:
        extra = read_cache(remote, "B", rows)
        report["remote_reference"] = (
            {"id": remote, "complete": True, **describe(outcomes(rows, base, extra), extra)}
            if len(extra) == len(rows)
            else {"id": remote, "complete": False, "rows": len(extra)}
        )
    _write("exam", report)
    _say(
        f"examen {winner}: FS {figures['fs']:.3f} (B1 {figures['base_fs']:.3f}) recall "
        f"{figures['recall']:.3f} (B1 {figures['base_recall']:.3f}) p {figures['p_value']:.4f} "
        f"aprueba {figures['passes']}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ciclo H: verificador LLM frente a B1")
    parser.add_argument("step", choices=("practice", "report", "guards", "freeze", "exam"))
    parser.add_argument("--only", help="ids separados por comas; por defecto, todos")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.ERROR)
    if args.step == "practice":
        names = args.only.split(",") if args.only else list(CANDIDATES)
        if any(CANDIDATES[name].route == "ollama" for name in names):
            _write("ollama", _ollama_facts())
        asyncio.run(_score_all(names, ["A"]))
    elif args.step == "report":
        step_report()
    elif args.step == "guards":
        asyncio.run(step_guards())
    elif args.step == "freeze":
        step_freeze()
    else:
        asyncio.run(step_exam())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
