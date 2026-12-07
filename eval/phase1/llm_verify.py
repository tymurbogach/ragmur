"""Mide un LLM local como verificador sobre los pares de práctica (V05).

Vocabulario mínimo para quien lee esto por primera vez:

- **LLM** (*modelo de lenguaje grande*): una IA que escribe texto. Aquí actúa
  como juez: lee cada texto y dice si apoya, contradice o no dice nada sobre
  la afirmación.
- **Par**: un texto (premisa) más una afirmación (hipótesis) con su etiqueta
  humana (`supported`, `contradicted` o `unsupported`). La etiqueta correcta
  sale del conjunto, nunca del LLM.
- **Semilla** (`seed`): número que fija el muestreo aleatorio del modelo para
  que la misma petición devuelva la misma respuesta.
- **Mitades**: reparto determinista de los pares por el hash de su id
  (`nli_data.half_of`). Se mide primero la mitad de confirmación, después EU
  dev y al final la de selección.
- **Piloto**: medida corta (100 pares fijos de selección) que solo comprueba
  formato y tiempo antes de medir entero.
- **Latido**: mensaje periódico que demuestra que la medida sigue viva.
- **Presupuesto**: minutos máximos de medida; al agotarse se para y se
  conserva lo medido para reanudar después.

La orden corre en el portátil y llama al Ollama de Skynet por la red, siempre
por `ragmur_answer.llm.provider` (regla 7). No descarga modelos ni toca sellados:
solo lee los preparados del portátil (`nli.json` y `eu_dev.json`) y añade
filas a `llm-rows.jsonl`, una por par, con el veredicto ya traducido a
`supported` / `contradicted` / `unsupported` para que `nli_select` las puntúe,
más la respuesta cruda truncada (`raw`) para diagnosticar el formato.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import os
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from eval.phase1 import nli_data
from eval.settings import EvalSettings as Settings
from ragmur_answer.llm.provider import ChatMessage, Completion, LLMError, complete

logger = logging.getLogger(__name__)

# Ajustes congelados de la medida: sin muestreo, semilla fija y 4 peticiones
# a la vez. `max_tokens` llega por argumento, por mapa de modelo o por entorno;
# `think` llega por `--think` (`on`/`off`/`auto`), por mapa de modelo o `None`.
TEMPERATURE: float = 0.0
SEED: int = 7
CONCURRENCY: int = 4
DEFAULT_MAX_TOKENS: int = 256
DEFAULT_BUDGET_MIN: float = 120.0
DEFAULT_HEARTBEAT_SECONDS: float = 30.0
DEFAULT_TIMEOUT_SECONDS: float = 60.0

# Presupuesto de respuesta por modelo (nombre corto, sin prefijo de proveedor).
# Los modelos que piensan (`thinking`) gastan el presupuesto en el
# razonamiento interno y dejan la respuesta vacía si no cabe: con pares reales
# el pensamiento agota 256 y el contenido llega vacío (`done_reason=length`).
# Por eso estos modelos miden con 1024; el resto sigue con 256.
MODEL_MAX_TOKENS: dict[str, int] = {
    "gemma4:12b": 1024,
    "gpt-oss:20b": 1024,
}

# Razonamiento interno por modelo (nombre corto, sin prefijo de proveedor).
# `gemma4:12b` piensa en campo aparte (`thinking`) y con pares reales no
# termina nunca: ni 1024 tokens bastan y el contenido llega vacío
# (`done:length`). Con `"think": false` directo a Ollama responde en 12
# tokens (`done:stop`) y LiteLLM acepta y pasa el parámetro `think`.
# Por eso este modelo mide con `think=False`; el resto usa `None`
# (no se envía nada y el modelo decide).
MODEL_THINK: dict[str, bool] = {
    "gemma4:12b": False,
}

# La fila guarda la respuesta cruda truncada a este largo: basta para
# diagnosticar el formato sin guardar textos enteros.
RAW_MAX_CHARS: int = 500

# El piloto aprueba con al menos el 95 % legible a la primera; dos pilotos
# seguidos por debajo dejan el modelo como «formato inestable».
PILOT_PASS_RATE: float = 0.95

# Etiquetas del prompt (`veredicto`) a etiquetas del conjunto (`v`).
LABEL_MAP: dict[str, str] = {
    "apoya": "supported",
    "contradice": "contradicted",
    "no_consta": "unsupported",
}

FORMAT_REMINDER: str = (
    "Recordatorio de formato: responde únicamente con el JSON "
    '{"veredicto": "apoya" | "contradice" | "no_consta"}, sin más texto.'
)

TEXTO_MARK: str = "{{TEXTO}}"
AFIRMACION_MARK: str = "{{AFIRMACION}}"

CompleteFn = Callable[..., Coroutine[Any, Any, Completion]]


class TagsError(RuntimeError):
    """El servidor Ollama no respondió o no lista el modelo."""


@dataclass(frozen=True, slots=True)
class Item:
    """Un par a medir: textos, etiqueta humana y procedencia."""

    id: str
    premise: str
    hypothesis: str
    label: str
    kind: str
    set: str


def sha256_file(path: Path) -> str:
    """Calcula la huella SHA-256 de un fichero (para el registro)."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def load_prompt(path: Path) -> str:
    """Lee el prompt congelado y exige sus dos huecos (`{{TEXTO}}`, `{{AFIRMACION}}`)."""
    try:
        template = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"no se pudo leer el prompt en {path}: {exc}") from exc
    if TEXTO_MARK not in template or AFIRMACION_MARK not in template:
        raise ValueError(f"el prompt en {path} necesita {TEXTO_MARK} y {AFIRMACION_MARK}")
    return template


