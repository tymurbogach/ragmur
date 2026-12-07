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
