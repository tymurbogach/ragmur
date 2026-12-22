"""Juez LLM: dice si una respuesta de Ragmur da la información de la respuesta correcta.

Regla 2 desde DECISIONS.md §3.98: en `eval/` un LLM puede juzgar respuestas. Límites
de este módulo:

- El juez nunca es el modelo que redacta en Ragmur: se corregiría a sí mismo. Por eso
  solo hay jueces en la nube (un segundo modelo local no cabe en la GPU, §3.78).
- Toda llamada pasa por `ragmur_answer.llm.provider` (regla 7).
- El juez no sustituye a la nota del programa: las dos se guardan lado a lado.
- Las claves se leen al crear los ajustes y nunca se escriben ni se registran.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sqlite3
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Literal

from dotenv import dotenv_values
from pydantic import SecretStr

from ragmur_answer.core.config import LLMSettings
from ragmur_answer.llm import provider

Verdict = Literal["correct", "partial", "incorrect", "invalid", "error"]
Route = Literal["groq", "gemini", "opencode-go"]

LABELS: Final[dict[str, Verdict]] = {
    "correct": "correct",
    "partial": "partial",
    "incorrect": "incorrect",
}
OPENCODE_GO_BASE: Final[str] = "https://opencode.ai/inference/go/openai/v1"
OPENCODE_DB: Final[Path] = Path.home() / ".local/share/opencode/opencode.db"
REPO_ENV: Final[Path] = Path(__file__).resolve().parent.parent / ".env"
# Groq reserva `max_tokens` de su cupo por minuto en cada llamada: con 4.096 el cupo se
# agotaba tras dos o tres llamadas. 1.024 deja sitio al razonamiento de `gpt-oss`.
MAX_TOKENS: Final[int] = 1024
TIMEOUT_SECONDS: Final[float] = 180.0
CONCURRENCY: Final[int] = 2
# `provider` espera como mucho 10 s ante un 429. Los proveedores gratuitos cortan por
# minuto, así que el juez vuelve a intentarlo tras esperas más largas.
RATE_LIMIT_WAITS: Final[tuple[float, ...]] = (15.0, 30.0, 60.0)
QUOTA_STRIKES: Final[int] = 3
JSON_OBJECT: Final[re.Pattern[str]] = re.compile(r"\{.*\}", re.DOTALL)

SYSTEM_PROMPT: Final[str] = """\
You grade the answers of a question-answering system. You get a question, one or more \
reference answers written by people, and the system's answer. Decide if the system's \
answer gives the information of a reference answer.

- correct: it states the reference information. Other wording, extra detail or a \
fuller form is fine, if nothing in the answer contradicts the reference.
- partial: it states only part of the reference information, or it states the \
reference information together with a different value that conflicts with it.
- incorrect: it does not state the reference information, it states something else, \
or it says that it does not know.

Ignore citation marks such as [1]. Do not use your own knowledge of the topic: compare \
only with the references.

