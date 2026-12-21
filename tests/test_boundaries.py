"""Límites entre servicios (regla 10 de `AGENTS.md`), verificados sobre el código.

- `answer` no importa nada del paquete `ragmur` (`core`).
- `core` no importa `ragmur_answer` ni ningún SDK de LLM.
- El cliente MCP (`clients/mcp`) no importa ninguno de los dos servicios.
- La instalación bloqueada de `answer` no trae torch ni librerías de GPU.
"""

import ast
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE_SRC = ROOT / "services" / "core" / "src"
ANSWER_SRC = ROOT / "services" / "answer" / "src"
MCP_SRC = ROOT / "clients" / "mcp" / "src"
LLM_SDKS = {"litellm", "openai", "anthropic", "ragmur_answer"}


def _imported_roots(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(item.name.split(".")[0] for item in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def _scan(base: Path) -> dict[Path, set[str]]:
    files = sorted(base.rglob("*.py"))
    assert files, f"sin ficheros en {base}"
    return {path: _imported_roots(path) for path in files}


def test_answer_does_not_import_core() -> None:
    offenders = [p for p, roots in _scan(ANSWER_SRC).items() if "ragmur" in roots]
    assert offenders == []


def test_core_does_not_import_answer_or_llm_sdks() -> None:
    offenders = [p for p, roots in _scan(CORE_SRC).items() if roots & LLM_SDKS]
    assert offenders == []


def test_mcp_client_imports_neither_service() -> None:
    offenders = [p for p, roots in _scan(MCP_SRC).items() if roots & {"ragmur", "ragmur_answer"}]
    assert offenders == []


def test_answer_domain_does_not_import_the_api_or_fastapi() -> None:
    domain = ("client", "generation", "llm", "verification")
    for package in domain:
        for path, roots in _scan(ANSWER_SRC / "ragmur_answer" / package).items():
            assert "fastapi" not in roots, path
            assert "ragmur_answer.api" not in path.read_text(encoding="utf-8"), path


def _closure(packages: dict[str, dict[str, object]], start: str) -> set[str]:
    seen: set[str] = set()
    pending = [start]
    while pending:
        name = pending.pop()
        if name in seen:
            continue
        seen.add(name)
        entry = packages[name]
        for dep in entry.get("dependencies", []):  # type: ignore[attr-defined]
            pending.append(dep["name"])
    return seen


def test_answer_lock_has_no_torch() -> None:
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    packages = {pkg["name"]: pkg for pkg in lock["package"]}
    closure = _closure(packages, "ragmur-answer")
    heavy = {name for name in closure if name == "torch" or name.startswith("nvidia-")}
    assert heavy == set()
    assert "litellm" in closure


def test_core_lock_has_no_llm_sdk() -> None:
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    packages = {pkg["name"]: pkg for pkg in lock["package"]}
    closure = _closure(packages, "ragmur")
    assert not closure & {"litellm", "openai", "anthropic"}


def test_mcp_lock_has_no_torch_or_llm_sdk() -> None:
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    packages = {pkg["name"]: pkg for pkg in lock["package"]}
    closure = _closure(packages, "ragmur-mcp")
    assert "mcp" in closure
    assert not closure & {"torch", "litellm", "openai", "anthropic", "ragmur", "ragmur-answer"}
    assert not {name for name in closure if name.startswith("nvidia-")}