def render_prompt(template: str, premise: str, hypothesis: str) -> str:
    """Rellena el prompt con el texto y la afirmación del par."""
    return template.replace(TEXTO_MARK, premise).replace(AFIRMACION_MARK, hypothesis)


def parse_verdict(text: str) -> str | None:
    """Traduce la respuesta del LLM a `supported` / `contradicted` / `unsupported`.

    Acepta el JSON solo o envuelto en cercas de código. Cualquier otra cosa
    (texto libre, campo ausente, valor desconocido) es ilegible y devuelve
    `None`: nunca se inventa un apoyo.
    """
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 2:
            cleaned = "\n".join(lines[1:])
            if cleaned.rstrip().endswith("```"):
                cleaned = cleaned.rstrip()[: -len("```")]
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        payload = json.loads(cleaned[start : end + 1])
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    raw = payload.get("veredicto")
    if not isinstance(raw, str):
        return None
    return LABEL_MAP.get(raw.strip().lower())


def pilot_passed(first_try_rate: float) -> bool:
    """Dice si el piloto aprueba: al menos el 95 % legible a la primera."""
    return first_try_rate >= PILOT_PASS_RATE


def format_unstable(rates: list[float]) -> bool:
    """Dos pilotos seguidos por debajo del 95 % dejan el formato inestable."""
    return len(rates) >= 2 and all(rate < PILOT_PASS_RATE for rate in rates[-2:])


def percentile(sorted_values: list[float], pct: float) -> float:
    """Percentil por interpolación lineal sobre valores ya ordenados."""
    if not sorted_values:
        return 0.0
    rank = (len(sorted_values) - 1) * pct / 100.0
    low = int(rank)
    frac = rank - low
    if low + 1 >= len(sorted_values):
        return sorted_values[-1]
    return sorted_values[low] + frac * (sorted_values[low + 1] - sorted_values[low])


