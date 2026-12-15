"""Acuerdo entre el verificador de `core` y el LLM sobre respuestas reales (tarea 2.5).

Lanza las preguntas del golden set contra un `/v1/answer` en marcha con
`verifier=llm` y compara, frase a frase, `verdict` (LLM) con `nli_verdict` (`core`).
`weak` cuenta como no apoyada. El acuerdo no dice quién acierta: no hay etiquetas
humanas de estas respuestas.

    RAGMUR_API_KEY=... python -m eval.verifier_agreement --answer http://127.0.0.1:18100 \
        --out eval/results/h-2026-12-15/agreement.json

El resumen no guarda ni preguntas ni respuestas.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import httpx
import yaml  # type: ignore[import-untyped]
from training.stats_h import Outcome, cohen_kappa

from ragmur_answer.generation.policy import remove_sentences

GOLDEN = Path(__file__).with_name("golden_set.yaml")
SPANISH_MARKS = ("¿", "¡", "á", "é", "í", "ó", "ú", "ñ")


def language(query: str) -> str:
    """Separa las preguntas en español de las demás (el golden set es es o en)."""
    return "es" if any(mark in query.lower() for mark in SPANISH_MARKS) else "en"


def summarise(answers: Sequence[tuple[str, str, Mapping[str, Any]]]) -> dict[str, Any]:
    """Cifras a partir de `(id de pregunta, idioma, cuerpo de /v1/answer)`."""
    groups: dict[str, list[Outcome]] = {"all": [], "es": [], "en": []}
    counts = {"questions": 0, "abstained": 0, "unjudged": 0, "not_located": 0}
    verification_ms: list[float] = []
    for query_id, lang, body in answers:
        counts["questions"] += 1
        counts["abstained"] += bool(body["abstained"])
        verification = body.get("verification")
        if not verification:
            continue
        claims = verification["claims"]
        verification_ms.append(body["timings_ms"]["verification"])
        # La política `remove` necesita localizar cada frase de `core` en el texto.
        texts = [claim["text"] for claim in claims]
        counts["not_located"] += not remove_sentences(body["answer"], texts, set())
        for claim in claims:
            if claim["verdict"] is None:
                counts["unjudged"] += 1
                continue
            item = Outcome(
                query_id,
                True,
                base=claim["nli_verdict"] == "supported",
                candidate=claim["verdict"] == "supported",
            )
            groups["all"].append(item)
            groups[lang].append(item)
    result: dict[str, Any] = dict(counts)
    for name, items in groups.items():
        if not items:
            result[name] = {"sentences": 0}
            continue
        kappa, low, high = cohen_kappa(items)
        result[name] = {
            "sentences": len(items),
            "both_supported": sum(o.base and o.candidate for o in items),
            "only_core": sum(o.base and not o.candidate for o in items),
            "only_llm": sum(o.candidate and not o.base for o in items),
            "neither": sum(not o.base and not o.candidate for o in items),
            "agreement": sum(o.base == o.candidate for o in items) / len(items),
            "kappa": kappa,
            "kappa_95": [low, high],
        }
    if verification_ms:
        ordered = sorted(verification_ms)
        result["verification_p50_ms"] = ordered[len(ordered) // 2]
        result["verification_p95_ms"] = ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))]
    return result


def _ask(client: httpx.Client, query: str, attempts: int = 8) -> dict[str, Any]:
    """Una pregunta. Espera lo que pide `core` cuando se agota su cuota por clave."""
    for _ in range(attempts):
        response = client.post("/v1/answer", json={"query": query, "verifier": "llm"})
        if response.status_code != 429:
            break
        time.sleep(float(response.headers.get("Retry-After", "10")))
    response.raise_for_status()
    body: dict[str, Any] = response.json()
    if body.get("verification_status") in ("unavailable", "rejected"):
        raise RuntimeError(f"la respuesta quedó sin verificar: {body['verification_status']}")
    return body


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Acuerdo entre core y el verificador LLM")
    parser.add_argument("--answer", default="http://127.0.0.1:8100")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    key = os.environ["RAGMUR_API_KEY"]
    queries = yaml.safe_load(GOLDEN.read_text(encoding="utf-8"))
    answers = []
    with httpx.Client(base_url=args.answer, headers={"X-API-Key": key}, timeout=300) as client:
        for query in queries:
            body = _ask(client, query["query"])
            answers.append((query["id"], language(query["query"]), body))
    result = summarise(answers)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    sys.stdout.write(json.dumps(result, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
