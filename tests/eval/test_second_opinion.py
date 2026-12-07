"""Pruebas de la combinación de veredictos, sin modelos."""

from typing import Any

import pytest

from eval import second_opinion
from eval.phase1 import nli_data


def test_policy_verdict_combines_base_and_llm() -> None:
    verdict = second_opinion.policy_verdict
    assert verdict("either", "weak", "supported") == "supported"
    assert verdict("either", "contradicted", "unsupported") == "contradicted"
    assert verdict("both", "supported", "unsupported") == "unsupported"
    assert verdict("llm", "supported", "contradicted") == "contradicted"
    with pytest.raises(ValueError, match="desconocida"):
        verdict("other", "weak", "weak")


def _rows() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    ids: dict[str, str] = {}
    number = 0
    while len(ids) < 2:
        ids.setdefault(nli_data.half_of(str(number)), str(number))
        number += 1
    main: list[dict[str, Any]] = []
    llm: list[dict[str, Any]] = []
    for pair_id in ids.values():
        main.append({"id": pair_id, "y": "supported", "kind": "Generate", "e": 0.1, "c": 0.0})
        llm.append({"id": pair_id, "y": "supported", "set": "inferes", "v": "supported"})
    eu = [
        {"id": "e1", "y": "supported", "e": 0.99, "c": 0.0},
        {"id": "e2", "y": "unsupported", "e": 0.1, "c": 0.0},
    ]
    llm += [
        {"id": "e1", "y": "supported", "set": "eu", "v": "unsupported"},
        {"id": "e2", "y": "unsupported", "set": "eu", "v": "supported"},
    ]
    return {"rows": main, "eu_rows": eu}, llm


def test_table_scores_each_policy_per_split() -> None:
    nli, llm = _rows()
    figures = second_opinion.table(nli, llm)
    assert figures["confirmation"]["base"].recall == 0.0
    assert figures["confirmation"]["either"].recall == 1.0
    assert figures["eu"]["base"].fs == 0.0
    assert figures["eu"]["either"].fs == 1.0
    assert second_opinion.passes(figures, "either") is False


def test_table_rejects_missing_pairs() -> None:
    nli, llm = _rows()
    with pytest.raises(ValueError, match="ids distintos"):
        second_opinion.table(nli, llm[:-1])