def load_pairs(prepared: Path, eu_prepared: Path) -> tuple[list[Item], list[Item]]:
    """Lee los preparados del portátil: práctica InferES y desarrollo EU.

    De InferES solo entran los pares principales (todo lo que no sea
    `Automated`); EU entra entera. No abre ningún sellado: solo estos dos
    ficheros preparados.
    """
    try:
        raw_main = json.loads(prepared.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"preparado InferES ilegible en {prepared}: {exc}") from exc
    try:
        raw_eu = json.loads(eu_prepared.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"preparado EU ilegible en {eu_prepared}: {exc}") from exc
    if not isinstance(raw_main, list) or not isinstance(raw_eu, list):
        raise ValueError("los preparados deben ser listas de pares")
    inferes = [
        Item(
            id=str(row["id"]),
            premise=str(row["premise"]),
            hypothesis=str(row["hypothesis"]),
            label=str(row["label"]),
            kind=str(row.get("anno", "Generate")),
            set="inferes",
        )
        for row in raw_main
        if isinstance(row, dict) and row.get("anno") != "Automated"
    ]
    eu = [
        Item(
            id=str(row["id"]),
            premise=str(row["premise"]),
            hypothesis=str(row["hypothesis"]),
            label=str(row["label"]),
            kind="eu_dev",
            set="eu",
        )
        for row in raw_eu
        if isinstance(row, dict)
    ]
    if not inferes:
        raise ValueError("el preparado InferES no trae pares principales")
    if not eu:
        raise ValueError("el preparado EU no trae pares")
    return inferes, eu


def build_order(inferes: list[Item], eu: list[Item]) -> list[Item]:
    """Orden fijo de medida: confirmación, EU dev y selección, cada bloque por id."""
    confirmation = sorted(
        (item for item in inferes if nli_data.half_of(item.id) == "confirmation"),
        key=lambda item: item.id,
    )
    selection = sorted(
        (item for item in inferes if nli_data.half_of(item.id) == "selection"),
        key=lambda item: item.id,
    )
    return [*confirmation, *sorted(eu, key=lambda item: item.id), *selection]


def selection_head(inferes: list[Item], count: int) -> list[Item]:
    """Primeros `count` pares fijos de la mitad de selección (para el piloto)."""
    ordered = sorted(
        (item for item in inferes if nli_data.half_of(item.id) == "selection"),
        key=lambda item: item.id,
    )
    return ordered[:count]


def fetch_tags(api_base: str, timeout_seconds: float) -> dict[str, Any]:
    """Lee `GET /api/tags` del servidor Ollama sin descargar nada."""
    url = api_base.rstrip("/") + "/api/tags"
    request = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise TagsError(f"no se pudo leer {url}: {exc}") from exc
    if not isinstance(payload, dict):
        raise TagsError(f"{url} devolvió algo que no es un objeto JSON")
    return payload


def find_model_digest(tags: dict[str, Any], short_model: str) -> str | None:
    """Busca el modelo en la lista de Ollama y devuelve su id (`digest`)."""
    models = tags.get("models")
    if not isinstance(models, list):
        return None
    for entry in models:
        if isinstance(entry, dict) and entry.get("name") == short_model:
            digest = entry.get("digest")
            return str(digest) if digest else None
    return None


def short_model_name(model: str) -> str:
    """Quita el prefijo del proveedor (`ollama_chat/gemma4:12b` → `gemma4:12b`)."""
    return model.split("/", 1)[1] if "/" in model else model


def resolve_max_tokens(model: str, explicit: int | None = None) -> int:
    """Presupuesto de respuesta: el flag manda, luego el mapa por modelo.

    Sin flag, el modelo corto que está en `MODEL_MAX_TOKENS` usa su valor;
    cualquier otro modelo usa `LLM_MAX_TOKENS` del entorno o 256.
    """
    if explicit is not None:
        return explicit
    short = short_model_name(model)
    if short in MODEL_MAX_TOKENS:
        return MODEL_MAX_TOKENS[short]
    return int(os.environ.get("LLM_MAX_TOKENS", str(DEFAULT_MAX_TOKENS)))


def resolve_think(model: str, explicit: bool | None = None) -> bool | None:
    """Razonamiento interno: el flag manda, luego el mapa por modelo.

    Sin flag, el modelo corto que está en `MODEL_THINK` usa su valor;
    cualquier otro modelo usa `None` (no se envía nada y el modelo decide).
    """
    if explicit is not None:
        return explicit
    return MODEL_THINK.get(short_model_name(model))