Reply with one JSON object and nothing else:
{"verdict": "correct" | "partial" | "incorrect", "reason": "<one short sentence>"}"""


class JudgeConfigError(Exception):
    """Falta una clave o el juez no existe."""


@dataclass(frozen=True)
class Judge:
    """Un modelo juez y el camino para llegar a él."""

    id: str
    model: str
    route: Route
    family: str


# Modelos en la nube que sirven de juez o de escritor de preguntas. Cupos medidos el
# 2026-12-21: Groq da 100 peticiones al día por modelo y OpenCode Go tiene un tope mensual.
JUDGES: Final[dict[str, Judge]] = {
    judge.id: judge
    for judge in (
        Judge("gemini-flash", "gemini/gemini-2.5-flash", "gemini", "Google Gemini"),
        Judge("gpt-oss", "groq/openai/gpt-oss-120b", "groq", "OpenAI gpt-oss"),
        Judge("gpt-oss-20b", "groq/openai/gpt-oss-20b", "groq", "OpenAI gpt-oss"),
        Judge("deepseek-flash", "openai/deepseek-v4.1-flash", "opencode-go", "DeepSeek"),
        Judge("glm-flash", "openai/glm-5.3-flash", "opencode-go", "Zhipu GLM"),
    )
}


@dataclass(frozen=True)
class Grade:
    """La nota del juez para una respuesta."""

    verdict: Verdict
    reason: str
    seconds: float


def _opencode_key(integration: str) -> str | None:
    """Clave guardada por OpenCode para un proveedor. Solo lectura."""
    if not OPENCODE_DB.is_file():
        return None
    database = sqlite3.connect(f"file:{OPENCODE_DB}?mode=ro", uri=True)
    try:
        row = database.execute(
            "select value from credential where integration_id=? order by active desc",
            (integration,),
        ).fetchone()
    finally:
        database.close()
    return None if row is None else str(json.loads(row[0])["key"])


def judge_settings(judge: Judge) -> LLMSettings:
    """Ajustes de `provider` para un juez. Falla pronto si falta su clave."""
    values: dict[str, Any] = {
        "llm_model": judge.model,
        "llm_timeout_seconds": TIMEOUT_SECONDS,
        "llm_max_retries": 2,
        "llm_max_tokens": MAX_TOKENS,
    }
    if judge.route == "groq":
        key = os.environ.get("GROQ_API_KEY") or _opencode_key("groq")
    elif judge.route == "gemini":
        key = os.environ.get("GEMINI_API_KEY") or _opencode_key("google")
    else:
        key = dotenv_values(REPO_ENV).get("LLM_API_KEY") if REPO_ENV.is_file() else None
        values["llm_api_base"] = OPENCODE_GO_BASE
        values["llm_extra_headers"] = {
            "x-opencode-session": "ragmur-judge",
            "User-Agent": "rag-answer/0.1",
        }
    if not key:
        raise JudgeConfigError(f"no API key for judge {judge.id} ({judge.route})")
    values["llm_api_key"] = SecretStr(key)
    return LLMSettings(_env_file=None, **values)


def judge_message(question: str, references: Sequence[str], answer: str) -> str:
    """El mensaje del usuario: pregunta, respuestas de referencia y respuesta a juzgar."""
    listed = "\n".join(f"- {reference}" for reference in references)
    return f"Question:\n{question}\n\nReference answers:\n{listed}\n\nSystem answer:\n{answer}"


def parse_verdict(text: str) -> tuple[Verdict, str]:
    """Lee la etiqueta del juez. Todo lo que no sea una etiqueta válida es `invalid`."""
    match = JSON_OBJECT.search(text)
    if match:
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict):
            verdict = LABELS.get(str(data.get("verdict", "")).strip().lower())
            if verdict is not None:
                return verdict, str(data.get("reason", "")).strip()
    return LABELS.get(text.strip().strip(".").lower(), "invalid"), ""


async def complete_patiently(
    messages: Sequence[provider.ChatMessage], *, settings: LLMSettings
) -> provider.Completion:
    """`provider.complete` que, ante un 429 repetido, espera `RATE_LIMIT_WAITS` y repite.

    Tras la última espera deja salir el `LLMRateLimited`. Los demás errores salen ya.
    """
    for wait in RATE_LIMIT_WAITS:
        try:
            return await provider.complete(
                messages, settings=settings, temperature=0.0, think=settings.llm_think
            )
        except provider.LLMRateLimited:
            await asyncio.sleep(wait)
    return await provider.complete(
        messages, settings=settings, temperature=0.0, think=settings.llm_think
    )


async def grade(
    question: str, references: Sequence[str], answer: str, *, settings: LLMSettings
) -> Grade:
    """Pide la nota al juez. Un error del LLM da `error`, no para el examen.

    Ante un 429 repetido espera `RATE_LIMIT_WAITS` antes de rendirse.
    """
    messages = [
        provider.ChatMessage("system", SYSTEM_PROMPT),
        provider.ChatMessage("user", judge_message(question, references, answer)),
    ]
    started = time.perf_counter()
    try:
        completion = await complete_patiently(messages, settings=settings)
    except provider.LLMError as exc:
        return Grade("error", type(exc).__name__, round(time.perf_counter() - started, 2))
    verdict, reason = parse_verdict(completion.text)
    return Grade(verdict, reason, round(time.perf_counter() - started, 2))


async def grade_many(
    items: Sequence[tuple[str, Sequence[str], str]],
    *,
    settings: LLMSettings,
    concurrency: int = CONCURRENCY,
) -> list[Grade]:
    """Nota de cada `(pregunta, referencias, respuesta)`, en el mismo orden.

    Tras `QUOTA_STRIKES` cuotas agotadas seguidas, el resto queda sin nota: un cupo
    diario no vuelve en minutos y esperar solo alargaría la ejecución.
    """
    gate = asyncio.Semaphore(concurrency)
    strikes = 0

    async def one(item: tuple[str, Sequence[str], str]) -> Grade:
        nonlocal strikes
        async with gate:
            if strikes >= QUOTA_STRIKES:
                return Grade("error", "skipped: quota", 0.0)
            result = await grade(*item, settings=settings)
            strikes = strikes + 1 if result.reason == "LLMRateLimited" else 0
            return result

    return list(await asyncio.gather(*(one(item) for item in items)))
