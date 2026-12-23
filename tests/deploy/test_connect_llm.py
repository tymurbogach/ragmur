"""Pruebas de la fusión del fichero de entorno de `answer`, sin tocar ningún servidor."""

import pytest

from deploy import connect_llm


def test_merge_env_keeps_other_lines_and_replaces_existing_keys() -> None:
    current = "# nota\nADMIN_TOKEN=abc\nLLM_MODEL='openai/old'\n"
    merged = connect_llm.merge_env(current, {"LLM_MODEL": "openai/new", "LLM_API_KEY": "k"})
    assert merged == "# nota\nADMIN_TOKEN=abc\nLLM_MODEL='openai/new'\nLLM_API_KEY='k'\n"


def test_merge_env_rejects_values_that_break_the_quoting() -> None:
    with pytest.raises(ValueError, match="LLM_API_KEY"):
        connect_llm.merge_env("", {"LLM_API_KEY": "a'b"})


def test_read_value_strips_quotes() -> None:
    assert connect_llm.read_value("ADMIN_TOKEN='abc'\n", "ADMIN_TOKEN") == "abc"
    assert connect_llm.read_value("OTHER=1\n", "ADMIN_TOKEN") == ""


def test_model_and_address_must_be_written(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sin modelo no se conecta nada: un valor por defecto podría sacar documentos de casa."""
    monkeypatch.setattr("sys.argv", ["connect_llm.py"])
    monkeypatch.setattr(connect_llm, "run", lambda *_, **__: pytest.fail("must not run"))
    with pytest.raises(SystemExit) as stop:
        connect_llm.main()
    assert stop.value.code == 2