def snapshot_machine(ssh_host: str | None = None) -> dict[str, str]:
    """Foto de `ollama ps` y `nvidia-smi` para el registro. Nunca falla.

    Sin anfitrión (cadena vacía o nada) corre en local, como siempre. Con
    `--ssh-host` (p. ej. `skynet-ts`, donde viven Ollama y la GPU) ejecuta
    esas dos órdenes por SSH en ese anfitrión (`ssh -o BatchMode=yes
    -o ConnectTimeout=10 <anfitrión> ...`). En el anfitrión no existe el
    programa `ollama`, así que se pide dentro del contenedor
    (`docker exec ollama-general ollama ps`); `nvidia-smi` sí corre
    directamente. Si el SSH falla, se registra
    el motivo sin tumbar la medida.
    """
    host = (ssh_host or "").strip() or None
    if host is None:
        commands = {
            "ollama_ps": ["ollama", "ps"],
            "nvidia_smi": [
                "nvidia-smi",
                "--query-gpu=index,name,memory.used,memory.total,utilization.gpu",
                "--format=csv",
            ],
        }
    else:
        prefix = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host]
        commands = {
            "ollama_ps": [*prefix, "docker exec ollama-general ollama ps"],
            "nvidia_smi": [
                *prefix,
                "nvidia-smi "
                "--query-gpu=index,name,memory.used,memory.total,utilization.gpu "
                "--format=csv",
            ],
        }
    info: dict[str, str] = {}
    for key, command in commands.items():
        try:
            proc = subprocess.run(command, capture_output=True, text=True, timeout=20)
            output = (proc.stdout or "").strip()[:4000]
            info[key] = output if output else f"salida vacía (código {proc.returncode})"
        except Exception as exc:
            info[key] = f"no disponible: {exc}"
    return info


async def judge_pair(
    item: Item,
    *,
    settings: Settings,
    template: str,
    max_tokens: int,
    think: bool | None = None,
    call: CompleteFn | None = None,
) -> dict[str, Any]:
    """Juzga un par con el LLM: un intento y, si sale ilegible, un reintento.

    La respuesta ilegible tras el reintento cuenta como `unsupported` y queda
    marcada como inválida. Nunca cuenta como apoyo.
    """
    impl: CompleteFn = complete if call is None else call
    first = render_prompt(template, item.premise, item.hypothesis)
    started = time.monotonic()
    attempts = 0
    error: str | None = None
    try:
        first_text = (
            await impl(
                [ChatMessage(role="user", content=first)],
                settings=settings,
                temperature=TEMPERATURE,
                seed=SEED,
                max_tokens=max_tokens,
                think=think,
            )
        ).text
        attempts += 1
    except LLMError as exc:
        first_text = ""
        error = f"{type(exc).__name__}"
    raw_text = first_text
    verdict = parse_verdict(first_text) if first_text else None
    if verdict is not None:
        latency_ms = (time.monotonic() - started) * 1000.0
        return _row(
            item,
            verdict,
            invalid=False,
            first_try_ok=True,
            attempts=attempts,
            latency_ms=latency_ms,
            error=error,
            raw=raw_text,
        )
    reminder = first + "\n\n" + FORMAT_REMINDER
    try:
        second_text = (
            await impl(
                [ChatMessage(role="user", content=reminder)],
                settings=settings,
                temperature=TEMPERATURE,
                seed=SEED,
                max_tokens=max_tokens,
                think=think,
            )
        ).text
        attempts += 1
    except LLMError as exc:
        second_text = ""
        error = f"{type(exc).__name__}"
    raw_text = second_text
    verdict = parse_verdict(second_text) if second_text else None
    latency_ms = (time.monotonic() - started) * 1000.0
    if verdict is None:
        return _row(
            item,
            "unsupported",
            invalid=True,
            first_try_ok=False,
            attempts=attempts,
            latency_ms=latency_ms,
            error=error,
            raw=raw_text,
        )
    return _row(
        item,
        verdict,
        invalid=False,
        first_try_ok=False,
        attempts=attempts,
        latency_ms=latency_ms,
        error=error,
        raw=raw_text,
    )


