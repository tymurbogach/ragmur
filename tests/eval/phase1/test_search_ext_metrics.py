"""Métricas del motor search_ext con resultados conocidos a mano.

El cálculo real en la RTX 5080 lo hace `search_ext_compute` sobre Skynet. Aquí
se prueba lo mismo en pequeño: recall, MRR y nDCG graduado sobre listas
ordenadas inventadas, con el valor esperado calculado a mano.
"""

import math

import pytest
from eval.phase1.search_ext_data import (
    dcg_at_k,
    dedup,
    make_case,
    ndcg_at_k,
    rate_with_wilson,
    recall_at_k,
    rr_at,
    summarize_rows,
)


def test_ranking_perfecto_da_unos() -> None:
    """Todo relevante arriba: recall, MRR y nDCG valen 1."""
    ranked = ["a", "b", "c"]
    relevant = {"a", "b"}
    grades = {"a": 1, "b": 1}
    assert recall_at_k(ranked, relevant, 5) == pytest.approx(1.0)
    assert rr_at(ranked, relevant, 10) == pytest.approx(1.0)
    assert ndcg_at_k(ranked, grades, 10) == pytest.approx(1.0)


def test_sin_acierto_da_ceros() -> None:
    """Nada relevante en la lista: todo vale 0."""
    ranked = ["x", "y", "z"]
    assert recall_at_k(ranked, {"a"}, 30) == 0.0
    assert rr_at(ranked, {"a"}, 10) == 0.0
    assert ndcg_at_k(ranked, {"a": 1}, 10) == 0.0


def test_acierto_en_el_puesto_5() -> None:
    """Un relevante en el puesto 5: recall 1, MRR 0,2 y nDCG 1/log2(6)."""
    ranked = ["x1", "x2", "x3", "x4", "rel"]
    relevant = {"rel"}
    grades = {"rel": 1}
    assert recall_at_k(ranked, relevant, 5) == pytest.approx(1.0)
    assert recall_at_k(ranked, relevant, 10) == pytest.approx(1.0)
    assert recall_at_k(ranked, relevant, 30) == pytest.approx(1.0)
    assert rr_at(ranked, relevant, 10) == pytest.approx(0.2)
    assert ndcg_at_k(ranked, grades, 10) == pytest.approx(1.0 / math.log2(6), abs=1e-4)


def test_acierto_en_el_puesto_11() -> None:
    """Puesto 11: fuera del top 10 pero dentro del top 30."""
    ranked = [f"x{i}" for i in range(10)] + ["rel"]
    relevant = {"rel"}
    assert recall_at_k(ranked, relevant, 5) == 0.0
    assert recall_at_k(ranked, relevant, 10) == 0.0
    assert recall_at_k(ranked, relevant, 30) == pytest.approx(1.0)
    assert rr_at(ranked, relevant, 10) == 0.0
    assert ndcg_at_k(ranked, {"rel": 1}, 10) == 0.0


def test_acierto_en_el_puesto_31() -> None:
    """Puesto 31: fuera de todos los cortes."""
    ranked = [f"x{i}" for i in range(30)] + ["rel"]
    relevant = {"rel"}
    assert recall_at_k(ranked, relevant, 30) == 0.0
    assert rr_at(ranked, relevant, 10) == 0.0
    assert ndcg_at_k(ranked, {"rel": 1}, 10) == 0.0


def test_ndcg_graduado_con_notas_3_2_1() -> None:
    """Notas A=3, B=2, C=1 con orden [B, C, A]: DCG ≈ 7,1309 y nDCG ≈ 0,7592.

    A mano, con DCG = (2^nota-1)/log2(puesto+1): puesto 1 nota 2 → 3/1,
    puesto 2 nota 1 → 1/log2(3), puesto 3 nota 3 → 7/log2(4). El ideal
    ordena 3, 2, 1: 7/1 + 3/log2(3) + 1/log2(4).
    """
    grades = {"a": 3, "b": 2, "c": 1}
    ranked = ["b", "c", "a"]
    dcg = 3.0 / math.log2(2) + 1.0 / math.log2(3) + 7.0 / math.log2(4)
    ideal = 7.0 / math.log2(2) + 3.0 / math.log2(3) + 1.0 / math.log2(4)
    assert dcg_at_k(ranked, grades, 10) == pytest.approx(dcg)
    assert ndcg_at_k(ranked, grades, 10) == pytest.approx(dcg / ideal)
    assert ndcg_at_k(ranked, grades, 10) == pytest.approx(0.7592, abs=1e-4)


def test_duplicados_cuentan_una_vez() -> None:
    """Un empate del buscador (mismo id repetido) no infla el recall."""
    ranked = ["rel", "rel", "x", "rel"]
    assert dedup(ranked) == ["rel", "x"]
    assert recall_at_k(ranked, {"rel", "otro"}, 5) == pytest.approx(0.5)
    assert rr_at(ranked, {"rel"}, 10) == pytest.approx(1.0)


def test_agregado_por_etapa_y_mitad() -> None:
    """Dos casos (uno por mitad): n, recall con Wilson, MRR y nDCG por etapa."""
    rows = [
        {"id": "q1", "dense": ["a"], "bm25": ["x"], "fusion": ["a"], "rerank": ["a"], "ms": 100.0},
        {"id": "q2", "dense": ["x"], "bm25": ["b"], "fusion": ["x"], "rerank": ["b"], "ms": 300.0},
    ]
    grades = {"q1": {"a": 1}, "q2": {"b": 1}}
    halves = {"q1": "selection", "q2": "confirmation"}
    summary = summarize_rows(rows, grades, halves)
    assert summary["n_cases"] == 2
    assert summary["latency_ms"] == {"p50": 300.0, "p95": 300.0}
    dense_all = summary["stages"]["dense"]["all"]
    assert dense_all["n"] == 2
    assert dense_all["recall"]["@5"]["rate"] == pytest.approx(0.5)
    assert dense_all["recall"]["@5"]["n"] == 2
    assert dense_all["recall"]["@5"]["wilson_lo"] <= 0.5 <= dense_all["recall"]["@5"]["wilson_hi"]
    assert dense_all["mrr10"] == pytest.approx(0.5)
    assert dense_all["ndcg10"] == pytest.approx(0.5)
    assert summary["stages"]["dense"]["selection"]["n"] == 1
    assert summary["stages"]["dense"]["confirmation"]["n"] == 1
    assert summary["stages"]["rerank"]["all"]["recall"]["@5"]["rate"] == pytest.approx(1.0)


def test_tasa_con_wilson() -> None:
    """3 de 4 con Wilson al 95 %: la tasa 0,75 cae dentro del intervalo."""
    entry = rate_with_wilson(3, 4)
    assert entry["rate"] == pytest.approx(0.75)
    assert entry["n"] == 4
    assert entry["wilson_lo"] <= 0.75 <= entry["wilson_hi"]


def test_caso_con_mitad_del_hash() -> None:
    """La mitad del caso sale del hash del id, igual que `nli_data`."""
    from eval.phase1.nli_data import half_of

    case = make_case("miracl-es-dev:1", "pregunta", {"d1": 1})
    assert case.half == half_of("miracl-es-dev:1")
    assert case.relevant == ("d1",) and case.grades == (1,)
