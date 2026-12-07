"""Medida LLM como verificador con proveedor simulado (V05, sin red ni Ollama).

Cada test explica qué comprueba en su nombre: respuestas válidas e inválidas
(reintento y la inválida que queda como `unsupported`), reanudación,
presupuesto, orden de medida (confirmación, EU y selección) con sus mitades,
piloto (regla del 95 % y segundo fallo que deja formato inestable) y la
comprobación previa de `/api/tags` que sale con 2 sin medir.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from eval.settings import EvalSettings as Settings

from eval.phase1 import llm_verify, nli_data, nli_select
from ragmur_answer.llm.provider import ChatMessage, Completion

ROOT = Path(__file__).resolve().parents[3]
PROMPT = ROOT / "eval" / "phase1" / "prompts" / "verify_llm_v1.md"
TEMPLATE = PROMPT.read_text(encoding="utf-8")
SHORT = "fake-model"
MODEL = f"ollama_chat/{SHORT}"
DIGEST = "sha256:abc123"

MARKERS = {"supported": "[apoya]", "contradicted": "[contradice]", "unsupported": "[no_consta]"}


class _FakeProvider:
    """Proveedor simulado: responde el veredicto que marca la hipótesis."""

    def __init__(
        self,
        garbage_first_calls: int = 0,
        always_garbage: bool = False,
        garbage_text: str = "esto no es un json",
        fenced: bool = False,
    ) -> None:
        self.texts: list[str] = []
        self.seen_temperature: list[float] = []
        self.seen_seed: list[int | None] = []
        self.seen_max_tokens: list[int | None] = []
        self.seen_think: list[bool | None] = []
        self.garbage_first_calls = garbage_first_calls
        self.always_garbage = always_garbage
        self.garbage_text = garbage_text
        self.fenced = fenced
        self.calls = 0

    async def __call__(
        self,
        messages: list[ChatMessage],
        *,
        settings: Settings,
        temperature: float,
        seed: int | None,
        max_tokens: int | None,
        think: bool | None = None,
    ) -> Completion:
        self.calls += 1
        self.texts.append(messages[-1].content)
        self.seen_temperature.append(temperature)
        self.seen_seed.append(seed)
        self.seen_max_tokens.append(max_tokens)
        self.seen_think.append(think)
        if self.always_garbage or self.calls <= self.garbage_first_calls:
            return Completion(
                text=self.garbage_text,
                model="fake",
                prompt_tokens=1,
                completion_tokens=1,
                latency_ms=1.0,
                attempts=1,
            )
        text = messages[-1].content
        if MARKERS["supported"] in text:
            verdict = "apoya"
        elif MARKERS["contradicted"] in text:
            verdict = "contradice"
        else:
            verdict = "no_consta"
        body = json.dumps({"veredicto": verdict})
        if self.fenced:
            body = "```json\n" + body + "\n```"
        return Completion(
            text=body,
            model="fake",
            prompt_tokens=1,
            completion_tokens=1,
            latency_ms=1.0,
            attempts=1,
        )


def _ids_for(prefix: str, half: str, count: int) -> list[str]:
    """Ids cuyo hash cae en la mitad pedida (reparto de `half_of`)."""
    found: list[str] = []
    candidate = 0
    while len(found) < count:
        ident = f"{prefix}{candidate}"
        if nli_data.half_of(ident) == half:
            found.append(ident)
        candidate += 1
    return found


def _inferes_row(ident: str, label: str) -> dict[str, str]:
    return {
        "id": ident,
        "premise": f"texto de {ident}",
        "hypothesis": f"afirmación de {ident} {MARKERS[label]}",
        "label": label,
        "topic": "1",
        "anno": "Generate",
    }


def _eu_row(ident: str, label: str) -> dict[str, str]:
    return {
        "id": ident,
        "premise": f"texto europeo de {ident}",
        "hypothesis": f"afirmación europea de {ident} {MARKERS[label]}",
        "label": label,
        "document_id": "doc1",
    }


def _write(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict[str, str]]) -> None:
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )


def _base_args(tmp_path: Path, prepared: Path, eu_prepared: Path) -> list[str]:
    return [
        "--prepared",
        str(prepared),
        "--eu-prepared",
        str(eu_prepared),
        "--prompt",
        str(PROMPT),
        "--out",
        str(tmp_path / "llm-rows.jsonl"),
        "--model",
        MODEL,
        "--api-base",
        "http://ollama-falso:11434",
        "--timeout-seconds",
        "5",
        "--max-tokens",
        "64",
        "--concurrency",
        "1",
        "--heartbeat-seconds",
        "3600",
    ]


def _patch_env(monkeypatch: Any, fake: _FakeProvider) -> None:
    """Simula red Ollama y máquina: etiquetas, `ollama ps` y `nvidia-smi`."""
    monkeypatch.setattr(
        "eval.phase1.llm_verify.fetch_tags",
        lambda api_base, timeout: {"models": [{"name": SHORT, "digest": DIGEST}]},
    )
    monkeypatch.setattr(
        "eval.phase1.llm_verify.snapshot_machine",
        lambda ssh_host=None: {"ollama_ps": "nada", "nvidia_smi": "nada"},
    )
    monkeypatch.setattr("eval.phase1.llm_verify.complete", fake)


def _rows(out: Path) -> list[dict[str, Any]]:
    lines = out.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def test_parse_verdict_maps_labels_and_rejects_noise() -> None:
    """El JSON válido se traduce; el ruido no se inventa ningún veredicto."""
    assert llm_verify.parse_verdict('{"veredicto": "apoya"}') == "supported"
    assert llm_verify.parse_verdict('{"veredicto": "contradice"}') == "contradicted"
    assert llm_verify.parse_verdict('{"veredicto": "no_consta"}') == "unsupported"
    assert llm_verify.parse_verdict('```json\n{"veredicto": "apoya"}\n```') == "supported"
    assert llm_verify.parse_verdict("creo que apoya") is None
    assert llm_verify.parse_verdict('{"veredicto": "quizás"}') is None
    assert llm_verify.parse_verdict('{"otro": "apoya"}') is None
    assert llm_verify.parse_verdict("") is None


def test_pilot_rule_needs_two_failures_for_unstable() -> None:
    """El piloto pasa con 95 %; el formato inestable exige dos fallos seguidos."""
    assert llm_verify.pilot_passed(0.95) is True
    assert llm_verify.pilot_passed(0.949) is False
    assert llm_verify.format_unstable([0.90]) is False
    assert llm_verify.format_unstable([0.90, 0.90]) is True
    assert llm_verify.format_unstable([0.90, 0.96]) is False


def test_valid_rows_map_labels_with_fixed_settings(tmp_path: Path, monkeypatch: Any) -> None:
    """Filas válidas: veredicto traducido, `temperature=0`, `seed=7` y `max_tokens`."""
    conf = _ids_for("c", "confirmation", 1)
    sel = _ids_for("s", "selection", 1)
    prepared = tmp_path / "nli.json"
    eu_prepared = tmp_path / "eu.json"
    _write(
        prepared,
        [
            _inferes_row(conf[0], "supported"),
            _inferes_row(sel[0], "contradicted"),
        ],
    )
    _write(eu_prepared, [_eu_row("eu0#0", "unsupported")])
    fake = _FakeProvider()
    _patch_env(monkeypatch, fake)

    assert llm_verify.main(_base_args(tmp_path, prepared, eu_prepared)) == 0

    rows = _rows(tmp_path / "llm-rows.jsonl")
    by_id = {row["id"]: row for row in rows}
    assert by_id[conf[0]]["v"] == "supported"
    assert by_id[sel[0]]["v"] == "contradicted"
    assert by_id["eu0#0"]["v"] == "unsupported"
    assert all(row["invalid"] is False and row["first_try_ok"] is True for row in rows)
    assert all(row["attempts"] == 1 for row in rows)
    assert fake.seen_temperature and set(fake.seen_temperature) == {0.0}
    assert set(fake.seen_seed) == {7}
    assert set(fake.seen_max_tokens) == {64}
    summary = json.loads((tmp_path / "llm-rows.summary.json").read_text(encoding="utf-8"))
    assert summary["model"] == MODEL
    assert summary["ollama_digest"] == DIGEST
    assert summary["prompt_sha256"] == llm_verify.sha256_file(PROMPT)
    assert summary["complete"] is True
    assert summary["latency_ms"]["n"] == 3
    loaded = nli_select.load_llm_file(tmp_path / "llm-rows.jsonl")
    nli_select.check_halves([row for row in loaded if row["set"] == "inferes"], "test")


def test_retry_then_valid_counts_first_try_miss(tmp_path: Path, monkeypatch: Any) -> None:
    """Primera respuesta ilegible: reintenta y la válida cuenta sin ser a la primera."""
    conf = _ids_for("c", "confirmation", 1)
    prepared = tmp_path / "nli.json"
    eu_prepared = tmp_path / "eu.json"
    _write(prepared, [_inferes_row(conf[0], "supported")])
    _write(eu_prepared, [_eu_row("eu0#0", "unsupported")])
    fake = _FakeProvider(garbage_first_calls=1)
    _patch_env(monkeypatch, fake)

    assert llm_verify.main(_base_args(tmp_path, prepared, eu_prepared)) == 0

    by_id = {row["id"]: row for row in _rows(tmp_path / "llm-rows.jsonl")}
    assert by_id[conf[0]]["v"] == "supported"
    assert by_id[conf[0]]["first_try_ok"] is False
    assert by_id[conf[0]]["attempts"] == 2
    assert by_id[conf[0]]["invalid"] is False


def test_invalid_twice_is_unsupported_never_support(tmp_path: Path, monkeypatch: Any) -> None:
    """Ilegible tras el reintento: queda `unsupported` e inválida, nunca apoyo."""
    conf = _ids_for("c", "confirmation", 1)
    prepared = tmp_path / "nli.json"
    eu_prepared = tmp_path / "eu.json"
    _write(prepared, [_inferes_row(conf[0], "supported")])
    _write(eu_prepared, [_eu_row("eu0#0", "unsupported")])
    fake = _FakeProvider(always_garbage=True)
    _patch_env(monkeypatch, fake)

    assert llm_verify.main(_base_args(tmp_path, prepared, eu_prepared)) == 0

    rows = _rows(tmp_path / "llm-rows.jsonl")
    assert rows
    assert all(row["v"] == "unsupported" for row in rows)
    assert all(row["invalid"] is True and row["first_try_ok"] is False for row in rows)
    assert all(row["attempts"] == 2 for row in rows)
    summary = json.loads((tmp_path / "llm-rows.summary.json").read_text(encoding="utf-8"))
    assert summary["first_try_rate"] == 0.0


def test_resume_skips_done_ids(tmp_path: Path, monkeypatch: Any) -> None:
    """Al reanudar no se vuelve a llamar al LLM para los ids ya medidos."""
    conf = _ids_for("c", "confirmation", 2)
    prepared = tmp_path / "nli.json"
    eu_prepared = tmp_path / "eu.json"
    _write(prepared, [_inferes_row(conf[0], "supported"), _inferes_row(conf[1], "supported")])
    _write(eu_prepared, [_eu_row("eu0#0", "unsupported")])
    out = tmp_path / "llm-rows.jsonl"
    _write_jsonl(
        out,
        [{"id": conf[0], "y": "supported", "kind": "Generate", "set": "inferes", "v": "supported"}],
    )
    fake = _FakeProvider()
    _patch_env(monkeypatch, fake)

    assert llm_verify.main(_base_args(tmp_path, prepared, eu_prepared)) == 0

    rows = _rows(out)
    assert sorted(row["id"] for row in rows) == sorted([conf[0], conf[1], "eu0#0"])
    assert not any(conf[0] in text and "Recordatorio" in text for text in fake.texts)
    assert sum(1 for text in fake.texts if conf[0] in text and "Recordatorio" not in text) == 0


def test_budget_zero_stops_and_preserves(tmp_path: Path, monkeypatch: Any) -> None:
    """Con el presupuesto agotado no se mide nada nuevo y lo ya medido se conserva."""
    conf = _ids_for("c", "confirmation", 1)
    prepared = tmp_path / "nli.json"
    eu_prepared = tmp_path / "eu.json"
    _write(prepared, [_inferes_row(conf[0], "supported")])
    _write(eu_prepared, [_eu_row("eu0#0", "unsupported")])
    out = tmp_path / "llm-rows.jsonl"
    kept = {"id": conf[0], "y": "supported", "kind": "Generate", "set": "inferes", "v": "supported"}
    _write_jsonl(out, [kept])
    fake = _FakeProvider()
    _patch_env(monkeypatch, fake)

    args = [*_base_args(tmp_path, prepared, eu_prepared), "--budget-min", "0"]
    assert llm_verify.main(args) == 0

    assert fake.calls == 0
    assert _rows(out) == [kept]
    summary = json.loads((tmp_path / "llm-rows.summary.json").read_text(encoding="utf-8"))
    assert summary["complete"] is False
    assert summary["stopped_by_budget"] is True


def test_order_is_confirmation_then_eu_then_selection(tmp_path: Path, monkeypatch: Any) -> None:
    """El orden fijo es confirmación, EU dev y selección, cada bloque por id."""
    conf = _ids_for("oc", "confirmation", 2)
    sel = _ids_for("os", "selection", 2)
    prepared = tmp_path / "nli.json"
    eu_prepared = tmp_path / "eu.json"
    labels = ["supported", "contradicted"]
    _write(
        prepared,
        [_inferes_row(ident, label) for ident, label in zip(conf + sel, labels * 2, strict=True)],
    )
    _write(eu_prepared, [_eu_row("eu1#0", "unsupported"), _eu_row("eu0#0", "supported")])
    fake = _FakeProvider()
    _patch_env(monkeypatch, fake)

    assert llm_verify.main(_base_args(tmp_path, prepared, eu_prepared)) == 0

    inferes = [
        llm_verify.Item(
            id=r["id"],
            premise=r["premise"],
            hypothesis=r["hypothesis"],
            label=r["label"],
            kind="Generate",
            set="inferes",
        )
        for r in json.loads(prepared.read_text(encoding="utf-8"))
    ]
    eu = [
        llm_verify.Item(
            id=r["id"],
            premise=r["premise"],
            hypothesis=r["hypothesis"],
            label=r["label"],
            kind="eu_dev",
            set="eu",
        )
        for r in json.loads(eu_prepared.read_text(encoding="utf-8"))
    ]
    expected = [item.hypothesis for item in llm_verify.build_order(inferes, eu)]
    assert [item.id for item in llm_verify.build_order(inferes, eu)] == (
        [*sorted(conf), "eu0#0", "eu1#0", *sorted(sel)]
    )
    got = [next(h for h in expected if h in text) for text in fake.texts]
    assert got == expected


def test_pilot_measures_selection_head_and_reports_rate(tmp_path: Path, monkeypatch: Any) -> None:
    """El piloto mide solo la cabeza fija de selección e informa la tasa a la primera."""
    conf = _ids_for("pc", "confirmation", 1)
    sel = _ids_for("ps", "selection", 3)
    prepared = tmp_path / "nli.json"
    eu_prepared = tmp_path / "eu.json"
    _write(
        prepared,
        [_inferes_row(conf[0], "supported")]
        + [_inferes_row(ident, "unsupported") for ident in sel],
    )
    _write(eu_prepared, [_eu_row("eu0#0", "unsupported")])
    fake = _FakeProvider()
    _patch_env(monkeypatch, fake)

    args = [*_base_args(tmp_path, prepared, eu_prepared), "--pilot", "2"]
    assert llm_verify.main(args) == 0

    rows = _rows(tmp_path / "llm-rows.jsonl")
    assert sorted(row["id"] for row in rows) == sorted(sel[:2])
    summary = json.loads((tmp_path / "llm-rows.summary.json").read_text(encoding="utf-8"))
    assert summary["pilot"] == 2
    assert summary["first_try_rate"] == 1.0
    assert summary["pilot_pass"] is True


def test_pilot_all_garbage_fails_rate(tmp_path: Path, monkeypatch: Any) -> None:
    """Un piloto ilegible suspende la tasa pero tampoco inventa apoyos."""
    sel = _ids_for("pg", "selection", 2)
    prepared = tmp_path / "nli.json"
    eu_prepared = tmp_path / "eu.json"
    _write(prepared, [_inferes_row(ident, "supported") for ident in sel])
    _write(eu_prepared, [_eu_row("eu0#0", "unsupported")])
    fake = _FakeProvider(always_garbage=True)
    _patch_env(monkeypatch, fake)

    args = [*_base_args(tmp_path, prepared, eu_prepared), "--pilot", "2"]
    assert llm_verify.main(args) == 0

    rows = _rows(tmp_path / "llm-rows.jsonl")
    assert all(row["v"] == "unsupported" for row in rows)
    summary = json.loads((tmp_path / "llm-rows.summary.json").read_text(encoding="utf-8"))
    assert summary["first_try_rate"] == 0.0
    assert summary["pilot_pass"] is False


def test_missing_model_in_tags_exits_2_without_measuring(tmp_path: Path, monkeypatch: Any) -> None:
    """Si `/api/tags` no lista el modelo, sale con 2 sin llamar al LLM."""
    prepared = tmp_path / "nli.json"
    eu_prepared = tmp_path / "eu.json"
    _write(prepared, [_inferes_row("x0", "supported")])
    _write(eu_prepared, [_eu_row("eu0#0", "unsupported")])
    monkeypatch.setattr(
        "eval.phase1.llm_verify.fetch_tags",
        lambda api_base, timeout: {"models": [{"name": "otro-modelo", "digest": "sha256:x"}]},
    )
    monkeypatch.setattr(
        "eval.phase1.llm_verify.snapshot_machine",
        lambda ssh_host=None: {"ollama_ps": "nada", "nvidia_smi": "nada"},
    )
    fake = _FakeProvider()
    monkeypatch.setattr("eval.phase1.llm_verify.complete", fake)

    assert llm_verify.main(_base_args(tmp_path, prepared, eu_prepared)) == 2

    assert fake.calls == 0
    assert not (tmp_path / "llm-rows.jsonl").exists()


def test_fenced_json_counts_as_first_try(tmp_path: Path, monkeypatch: Any) -> None:
    """El JSON envuelto en cercas se acepta a la primera, sin reintento."""
    conf = _ids_for("c", "confirmation", 1)
    prepared = tmp_path / "nli.json"
    eu_prepared = tmp_path / "eu.json"
    _write(prepared, [_inferes_row(conf[0], "supported")])
    _write(eu_prepared, [_eu_row("eu0#0", "unsupported")])
    fake = _FakeProvider(fenced=True)
    _patch_env(monkeypatch, fake)

    assert llm_verify.main(_base_args(tmp_path, prepared, eu_prepared)) == 0

    rows = _rows(tmp_path / "llm-rows.jsonl")
    assert rows
    assert all(row["first_try_ok"] is True and row["attempts"] == 1 for row in rows)
    assert all(row["invalid"] is False for row in rows)
    assert all("veredicto" in str(row["raw"]) for row in rows)


def test_raw_saved_and_truncated(tmp_path: Path, monkeypatch: Any) -> None:
    """Cada fila guarda `raw` truncado: diagnostica sin guardar textos enteros."""
    conf = _ids_for("c", "confirmation", 1)
    prepared = tmp_path / "nli.json"
    eu_prepared = tmp_path / "eu.json"
    _write(prepared, [_inferes_row(conf[0], "supported")])
    _write(eu_prepared, [_eu_row("eu0#0", "unsupported")])
    fake = _FakeProvider(always_garbage=True, garbage_text="basura " * 500)
    _patch_env(monkeypatch, fake)

    assert llm_verify.main(_base_args(tmp_path, prepared, eu_prepared)) == 0

    rows = _rows(tmp_path / "llm-rows.jsonl")
    assert rows
    assert all("raw" in row for row in rows)
    assert all(len(str(row["raw"])) <= llm_verify.RAW_MAX_CHARS for row in rows)
    assert any(len(str(row["raw"])) == llm_verify.RAW_MAX_CHARS for row in rows)


class _Proc:
    """Salida simulada de `subprocess.run` para la foto de máquina."""

    def __init__(self, stdout: str = "", returncode: int = 0) -> None:
        self.stdout = stdout
        self.returncode = returncode


def test_snapshot_machine_local_without_host(monkeypatch: Any) -> None:
    """Sin anfitrión, la foto corre en local como siempre."""
    seen: list[list[str]] = []

    def fake_run(command: list[str], **kwargs: Any) -> _Proc:
        seen.append(list(command))
        return _Proc(stdout="salida simulada")

    monkeypatch.setattr("eval.phase1.llm_verify.subprocess.run", fake_run)

    info = llm_verify.snapshot_machine()

    assert set(info) == {"ollama_ps", "nvidia_smi"}
    assert seen[0] == ["ollama", "ps"]
    assert seen[1][0] == "nvidia-smi"
    assert all(value == "salida simulada" for value in info.values())


def test_snapshot_machine_uses_ssh_host(monkeypatch: Any) -> None:
    """Con anfitrión, la foto corre por SSH sin pedir clave ni colgarse."""
    seen: list[list[str]] = []

    def fake_run(command: list[str], **kwargs: Any) -> _Proc:
        seen.append(list(command))
        return _Proc(stdout="salida simulada")

    monkeypatch.setattr("eval.phase1.llm_verify.subprocess.run", fake_run)

    info = llm_verify.snapshot_machine("skynet-ts")

    assert set(info) == {"ollama_ps", "nvidia_smi"}
    assert len(seen) == 2
    for command in seen:
        assert command[:6] == [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=10",
            "skynet-ts",
        ]
    assert all(value == "salida simulada" for value in info.values())


def test_snapshot_machine_failure_recorded_without_raising(monkeypatch: Any) -> None:
    """Si el SSH falla, se registra el motivo y la medida no se tumba."""

    def fake_run(command: list[str], **kwargs: Any) -> _Proc:
        raise OSError("conexión simulada caída")

    monkeypatch.setattr("eval.phase1.llm_verify.subprocess.run", fake_run)

    info = llm_verify.snapshot_machine("skynet-ts")

    assert set(info) == {"ollama_ps", "nvidia_smi"}
    assert all(str(value).startswith("no disponible:") for value in info.values())


def test_main_passes_ssh_host_to_snapshot(tmp_path: Path, monkeypatch: Any) -> None:
    """`--ssh-host` llega a la foto de máquina y queda en el resumen."""
    conf = _ids_for("c", "confirmation", 1)
    prepared = tmp_path / "nli.json"
    eu_prepared = tmp_path / "eu.json"
    _write(prepared, [_inferes_row(conf[0], "supported")])
    _write(eu_prepared, [_eu_row("eu0#0", "unsupported")])
    monkeypatch.setattr(
        "eval.phase1.llm_verify.fetch_tags",
        lambda api_base, timeout: {"models": [{"name": SHORT, "digest": DIGEST}]},
    )
    seen_hosts: list[Any] = []

    def fake_snapshot(ssh_host: Any = None) -> dict[str, str]:
        seen_hosts.append(ssh_host)
        return {"ollama_ps": "nada", "nvidia_smi": "nada"}

    monkeypatch.setattr("eval.phase1.llm_verify.snapshot_machine", fake_snapshot)
    fake = _FakeProvider()
    monkeypatch.setattr("eval.phase1.llm_verify.complete", fake)

    args = [*_base_args(tmp_path, prepared, eu_prepared), "--ssh-host", "skynet-ts"]
    assert llm_verify.main(args) == 0

    assert seen_hosts == ["skynet-ts", "skynet-ts"]
    summary = json.loads((tmp_path / "llm-rows.summary.json").read_text(encoding="utf-8"))
    assert summary["settings"]["ssh_host"] == "skynet-ts"


def test_prompt_forbids_extra_text_and_keeps_criterion() -> None:
    """El prompt prohíbe texto extra y conserva criterio y mapa intactos."""
    assert "fuera del JSON" in TEMPLATE
    assert "cercas" in TEMPLATE
    assert '"apoya": solo si el texto dice la afirmación' in TEMPLATE
    assert '"contradice": solo si el texto dice lo contrario' in TEMPLATE
    assert '"no_consta": en cualquier otro caso' in TEMPLATE
    assert '{"veredicto": "apoya" | "contradice" | "no_consta"}' in TEMPLATE
    assert llm_verify.TEXTO_MARK in TEMPLATE and llm_verify.AFIRMACION_MARK in TEMPLATE


def test_resolve_max_tokens_uses_model_map(monkeypatch: Any) -> None:
    """El mapa resuelve por modelo: los que piensan usan 1024, el resto 256."""
    monkeypatch.delenv("LLM_MAX_TOKENS", raising=False)
    assert llm_verify.resolve_max_tokens("ollama_chat/gemma4:12b") == 1024
    assert llm_verify.resolve_max_tokens("gemma4:12b") == 1024
    assert llm_verify.resolve_max_tokens("ollama_chat/gpt-oss:20b") == 1024
    assert llm_verify.resolve_max_tokens("ollama_chat/otro-modelo") == 256
    monkeypatch.setenv("LLM_MAX_TOKENS", "77")
    assert llm_verify.resolve_max_tokens("ollama_chat/otro-modelo") == 77
    assert llm_verify.resolve_max_tokens("ollama_chat/gemma4:12b") == 1024


def test_resolve_max_tokens_flag_overrides_map(monkeypatch: Any) -> None:
    """El flag `--max-tokens` manda sobre el mapa por modelo."""
    monkeypatch.delenv("LLM_MAX_TOKENS", raising=False)
    assert llm_verify.resolve_max_tokens("ollama_chat/gemma4:12b", 64) == 64
    assert llm_verify.resolve_max_tokens("ollama_chat/otro-modelo", 64) == 64


def test_summary_records_resolved_max_tokens(tmp_path: Path, monkeypatch: Any) -> None:
    """Sin flag, el resumen registra el `max_tokens` del mapa y llega al LLM."""
    conf = _ids_for("c", "confirmation", 1)
    prepared = tmp_path / "nli.json"
    eu_prepared = tmp_path / "eu.json"
    _write(prepared, [_inferes_row(conf[0], "supported")])
    _write(eu_prepared, [_eu_row("eu0#0", "unsupported")])
    monkeypatch.delenv("LLM_MAX_TOKENS", raising=False)
    monkeypatch.setattr(
        "eval.phase1.llm_verify.fetch_tags",
        lambda api_base, timeout: {"models": [{"name": "gemma4:12b", "digest": DIGEST}]},
    )
    monkeypatch.setattr(
        "eval.phase1.llm_verify.snapshot_machine",
        lambda ssh_host=None: {"ollama_ps": "nada", "nvidia_smi": "nada"},
    )
    fake = _FakeProvider()
    monkeypatch.setattr("eval.phase1.llm_verify.complete", fake)
    args = [
        "--prepared",
        str(prepared),
        "--eu-prepared",
        str(eu_prepared),
        "--prompt",
        str(PROMPT),
        "--out",
        str(tmp_path / "llm-rows.jsonl"),
        "--model",
        "ollama_chat/gemma4:12b",
        "--api-base",
        "http://ollama-falso:11434",
        "--timeout-seconds",
        "5",
        "--concurrency",
        "1",
        "--heartbeat-seconds",
        "3600",
    ]
    assert llm_verify.main(args) == 0

    assert set(fake.seen_max_tokens) == {1024}
    summary = json.loads((tmp_path / "llm-rows.summary.json").read_text(encoding="utf-8"))
    assert summary["settings"]["max_tokens"] == 1024


def test_snapshot_machine_ssh_uses_docker_exec(monkeypatch: Any) -> None:
    """Por SSH, `ollama ps` corre dentro del contenedor con `docker exec`."""
    seen: list[list[str]] = []

    def fake_run(command: list[str], **kwargs: Any) -> _Proc:
        seen.append(list(command))
        return _Proc(stdout="salida simulada")

    monkeypatch.setattr("eval.phase1.llm_verify.subprocess.run", fake_run)

    info = llm_verify.snapshot_machine("skynet-ts")

    assert set(info) == {"ollama_ps", "nvidia_smi"}
    assert seen[0] == [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=10",
        "skynet-ts",
        "docker exec ollama-general ollama ps",
    ]
    assert seen[1][:6] == [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=10",
        "skynet-ts",
    ]
    assert "docker exec" not in seen[1][6]


def test_resolve_think_uses_model_map() -> None:
    """El mapa apaga el pensamiento de `gemma4:12b`; el resto decide solo."""
    assert llm_verify.resolve_think("ollama_chat/gemma4:12b") is False
    assert llm_verify.resolve_think("gemma4:12b") is False
    assert llm_verify.resolve_think("ollama_chat/otro-modelo") is None
    assert llm_verify.resolve_think("ollama_chat/gpt-oss:20b") is None


def test_resolve_think_flag_overrides_map() -> None:
    """El flag `--think` manda sobre el mapa por modelo."""
    assert llm_verify.resolve_think("ollama_chat/gemma4:12b", True) is True
    assert llm_verify.resolve_think("ollama_chat/gemma4:12b", False) is False
    assert llm_verify.resolve_think("ollama_chat/otro-modelo", True) is True
    assert llm_verify.resolve_think("ollama_chat/otro-modelo", False) is False


def _think_args(
    tmp_path: Path, prepared: Path, eu_prepared: Path, model: str, *extra: str
) -> list[str]:
    return [
        "--prepared",
        str(prepared),
        "--eu-prepared",
        str(eu_prepared),
        "--prompt",
        str(PROMPT),
        "--out",
        str(tmp_path / "llm-rows.jsonl"),
        "--model",
        model,
        "--api-base",
        "http://ollama-falso:11434",
        "--timeout-seconds",
        "5",
        "--concurrency",
        "1",
        "--heartbeat-seconds",
        "3600",
        *extra,
    ]


def test_think_auto_uses_map_and_summary_records_it(tmp_path: Path, monkeypatch: Any) -> None:
    """Por defecto (`auto`), `gemma4:12b` mide con `think=False` y queda en el resumen."""
    conf = _ids_for("c", "confirmation", 1)
    prepared = tmp_path / "nli.json"
    eu_prepared = tmp_path / "eu.json"
    _write(prepared, [_inferes_row(conf[0], "supported")])
    _write(eu_prepared, [_eu_row("eu0#0", "unsupported")])
    monkeypatch.delenv("LLM_MAX_TOKENS", raising=False)
    monkeypatch.setattr(
        "eval.phase1.llm_verify.fetch_tags",
        lambda api_base, timeout: {"models": [{"name": "gemma4:12b", "digest": DIGEST}]},
    )
    monkeypatch.setattr(
        "eval.phase1.llm_verify.snapshot_machine",
        lambda ssh_host=None: {"ollama_ps": "nada", "nvidia_smi": "nada"},
    )
    fake = _FakeProvider()
    monkeypatch.setattr("eval.phase1.llm_verify.complete", fake)

    assert (
        llm_verify.main(_think_args(tmp_path, prepared, eu_prepared, "ollama_chat/gemma4:12b")) == 0
    )

    assert fake.seen_think and set(fake.seen_think) == {False}
    summary = json.loads((tmp_path / "llm-rows.summary.json").read_text(encoding="utf-8"))
    assert summary["settings"]["think"] is False
    assert summary["settings"]["max_tokens"] == 1024


def test_think_none_not_sent_and_summary_records_none(tmp_path: Path, monkeypatch: Any) -> None:
    """Sin mapa, `think` es `None`: no se envía nada y el resumen lo registra."""
    conf = _ids_for("c", "confirmation", 1)
    prepared = tmp_path / "nli.json"
    eu_prepared = tmp_path / "eu.json"
    _write(prepared, [_inferes_row(conf[0], "supported")])
    _write(eu_prepared, [_eu_row("eu0#0", "unsupported")])
    monkeypatch.delenv("LLM_MAX_TOKENS", raising=False)
    monkeypatch.setattr(
        "eval.phase1.llm_verify.fetch_tags",
        lambda api_base, timeout: {"models": [{"name": "otro-modelo", "digest": DIGEST}]},
    )
    monkeypatch.setattr(
        "eval.phase1.llm_verify.snapshot_machine",
        lambda ssh_host=None: {"ollama_ps": "nada", "nvidia_smi": "nada"},
    )
    fake = _FakeProvider()
    monkeypatch.setattr("eval.phase1.llm_verify.complete", fake)

    assert (
        llm_verify.main(_think_args(tmp_path, prepared, eu_prepared, "ollama_chat/otro-modelo"))
        == 0
    )

    assert fake.seen_think and set(fake.seen_think) == {None}
    summary = json.loads((tmp_path / "llm-rows.summary.json").read_text(encoding="utf-8"))
    assert summary["settings"]["think"] is None


def test_think_flag_overrides_map(tmp_path: Path, monkeypatch: Any) -> None:
    """`--think on` enciende aunque el mapa diga que no; `--think off` apaga al resto."""
    conf = _ids_for("c", "confirmation", 1)
    prepared = tmp_path / "nli.json"
    eu_prepared = tmp_path / "eu.json"
    _write(prepared, [_inferes_row(conf[0], "supported")])
    _write(eu_prepared, [_eu_row("eu0#0", "unsupported")])
    monkeypatch.delenv("LLM_MAX_TOKENS", raising=False)
    monkeypatch.setattr(
        "eval.phase1.llm_verify.fetch_tags",
        lambda api_base, timeout: {"models": [{"name": "gemma4:12b", "digest": DIGEST}]},
    )
    monkeypatch.setattr(
        "eval.phase1.llm_verify.snapshot_machine",
        lambda ssh_host=None: {"ollama_ps": "nada", "nvidia_smi": "nada"},
    )
    fake = _FakeProvider()
    monkeypatch.setattr("eval.phase1.llm_verify.complete", fake)

    args = _think_args(tmp_path, prepared, eu_prepared, "ollama_chat/gemma4:12b", "--think", "on")
    assert llm_verify.main(args) == 0

    assert fake.seen_think and set(fake.seen_think) == {True}
    summary = json.loads((tmp_path / "llm-rows.summary.json").read_text(encoding="utf-8"))
    assert summary["settings"]["think"] is True