def _row(
    item: Item,
    verdict: str,
    *,
    invalid: bool,
    first_try_ok: bool,
    attempts: int,
    latency_ms: float,
    error: str | None,
    raw: str,
) -> dict[str, Any]:
    """Una fila de `llm-rows.jsonl`: veredicto más diagnóstico de formato.

    `raw` guarda la respuesta cruda del último intento, truncada a
    `RAW_MAX_CHARS`: basta para diagnosticar el formato sin guardar textos
    enteros.
    """
    row: dict[str, Any] = {
        "id": item.id,
        "y": item.label,
        "kind": item.kind,
        "set": item.set,
        "v": verdict,
        "invalid": invalid,
        "first_try_ok": first_try_ok,
        "attempts": attempts,
        "latency_ms": round(latency_ms, 1),
        "raw": raw[:RAW_MAX_CHARS],
    }
    if error is not None:
        row["error"] = error
    return row


async def _gather_batch(
    batch: list[Item],
    *,
    settings: Settings,
    template: str,
    max_tokens: int,
    think: bool | None = None,
    call: CompleteFn | None,
) -> list[dict[str, Any]]:
    """Juzga un lote en concurrencia; el resultado conserva el orden de entrada."""
    return list(
        await asyncio.gather(
            *(
                judge_pair(
                    item,
                    settings=settings,
                    template=template,
                    max_tokens=max_tokens,
                    think=think,
                    call=call,
                )
                for item in batch
            )
        )
    )


def run_batch(
    batch: list[Item],
    *,
    settings: Settings,
    template: str,
    max_tokens: int,
    think: bool | None = None,
    call: CompleteFn | None = None,
) -> list[dict[str, Any]]:
    """Juzga un lote de pares con el LLM (punto de inyección de los tests)."""
    return asyncio.run(
        _gather_batch(
            batch,
            settings=settings,
            template=template,
            max_tokens=max_tokens,
            think=think,
            call=call,
        )
    )


def read_done_ids(out_path: Path) -> set[str]:
    """Ids ya medidos en una ejecución anterior, para reanudar sin repetir."""
    done: set[str] = set()
    if not out_path.is_file():
        return done
    for line in out_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("id") is not None:
            done.add(str(row["id"]))
    return done


def read_latencies(out_path: Path) -> list[float]:
    """Latencias por par guardadas en el fichero de filas (para p50/p95)."""
    latencies: list[float] = []
    if not out_path.is_file():
        return latencies
    for line in out_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and isinstance(row.get("latency_ms"), (int, float)):
            latencies.append(float(row["latency_ms"]))
    return latencies


