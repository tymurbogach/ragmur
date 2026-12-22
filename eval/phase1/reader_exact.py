"""Ciclo I, fase I06: regla de copia exacta en el prompt del redactor, con el panel.

Plan y puertas, escritos antes de generar: ``TASKS.md``, ciclo I, I06. Mismas preguntas y
fragmentos que el panel del ciclo B (``eval/phase1/panel.py``). Cada modelo genera los dos
brazos en la misma sesión de GPU: la base de otro día cambia un 3 % de las respuestas.

    python -m eval.phase1.reader_exact generate --model qwen4b --arm fresh --set es:sel
    python -m eval.phase1.reader_exact report

``generate`` necesita el Ollama desechable y su túnel (``eval.phase1.topk``).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
from collections.abc import Mapping
from typing import Any, Final

from eval.phase1 import final, panel, topk, writer_g

logger = logging.getLogger(__name__)

MODELS: Final = ("qwen4b", "e4b")
ARMS: Final = ("fresh", "exact")
SETS: Final = ("es:sel", "en:sel", "es:trap", "en:trap")
RESULTS: Final = writer_g.RESULTS.parent / "i-2026-12-22"

# Escrito antes de medir: la regla 6 es lo único que cambia frente a producción.
RULE_EXACT: Final = (
    " (6) Copia cifras, nombres, fechas, versiones y comandos tal como aparecen en el "
    "fragmento, sin redondearlos. Si varias frases se parecen, usa la que cumple todas las "
    "condiciones de la pregunta (cantidad, fecha, nombre o programa)."
)

# Puertas fijadas antes de generar (TASKS.md, I06).
ALPHA: Final = 0.05
MIN_MEAN_GAIN: Final = 1.0


def name(model: str, arm: str) -> str:
    """Nombre de fichero del brazo: ``qwen4b.exact`` lee ``qwen4b.exact.es.sel...``."""
    return f"{model}.{arm}"


def system_prompt(arm: str) -> str:
    from ragmur_answer.generation import prompt

    return prompt.SYSTEM_PROMPT + RULE_EXACT if arm == "exact" else prompt.SYSTEM_PROMPT


async def generate(model: str, arm: str, lang: str, which: str) -> None:
    from ragmur_answer.client.core import Chunk
    from ragmur_answer.generation import prompt
    from ragmur_answer.generation.generator import generate as write

    # Solo en esta medida: el servicio sigue con su prompt.
    setattr(prompt, "SYSTEM_PROMPT", system_prompt(arm))  # noqa: B010
    settings = panel.settings_for(model, False)
    target = panel.answers_path(name(model, arm), lang, which)
    target.parent.mkdir(parents=True, exist_ok=True)
    done = {row["id"] for row in final.read_jsonl(target) if not panel.cut_short(row)}
    pending = [case for case in panel.cases(lang, which) if case["id"] not in done]
    logger.warning("%s %s %s %s: %d pendientes", model, arm, lang, which, len(pending))
    with target.open("a", encoding="utf-8") as out:
        for number, case in enumerate(pending, start=1):
            chunks = [
                Chunk(str(i), "", "", {}, c["text"], 0.0) for i, c in enumerate(case["chunks"])
            ]
            started = time.perf_counter()
            result = await write(
                case["question"], chunks, settings=settings, max_context_chars=topk.CONTEXT_CHARS
            )
            if len(result.used) != len(chunks):
                raise SystemExit(f"solo cupieron {len(result.used)} de {len(chunks)} fragmentos")
            row = {
                "id": case["id"],
                "raw": result.completion.text,
                "chunks": len(result.used),
                "completion_tokens": result.completion.completion_tokens,
                "max_tokens": settings.llm_max_tokens,
                "seconds": round(time.perf_counter() - started, 3),
            }
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            if number % 250 == 0:
                logger.warning("%d/%d respuestas", number, len(pending))


def trap_flags(lang: str, rows: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, bool]]:
    """Trampa contestada sin aviso, con el corte del reordenador de producción."""
    return panel.flags(rows, panel.warner(writer_g.CUTS[lang], None, None))


def answerable(rows: Mapping[str, Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    return {i: row for i, row in rows.items() if row["kind"] != "trap" and row["gold_sent"]}


def harmed(change: Mapping[str, Any], *, worse_when_up: bool) -> bool:
    """Empeora con p < 0,05: más perdidos que ganados, o al revés para las trampas."""
    gained, lost = int(change["gained"]), int(change["lost"])
    against = gained > lost if worse_when_up else lost > gained
    return against and float(change["p"]) < ALPHA


def compare(model: str) -> dict[str, Any]:
    """Base y candidato de un modelo sobre los mismos casos."""
    out: dict[str, Any] = {}
    pooled_base: dict[str, Mapping[str, Any]] = {}
    pooled_exact: dict[str, Mapping[str, Any]] = {}
    for value in SETS:
        lang, which = panel.split_set(value)
        base = panel.outcomes(name(model, "fresh"), lang, which)
        exact = panel.outcomes(name(model, "exact"), lang, which)
        if not base or not exact:
            continue
        if which == "sel":
            change = writer_g.paired(base, exact, "correct")
            pooled_base |= {f"{value}:{i}": row for i, row in base.items()}
            pooled_exact |= {f"{value}:{i}": row for i, row in exact.items()}
            out[value] = {"correct": change, "harm": harmed(change, worse_when_up=False)}
        else:
            correct = writer_g.paired(answerable(base), answerable(exact), "correct")
            traps = writer_g.paired(trap_flags(lang, base), trap_flags(lang, exact), "flag")
            out[value] = {
                "correct_with_gold": correct,
                "traps_unwarned": traps,
                "harm": harmed(correct, worse_when_up=False) or harmed(traps, worse_when_up=True),
            }
    everything = {f"{v}:{i}": r for v in SETS for i, r in _all(model, "exact", v).items()}
    out["contract"] = panel.contract(everything)
    out["fit"] = (
        (out["contract"]["cited_percent"] or 0) >= panel.MIN_CITED
        and 100 - (out["contract"]["wrong_language_percent"] or 0) >= panel.MIN_LANGUAGE
        and out["contract"]["leaks"] == 0
    )
    out["sel_pooled"] = writer_g.paired(pooled_base, pooled_exact, "correct")
    return out


def _all(model: str, arm: str, value: str) -> dict[str, dict[str, Any]]:
    lang, which = panel.split_set(value)
    return panel.outcomes(name(model, arm), lang, which)


def verdict(per_model: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Puertas de I06: nadie empeora, el contrato se cumple y la media sube."""
    gains = [
        entry[value]["correct"]["after_percent"] - entry[value]["correct"]["before_percent"]
        for entry in per_model.values()
        for value in ("es:sel", "en:sel")
        if value in entry
    ]
    mean_gain = round(sum(gains) / len(gains), 2) if gains else None
    pooled = [entry["sel_pooled"] for entry in per_model.values()]
    no_harm = all(
        not entry[value]["harm"] for entry in per_model.values() for value in SETS if value in entry
    )
    complete = all(value in entry for entry in per_model.values() for value in SETS)
    gain = (
        mean_gain is not None
        and mean_gain >= MIN_MEAN_GAIN
        and all(p["gained"] > p["lost"] for p in pooled)
        and any(float(p["p"]) < ALPHA for p in pooled)
    )
    fit = all(entry["fit"] for entry in per_model.values())
    return {
        "complete": complete,
        "no_harm": no_harm,
        "fit": fit,
        "mean_sel_gain_points": mean_gain,
        "gain": gain,
        "passes": complete and no_harm and fit and gain,
    }


def report() -> dict[str, Any]:
    per_model = {model: compare(model) for model in MODELS}
    out = {"rule": RULE_EXACT, "models": per_model, "verdict": verdict(per_model)}
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "reader-exact.json").write_text(json.dumps(out, indent=2) + "\n", "utf-8")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.reader_exact")
    parser.add_argument("command", choices=["generate", "report"])
    parser.add_argument("--model", choices=MODELS, default="qwen4b")
    parser.add_argument("--arm", choices=ARMS, default="fresh")
    parser.add_argument("--set", choices=SETS, default="es:sel", dest="value")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s")
    if args.command == "report":
        sys.stdout.write(json.dumps(report(), indent=2) + "\n")
        return 0
    lang, which = panel.split_set(args.value)
    final.wait_http(f"{topk.OLLAMA_URL}/api/tags", "Ollama")
    asyncio.run(generate(args.model, args.arm, lang, which))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
