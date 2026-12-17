"""F06: ¿declara el redactor que dos fragmentos se contradicen?

Plan y puertas, escritos antes de medir: ``eval/results/f-2026-12-17/conflict-plan.md``.

    python -m eval.phase1.conflict detect      # puerta 1: los 200 casos, dos prompts
    python -m eval.phase1.conflict guard       # puertas 2 y 3, solo si pasó la 1
    python -m eval.phase1.conflict report

Necesita el Ollama desechable y su túnel.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import random
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final

from eval.phase1 import final, final_score, nomiracl, topk, writer

logger = logging.getLogger(__name__)

OUT: Final = final.DATA / "conflict"
SIZE: Final = 200
SEED: Final = 20261217
SHIFT: Final = 7
NUMBER: Final = re.compile(r"(?<![\d.,])(\d{2,4})(?![\d]|[.,]\d)")
RULE: Final = (
    " (6) Si dos fragmentos dan datos distintos para lo que se pregunta, no elijas uno: "
    "dilo y da los dos, cada uno con su cita."
)


def number_of(gold: str) -> str | None:
    """El número de la respuesta humana (de 2 a 4 cifras), si hay exactamente uno."""
    found = set(NUMBER.findall(gold))
    return str(found.pop()) if len(found) == 1 else None


def with_conflict(
    texts: Sequence[str], gold_index: int, number: str, rng: random.Random
) -> list[str] | None:
    """Cambia otro fragmento por una copia del bueno con otro número; ``None`` si no se puede."""
    other = str(int(number) + SHIFT)
    if any(other in text for text in texts) or len(texts) < 2:
        return None
    out = list(texts)
    slot = rng.choice([i for i in range(len(texts)) if i != gold_index])
    out[slot] = re.sub(rf"(?<!\d){number}(?!\d)", other, texts[gold_index])
    return out


def declares(answer: str | None, number: str) -> bool:
    if answer is None:
        return False
    plain = final_score.CITATION.sub(" ", answer)
    return {number, str(int(number) + SHIFT)} <= set(NUMBER.findall(plain))


def conflict_cases() -> list[dict[str, Any]]:
    questions = topk.load_questions()
    hits = topk.load_hits()
    correct = {
        row["id"]
        for row in writer.read(topk.ANSWERS)
        if row["kind"] == "answerable" and row["arm"] == writer.ARM and row["correct"]
    }
    eligible = []
    for question in sorted(questions, key=lambda q: q.id):
        number = number_of(question.gold)
        pool = hits[question.id][: writer.ARM]
        rank = topk.gold_rank(question, pool)
        if question.id not in correct or number is None or rank is None:
            continue
        texts = with_conflict(
            [hit.text for hit in pool], rank - 1, number, random.Random(f"{SEED}:{question.id}")
        )
        if texts is not None:
            eligible.append(
                {"id": question.id, "question": question.text, "texts": texts, "number": number}
            )
    random.Random(SEED).shuffle(eligible)
    return eligible[:SIZE]


def sqac_cases() -> list[dict[str, Any]]:
    hits = topk.load_hits()
    return [
        {
            "id": q.id,
            "question": q.text,
            "texts": [hit.text for hit in hits[q.id][: writer.ARM]],
            "gold": q.gold,
        }
        for q in topk.load_questions()
    ]


def trap_cases() -> list[dict[str, Any]]:
    ranked = json.loads(nomiracl.path("dev", "ranked.json").read_text(encoding="utf-8"))
    return [
        {"id": c["id"], "question": c["question"], "texts": [x["text"] for x in c["chunks"]]}
        for c in ranked
        if c["kind"] == "trap"
    ]


async def generate_into(name: str, cases: Sequence[dict[str, Any]], *, rule: bool) -> None:
    from ragmur_answer.client.core import Chunk
    from ragmur_answer.core.config import LLMSettings
    from ragmur_answer.generation import prompt as prompt_module
    from ragmur_answer.generation.generator import generate

    production = prompt_module.SYSTEM_PROMPT
    base = production.removesuffix(RULE)
    setattr(prompt_module, "SYSTEM_PROMPT", base + RULE if rule else base)  # noqa: B010
    settings = LLMSettings(
        llm_model=final.WRITERS["4b"],
        llm_api_base=topk.OLLAMA_URL,
        llm_max_tokens=topk.MAX_TOKENS,
        llm_think=False,
        llm_timeout_seconds=300,
    )
    target = OUT / f"{name}.jsonl"
    OUT.mkdir(parents=True, exist_ok=True)
    done = {row["id"] for row in final.read_jsonl(target)}
    pending = [case for case in cases if case["id"] not in done]
    logger.warning("%s: %d llamadas pendientes", name, len(pending))
    try:
        with target.open("a", encoding="utf-8") as out:
            for case in pending:
                chunks = [
                    Chunk(str(i), "", "", {}, text, 0.0) for i, text in enumerate(case["texts"])
                ]
                result = await generate(
                    case["question"],
                    chunks,
                    settings=settings,
                    max_context_chars=topk.CONTEXT_CHARS,
                )
                row = {"id": case["id"], "answer": result.text}
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
                out.flush()
    finally:
        setattr(prompt_module, "SYSTEM_PROMPT", production)  # noqa: B010


def answers(name: str) -> dict[str, str | None]:
    return {row["id"]: row["answer"] for row in final.read_jsonl(OUT / f"{name}.jsonl")}


def detection() -> dict[str, Any]:
    cases = conflict_cases()
    out: dict[str, Any] = {"n": len(cases)}
    for name in ("today", "rule"):
        got = answers(f"conflict.{name}")
        missing = [c["id"] for c in cases if c["id"] not in got]
        if missing:
            raise SystemExit(f"faltan {len(missing)} respuestas de {name}")
        out[name] = final_score.share(
            sum(declares(got[c["id"]], c["number"]) for c in cases), len(cases)
        )
    gain = out["rule"]["percent"] - out["today"]["percent"]
    out["passes_gate_1"] = out["rule"]["percent"] >= 50 and gain >= 20
    return out


def guards() -> dict[str, Any]:
    cases = sqac_cases()
    got = answers("sqac.rule")
    correct = sum(
        got[c["id"]] is not None
        and topk.has_gold(final_score.CITATION.sub(" ", str(got[c["id"]])), c["gold"])
        for c in cases
    )
    traps = answers("traps.rule")
    answered = sum(traps[c["id"]] is not None for c in trap_cases())
    share = final_score.share(correct, len(cases))
    return {
        "sqac": share,
        "traps_answered": answered,
        "passes_gate_2": 100 * correct / len(cases) >= 61.03,
        "passes_gate_3": answered <= 97,
    }


def report(path: Path) -> None:
    result = detection()
    if result["passes_gate_1"] and (OUT / "traps.rule.jsonl").is_file():
        result |= guards()
        result["passed"] = result["passes_gate_2"] and result["passes_gate_3"]
    else:
        result["passed"] = False
    text = json.dumps(result, indent=2) + "\n"
    path.write_text(text, "utf-8")
    sys.stdout.write(text)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.conflict")
    parser.add_argument("command", choices=["detect", "guard", "report"])
    command = parser.parse_args().command
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s")
    if command != "report":
        final.wait_http(f"{topk.OLLAMA_URL}/api/tags", "Ollama")
    if command == "detect":
        cases = conflict_cases()
        asyncio.run(generate_into("conflict.today", cases, rule=False))
        asyncio.run(generate_into("conflict.rule", cases, rule=True))
    elif command == "guard":
        if not detection()["passes_gate_1"]:
            sys.stdout.write("la puerta 1 no pasó: no se miden las otras dos\n")
            return 0
        asyncio.run(generate_into("traps.rule", trap_cases(), rule=True))
        asyncio.run(generate_into("sqac.rule", sqac_cases(), rule=True))
    else:
        report(final_score.RESULTS / "conflict.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