def append_rows(out_path: Path, rows: list[dict[str, Any]]) -> None:
    """Añade filas al fichero de salida, una por línea, con volcado inmediato."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("a", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        handle.flush()


def write_json(path: Path, payload: dict[str, Any]) -> None:
    """Escribe un JSON de registro de forma atómica (temporal más renombre)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(path.name + ".tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(path)


def build_parser() -> argparse.ArgumentParser:
    """Define la línea de órdenes de la medida."""
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.llm_verify")
    parser.add_argument(
        "--prepared", type=Path, required=True, help="preparado InferES del portátil (nli.json)"
    )
    parser.add_argument(
        "--eu-prepared", type=Path, required=True, help="preparado EU del portátil (eu_dev.json)"
    )
    parser.add_argument(
        "--prompt", type=Path, required=True, help="prompt congelado (verify_llm_v1.md)"
    )
    parser.add_argument(
        "--out",
        type=Path,
        required=True,
        help="fichero de filas (llm-rows.jsonl, se añade fila a fila)",
    )
    parser.add_argument("--model", default=None, help="modelo Ollama (por defecto, LLM_MODEL)")
    parser.add_argument(
        "--api-base", default=None, help="base del servidor Ollama (por defecto, LLM_API_BASE)"
    )
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=None,
        help="plazo por petición (por defecto, LLM_TIMEOUT_SECONDS o 60)",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=None,
        help="tope de respuesta (por defecto, mapa por modelo y luego LLM_MAX_TOKENS o 256)",
    )
    parser.add_argument(
        "--think",
        choices=("on", "off", "auto"),
        default="auto",
        help="razonamiento interno: on lo enciende, off lo apaga, auto usa el mapa por modelo",
    )
    parser.add_argument(
        "--concurrency", type=int, default=CONCURRENCY, help="peticiones a la vez (por defecto, 4)"
    )
    parser.add_argument(
        "--budget-min",
        type=float,
        default=DEFAULT_BUDGET_MIN,
        help="minutos máximos de medida (por defecto, 120)",
    )
    parser.add_argument(
        "--pilot",
        type=int,
        default=None,
        help="solo los N primeros pares fijos de selección (formato y tiempo)",
    )
    parser.add_argument(
        "--heartbeat-seconds",
        type=float,
        default=DEFAULT_HEARTBEAT_SECONDS,
        help="latido de progreso cada N segundos (por defecto, 30)",
    )
    parser.add_argument(
        "--summary", type=Path, default=None, help="resumen JSON (por defecto, junto a --out)"
    )
    parser.add_argument(
        "--ssh-host",
        default="",
        help="anfitrión SSH para la foto de máquina (p. ej. skynet-ts; vacío = local)",
    )
    return parser


def settings_from_args(args: argparse.Namespace) -> Settings:
    """Construye los ajustes desde la orden, con los del entorno como respaldo."""
    model = args.model or os.environ.get("LLM_MODEL")
    api_base = args.api_base or os.environ.get("LLM_API_BASE")
    if not model:
        raise ValueError("falta el modelo: --model o LLM_MODEL (p. ej. ollama_chat/gemma4:12b)")
    if not api_base:
        raise ValueError("falta la base: --api-base o LLM_API_BASE")
    timeout = args.timeout_seconds
    if timeout is None:
        timeout = float(os.environ.get("LLM_TIMEOUT_SECONDS", str(DEFAULT_TIMEOUT_SECONDS)))
    max_tokens = resolve_max_tokens(model, args.max_tokens)
    api_key = os.environ.get("LLM_API_KEY")
    values: dict[str, Any] = {
        "_env_file": None,
        "database_url": "postgresql+asyncpg://localhost/llm-verify",
        "api_key_hmac_secret": "llm-verify-local",
        "llm_model": model,
        "llm_api_base": api_base,
        "llm_timeout_seconds": timeout,
        "llm_max_tokens": max_tokens,
    }
    if api_key:
        values["llm_api_key"] = api_key
    return Settings(**values)


