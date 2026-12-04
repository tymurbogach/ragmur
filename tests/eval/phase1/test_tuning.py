"""Barridos de ajuste R10 con datos inventados (sin red ni GPU).

El calculo real sobre los volcados de Skynet lo hace el informe
`eval/results/tuning-2026-12-04.*`. Aqui se prueba lo mismo en pequeno:
la rejilla de umbrales, las tasas FS/recall con Wilson, las dos reglas
de eleccion, el veredicto fuera del intervalo y la tabla de recall@k
con datos inventados. Ningun dato real entra en Git.
"""

from itertools import pairwise

import pytest

from eval.phase1 import tuning


def _pairs() -> list[tuning.VerifierPair]:
    """Seis pares inventados: tres apoyados y tres sin apoyo, dos mitades."""
    return [
        tuning.VerifierPair(prob=0.95, supported=True, half="selection"),
        tuning.VerifierPair(prob=0.80, supported=True, half="selection"),
        tuning.VerifierPair(prob=0.30, supported=False, half="selection"),
        tuning.VerifierPair(prob=0.92, supported=True, half="confirmation"),
        tuning.VerifierPair(prob=0.60, supported=False, half="confirmation"),
        tuning.VerifierPair(prob=0.10, supported=False, half="confirmation"),
    ]


def test_rejilla_cubre_050_a_099_en_pasos_de_001() -> None:
    """La rejilla por defecto tiene 50 umbrales, del 0,50 al 0,99."""
    grid = tuning.threshold_grid()
    assert len(grid) == 50
    assert grid[0] == 0.50
    assert grid[-1] == 0.99
    assert all(round(b - a, 2) == 0.01 for a, b in pairwise(grid))


def test_rejilla_rechaza_paso_no_positivo_y_rango_invertido() -> None:
    """Paso cero o minimo mayor que maximo fallan cerrado."""
    with pytest.raises(ValueError, match="positivo"):
        tuning.threshold_grid(step=0.0)
    with pytest.raises(ValueError, match="minimo"):
        tuning.threshold_grid(lo=0.9, hi=0.5)


def test_stats_at_cuenta_fs_y_recall_con_wilson() -> None:
    """A 0,90 acepta dos apoyados y ningun falso: FS 0 y recall 2/3."""
    stats = tuning.stats_at(_pairs(), 0.90)
    assert stats.n == 6
    assert stats.n_pos == 3
    assert stats.n_neg == 3
    assert stats.fs == 0.0
    assert stats.recall == pytest.approx(2 / 3)
    assert stats.fs_lo <= stats.fs <= stats.fs_hi
    assert stats.rec_lo <= stats.recall <= stats.rec_hi


def test_stats_at_sin_pares_da_cero_con_intervalo_abierto() -> None:
    """Sin pares no hay tasas: 0 con intervalo (0, 1)."""
    stats = tuning.stats_at([], 0.90)
    assert stats.fs == 0.0
    assert stats.recall == 0.0
    assert (stats.fs_lo, stats.fs_hi) == (0.0, 1.0)


def test_sweep_excluye_test_oficial_de_la_eleccion() -> None:
    """Las filas de test oficial no eligen: se barren aparte."""
    pairs = [
        *_pairs(),
        tuning.VerifierPair(prob=0.99, supported=False, half="selection", official_test=True),
    ]
    points = tuning.sweep_verifier(pairs, [0.90])
    assert points[0].selection.n == 3
    assert points[0].confirmation.n == 3
    assert points[0].combined.n == 6
    chosen = tuning.stats_at([pair for pair in pairs if pair.official_test], 0.90)
    assert chosen.n == 1


def test_pick_by_recall_no_empeora_fs() -> None:
    """Elige el mayor recall entre los umbrales que no suben el FS."""
    points = tuning.sweep_verifier(_pairs(), tuning.threshold_grid())
    current = next(point for point in points if point.threshold == 0.90)
    chosen = tuning.pick_by_recall(points, current.selection.fs)
    assert chosen is not None
    assert chosen.selection.fs <= current.selection.fs + 1e-12
    assert chosen.selection.recall >= current.selection.recall - 1e-12


