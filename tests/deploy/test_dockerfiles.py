"""Cada imagen copia el manifiesto de todos los miembros del espacio de trabajo.

`uv sync --locked` falla si falta uno, y eso solo se vería al desplegar.
"""

import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("service", ["core", "answer"])
def test_image_copies_every_workspace_manifest(service: str) -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dockerfile = (ROOT / "services" / service / "Dockerfile").read_text(encoding="utf-8")

    missing = [
        member
        for member in project["tool"]["uv"]["workspace"]["members"]
        if f"COPY {member}/pyproject.toml ./{member}/pyproject.toml" not in dockerfile
    ]

    assert missing == []