def main(argv: list[str] | None = None) -> int:
    """Mide el LLM como verificador y escribe filas más resumen. Sale con 2 sin medir."""
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.concurrency < 1:
        logger.error("la concurrencia debe ser al menos 1")
        return 2
    if args.pilot is not None and args.pilot < 1:
        logger.error("el piloto debe pedir al menos 1 par")
        return 2
    try:
        template = load_prompt(args.prompt)
    except ValueError as exc:
        logger.error("%s", exc)
        return 2
    prompt_sha = sha256_file(args.prompt)
    try:
        settings = settings_from_args(args)
    except Exception as exc:
        logger.error("ajustes inválidos: %s", exc)
        return 2
    assert settings.llm_model is not None and settings.llm_api_base is not None
    short = short_model_name(settings.llm_model)
    try:
        tags = fetch_tags(settings.llm_api_base, min(settings.llm_timeout_seconds, 30.0))
    except TagsError as exc:
        logger.error("%s", exc)
        return 2
    digest = find_model_digest(tags, short)
    if digest is None:
        logger.error("el modelo %s no está en /api/tags: sin medir (nunca se descarga)", short)
        return 2
    try:
        inferes, eu = load_pairs(args.prepared, args.eu_prepared)
    except ValueError as exc:
        logger.error("%s", exc)
        return 2
    if args.pilot is not None:
        ordered = selection_head(inferes, args.pilot)
        logger.info("piloto: %d pares fijos de selección (solo formato y tiempo)", len(ordered))
    else:
        ordered = build_order(inferes, eu)
    done = read_done_ids(args.out)
    pending = [item for item in ordered if item.id not in done]
    logger.info(
        "modelo %s (%s): %d pares en orden, %d ya hechos, %d pendientes",
        short,
        digest,
        len(ordered),
        len(done),
        len(pending),
    )
    machine_start = snapshot_machine(args.ssh_host)
    summary_path = args.summary or args.out.parent / (args.out.stem + ".summary.json")
    heartbeat_path = args.out.parent / (args.out.stem + ".heartbeat.json")
    max_tokens = settings.llm_max_tokens
    think = resolve_think(settings.llm_model, {"on": True, "off": False, "auto": None}[args.think])
    deadline = time.monotonic() + max(0.0, args.budget_min) * 60.0
    started = time.monotonic()
    measured = 0
    first_try_ok = 0
    stopped_by_budget = False
    last_beat = started
    for begin in range(0, len(pending), args.concurrency):
        if time.monotonic() >= deadline:
            stopped_by_budget = True
            logger.warning(
                "presupuesto de %.1f min agotado: se conserva lo medido (%d pares nuevos)",
                args.budget_min,
                measured,
            )
            break
        batch = pending[begin : begin + args.concurrency]
        try:
            rows = run_batch(
                batch, settings=settings, template=template, max_tokens=max_tokens, think=think
            )
        except (LLMError, OSError, RuntimeError) as exc:
            logger.error("el lote falló sin dejar filas: %s", exc)
            return 2
        append_rows(args.out, rows)
        measured += len(rows)
        first_try_ok += sum(1 for row in rows if row.get("first_try_ok") is True)
        now = time.monotonic()
        if now - last_beat >= args.heartbeat_seconds:
            last_beat = now
            write_json(
                heartbeat_path,
                {
                    "done": len(done) + measured,
                    "total": len(ordered),
                    "elapsed_s": round(now - started, 1),
                },
            )
            logger.info(
                "latido: %d/%d pares (%.1f s)", len(done) + measured, len(ordered), now - started
            )
    machine_end = snapshot_machine(args.ssh_host)
    latencies = sorted(read_latencies(args.out))
    first_try_rate = (first_try_ok / measured) if measured else None
    pilot_flag = args.pilot is not None
    summary: dict[str, Any] = {
        "model": settings.llm_model,
        "model_short": short,
        "ollama_digest": digest,
        "prompt": str(args.prompt),
        "prompt_sha256": prompt_sha,
        "settings": {
            "temperature": TEMPERATURE,
            "seed": SEED,
            "max_tokens": max_tokens,
            "think": think,
            "concurrency": args.concurrency,
            "timeout_seconds": settings.llm_timeout_seconds,
            "api_base": settings.llm_api_base,
            "budget_min": args.budget_min,
            "ssh_host": args.ssh_host,
        },
        "order": {"total": len(ordered), "resumed": len(done), "measured": measured},
        "first_try_rate": first_try_rate,
        "pilot": args.pilot,
        "pilot_pass": (
            pilot_passed(first_try_rate) if pilot_flag and first_try_rate is not None else None
        ),
        "latency_ms": {
            "p50": percentile(latencies, 50),
            "p95": percentile(latencies, 95),
            "n": len(latencies),
        },
        "machine_start": machine_start,
        "machine_end": machine_end,
        "elapsed_s": round(time.monotonic() - started, 1),
        "complete": not stopped_by_budget and measured == len(pending),
        "stopped_by_budget": stopped_by_budget,
    }
    write_json(summary_path, summary)
    if pilot_flag and first_try_rate is not None:
        logger.info(
            "piloto: legible a la primera %.1f %% (pasa: %s)",
            first_try_rate * 100.0,
            pilot_passed(first_try_rate),
        )
    logger.info(
        "resumen en %s: %d pares nuevos, completo: %s", summary_path, measured, summary["complete"]
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