def test_pick_by_fs_no_empeora_recall() -> None:
    """Elige el menor FS entre los umbrales que no bajan el recall."""
    points = tuning.sweep_verifier(_pairs(), tuning.threshold_grid())
    current = next(point for point in points if point.threshold == 0.90)
    chosen = tuning.pick_by_fs(points, current.selection.recall)
    assert chosen is not None
    assert chosen.selection.recall >= current.selection.recall - 1e-12
    assert chosen.selection.fs <= current.selection.fs + 1e-12


def test_pick_sin_elegibles_devuelve_none() -> None:
    """Si ningun umbral cumple la condicion, no hay propuesta."""
    points = tuning.sweep_verifier(_pairs(), [0.90])
    assert tuning.pick_by_recall(points, -1.0) is None
    assert tuning.pick_by_fs(points, 2.0) is None


def test_improvement_counts_pide_salir_del_margen() -> None:
    """La mejora cuenta fuera del intervalo, no en el borde ni dentro."""
    assert tuning.improvement_counts(0.03, 0.04, 0.06, "lower") is True
    assert tuning.improvement_counts(0.04, 0.04, 0.06, "lower") is False
    assert tuning.improvement_counts(0.05, 0.04, 0.06, "lower") is False
    assert tuning.improvement_counts(0.07, 0.04, 0.06, "higher") is True
    assert tuning.improvement_counts(0.06, 0.04, 0.06, "higher") is False
    assert tuning.improvement_counts(0.05, 0.04, 0.06, "higher") is False


def _rows() -> list[tuning.SearchRow]:
    """Tres preguntas inventadas con listas cortas y mitades."""
    return [
        tuning.SearchRow(
            query_id="q1",
            half="selection",
            relevant=frozenset({"d1"}),
            ranked={"dense": ("d9", "d1"), "rerank": ("d1",)},
        ),
        tuning.SearchRow(
            query_id="q2",
            half="selection",
            relevant=frozenset({"d2"}),
            ranked={"dense": ("d2",), "rerank": ("d7", "d8")},
        ),
        tuning.SearchRow(
            query_id="q3",
            half="confirmation",
            relevant=frozenset({"d3"}),
            ranked={"dense": ("d5", "d6"), "rerank": ("d5",)},
        ),
    ]


def test_hit_at_k_mira_solo_los_k_primeros_sin_duplicados() -> None:
    """El acierto en el puesto 2 vale para @5 pero no para @1."""
    assert tuning.hit_at_k(["d9", "d1", "d1"], frozenset({"d1"}), 5) is True
    assert tuning.hit_at_k(["d9", "d1"], frozenset({"d1"}), 1) is False
    with pytest.raises(ValueError, match="al menos 1"):
        tuning.hit_at_k(["d1"], frozenset({"d1"}), 0)


def test_recall_table_da_aciertos_wilson_y_cobertura() -> None:
    """La tabla cuenta aciertos por mitad y dice cuantas listas llegan al corte."""
    table = tuning.recall_table(_rows(), ["dense", "rerank"], [1, 5])
    dense_all = table["dense"]["all"]
    assert dense_all[1].hits == 1
    assert dense_all[1].n == 3
    assert dense_all[1].n_full == 3
    assert dense_all[5].hits == 2
    assert dense_all[5].n_full == 0
    assert dense_all[5].lo <= dense_all[5].rate <= dense_all[5].hi
    assert table["rerank"]["selection"][1].hits == 1
    assert table["dense"]["confirmation"][5].hits == 0


def test_stored_depths_da_minimo_y_maximo() -> None:
    """Las profundidades guardadas acotan lo que se puede simular."""
    depths = tuning.stored_depths(_rows(), "dense")
    assert depths == {"min": 1, "max": 2}
    assert tuning.stored_depths([], "dense") == {"min": 0, "max": 0}


def test_marginal_gains_resta_cortes_consecutivos() -> None:
    """Las ganancias marginales restan cada corte frente al anterior."""
    assert tuning.marginal_gains({5: 400, 10: 405, 30: 407}) == {
        "5->10": 5,
        "10->30": 2,
    }
    assert tuning.marginal_gains({5: 10}) == {}
