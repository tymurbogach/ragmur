"""Reglas congeladas del ciclo V sobre filas sintéticas y reales (V01).

Las filas sintéticas cubren bordes exactos (FS 0,037 y 0,047; recall 0,50),
empates, mitades, AND, candidato discreto y filas que faltan. La reproducción
con filas reales de N03 se salta si esos ficheros ya no existen (la
reproducción pasa entonces a V03). Las filas viven fuera de /tmp, en
`~/.local/share/ragmur/n03-rows` (o en `RAGMUR_N03_DIR`): `base-nli-out.json`
y `c2-nli-out.json` son los `nli-rows.json` de los runs V02 `140611-d2970dbe`
y `142729-ddf11582`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from eval.phase1.nli_select import Figures, RuleResult

from eval.phase1 import nli_data, nli_select

N03_DIR = Path(
    os.environ.get(
        "RAGMUR_N03_DIR",
        str(Path.home() / ".local" / "share" / "ragmur" / "n03-rows"),
    )
)


def _ids(prefix: str, count: int) -> list[str]:
    """Ids deterministas repartidos en las dos mitades (por ``half_of``)."""
    halves: dict[str, list[str]] = {"selection": [], "confirmation": []}
    candidate = 0
    while min(len(halves["selection"]), len(halves["confirmation"])) < count:
        ident = f"{prefix}{candidate}"
        halves[nli_data.half_of(ident)].append(ident)
        candidate += 1
    return halves["selection"][:count] + halves["confirmation"][:count]


def _nli_row(ident: str, human: str, entailment: float, contradiction: float) -> dict[str, Any]:
    return {"id": ident, "y": human, "kind": "Generate", "e": entailment, "c": contradiction}


def _perfect_rows(prefix: str, count: int) -> list[dict[str, Any]]:
    """Filas que aciertan todo: apoyo seguro si toca, silencio si no toca."""
    rows = []
    for i, ident in enumerate(_ids(prefix, count)):
        human = "supported" if i % 2 == 0 else ("contradicted" if i % 4 == 1 else "unsupported")
        if human == "supported":
            rows.append(_nli_row(ident, human, 0.99, 0.0))
        elif human == "contradicted":
            rows.append(_nli_row(ident, human, 0.0, 0.99))
        else:
            rows.append(_nli_row(ident, human, 0.0, 0.0))
    return rows


def _figs(fs: float, recall: float) -> Figures:
    return Figures(fs=fs, recall=recall, n=100, n_supported=50, fs_wilson_lo=0.0, fs_wilson_hi=1.0)


def test_r1_borde_estricto_pasa() -> None:
    """FS 0,037 con recall 0,50 cumple la primera condición de R1."""
    assert nli_select.check_r1(_figs(0.037, 0.50)).status == "pass"


def test_r1_borde_estricto_falla_por_una_decima() -> None:
    """FS 0,0371 ya no cumple la vía estricta ni la de alcance."""
    assert nli_select.check_r1(_figs(0.0371, 0.50)).status == "fail"


def test_r1_via_alcance() -> None:
    """FS 0,047 con recall base + 0,05 (0,5472) cumple la segunda condición."""
    assert nli_select.check_r1(_figs(0.047, 0.5472)).status == "pass"
    assert nli_select.check_r1(_figs(0.047, 0.5471)).status == "fail"


def test_r1_sin_umbral_falla() -> None:
    """Sin umbral elegido en selección no hay R1 que valga."""
    assert nli_select.check_r1(None).status == "fail"


def test_barrido_elige_menor_fs_con_suelo() -> None:
    """El barrido sube el umbral para bajar FS, pero sin bajar de recall 0,50."""
    rows = [_nli_row(f"s{i}", "supported", 0.60, 0.0) for i in range(10)]
    rows += [_nli_row(f"c{i}", "contradicted", 0.55, 0.0) for i in range(10)]
    # t<=0,55: FS 1,0; t=0,60: FS 0 con recall 1,0; t>=0,65: recall 0 (excluidos).
    threshold, _ = nli_select.sweep_selection(rows)
    assert threshold == 0.60


def test_barrido_empate_mayor_recall_y_menor_umbral() -> None:
    """A igual FS gana mayor recall; a igual recall, menor umbral."""
    rows = _perfect_rows("t", 20)
    threshold, table = nli_select.sweep_selection(rows)
    assert threshold == 0.50
    assert all(entry.fs == 0.0 and entry.recall == 1.0 for entry in table)


def test_barrido_sin_factible() -> None:
    """Si ningún umbral llega a recall 0,50 no hay elección."""
    rows = [_nli_row(ident, "supported", 0.10, 0.0) for ident in _ids("u", 10)]
    threshold, table = nli_select.sweep_selection(rows)
    assert threshold is None
    assert len(table) == 10


def test_mitades_vacias_falla_cerrado() -> None:
    """Una sola mitad en el fichero es un error, no un resultado."""
    only_selection = [
        i for i in (f"m{k}" for k in range(200)) if nli_data.half_of(i) == "selection"
    ]
    rows = [_nli_row(i, "supported", 0.99, 0.0) for i in only_selection[:10]]
    with pytest.raises(ValueError, match="mitades"):
        nli_select.check_halves(rows, "x")


def test_and_solo_apoya_si_los_dos_apoyan() -> None:
    """AND: doble apoyo suma; si la base apoyaba sola, queda sin respaldo."""
    assert nli_select.combine_verdict("supported", "supported") == "supported"
    assert nli_select.combine_verdict("supported", "weak") == "unsupported"
    assert nli_select.combine_verdict("supported", "contradicted") == "unsupported"
    assert nli_select.combine_verdict("contradicted", "supported") == "contradicted"
    assert nli_select.combine_verdict("unsupported", "unsupported") == "unsupported"


def test_and_rejilla_elige_par() -> None:
    """La rejilla 10x10 usa la misma regla: menor FS con recall >= 0,50."""
    base = _perfect_rows("ab", 30)
    other = _perfect_rows("ab", 30)
    best, figs = nli_select.and_grid(base, other)
    assert best == (0.50, 0.50)
    assert figs is not None and figs.fs == 0.0 and figs.recall == 1.0


def test_discreto_usa_su_veredicto() -> None:
    """Un candidato discreto no tiene umbral: su etiqueta es su veredicto."""
    rows = [
        {"id": "d0", "y": "supported", "kind": "Generate", "set": "inferes", "v": "supported"},
        {"id": "d1", "y": "contradicted", "kind": "Generate", "set": "inferes", "v": "supported"},
        {"id": "d2", "y": "unsupported", "kind": "Generate", "set": "inferes", "v": "unsupported"},
        {"id": "d3", "y": "supported", "kind": "Generate", "set": "inferes", "v": "unsupported"},
    ]
    figs = nli_select.figures_discrete(rows)
    assert (figs.fs, figs.recall) == (0.5, 0.5)


def test_r2_pasa_falla_y_sin_base() -> None:
    """R2 compara con la base EU; sin base queda pendiente, no aprobado."""
    assert nli_select.check_r2(_figs(0.04, 0.50), _figs(0.05, 0.52)).status == "pass"
    assert nli_select.check_r2(_figs(0.06, 0.50), _figs(0.05, 0.52)).status == "fail"
    assert nli_select.check_r2(_figs(0.04, 0.50), _figs(0.05, 0.60)).status == "fail"
    assert nli_select.check_r2(_figs(0.04, 0.50), None).status == "missing"
    assert nli_select.check_r2(None, _figs(0.05, 0.52)).status == "missing"


def test_r3_nli_y_llm() -> None:
    """R3 filtra NLI por VRAM y 3x ms/par; al LLM solo lo informa."""
    assert nli_select.check_r3("nli", 3.0, 3.63, True).status == "pass"
    assert nli_select.check_r3("nli", 12.0, 3.63, True).status == "fail"
    assert nli_select.check_r3("nli", 3.0, 3.63, False).status == "fail"
    assert nli_select.check_r3("nli", None, 3.63, True).status == "missing"
    assert nli_select.check_r3("llm", 900.0, 3.63, True).status == "na"


def test_elegible_c4_solo_no() -> None:
    """C4 solo nunca es elegible aunque cumpla R1 y R2: no contradice."""
    ok, reason = nli_select.eligible_nli(
        "c4", True, RuleResult("pass", ""), RuleResult("pass", ""), RuleResult("pass", "")
    )
    assert not ok and "binario" in reason


def test_elegible_llm_inestable_no() -> None:
    """Un LLM con formato inestable no es elegible."""
    ok, _ = nli_select.eligible_discrete("l1", True, RuleResult("pass", ""), RuleResult("pass", ""))
    assert not ok


def test_elegible_and_exploracion_no() -> None:
    """Una combinación con umbral de exploración no puede ganar."""
    ok, _ = nli_select.eligible_and(True, RuleResult("pass", ""), RuleResult("pass", ""))
    assert not ok


def test_ganador_desempata() -> None:
    """Menor FS gana; a igual FS, mayor recall; sin candidatos se mantiene."""
    assert nli_select.pick_winner([]) is None
    assert (
        nli_select.pick_winner([("b", _figs(0.04, 0.5), 1.0), ("a", _figs(0.03, 0.5), 9.0)]) == "a"
    )
    assert (
        nli_select.pick_winner([("b", _figs(0.03, 0.6), 1.0), ("a", _figs(0.03, 0.5), 1.0)]) == "b"
    )
    assert (
        nli_select.pick_winner([("b", _figs(0.03, 0.5), 2.0), ("a", _figs(0.03, 0.5), 1.0)]) == "a"
    )


def test_ids_repetidos_fallan() -> None:
    """Un id repetido cierra el análisis con error."""
    rows = [
        _nli_row("dup", "supported", 0.9, 0.0),
        _nli_row("dup", "supported", 0.9, 0.0),
    ]
    with pytest.raises(ValueError, match="repetido"):
        nli_select.validate_nli_rows(rows, "x")


def test_ids_distintos_de_la_base_fallan() -> None:
    """Al candidato no le puede faltar ningún id de la base."""
    base = [_nli_row("a", "supported", 0.9, 0.0), _nli_row("b", "supported", 0.9, 0.0)]
    other = [_nli_row("a", "supported", 0.9, 0.0)]
    with pytest.raises(ValueError, match="faltan"):
        nli_select.check_same_ids(base, other, "c")


def test_etiqueta_distinta_de_la_base_falla() -> None:
    """La etiqueta es del conjunto: si difiere, el fichero está corrupto."""
    base = [_nli_row("a", "supported", 0.9, 0.0)]
    other = [_nli_row("a", "contradicted", 0.9, 0.0)]
    with pytest.raises(ValueError, match="distinto"):
        nli_select.check_same_labels(base, other, "c")


def _write_nli(path: Path, rows: list[dict[str, Any]], eu: list[dict[str, Any]]) -> None:
    path.write_text(
        json.dumps({"model": "m", "revision": "r", "rows": rows, "eu_rows": eu}),
        encoding="utf-8",
    )


def test_cli_sintetico_gana_candidato(tmp_path: Path) -> None:
    """Circuito entero con filas perfectas: el candidato gana y hay JSON+MD."""
    base_rows = _perfect_rows("w", 40)
    base_eu = _perfect_rows("we", 10)
    cand_eu = [dict(r) for r in base_eu]
    base_path = tmp_path / "base.json"
    cand_path = tmp_path / "c.json"
    costs_path = tmp_path / "costs.json"
    _write_nli(base_path, base_rows, base_eu)
    _write_nli(cand_path, [dict(r) for r in base_rows], cand_eu)
    costs_path.write_text(
        json.dumps(
            {"base": {"ms_per_pair": 3.0, "fits": True}, "c": {"ms_per_pair": 4.0, "fits": True}}
        ),
        encoding="utf-8",
    )
    out_md, out_json = tmp_path / "t.md", tmp_path / "t.json"
    code = nli_select.main(
        [
            "--base",
            str(base_path),
            "--candidate",
            f"c={cand_path}",
            "--costs",
            str(costs_path),
            "--hardware",
            "banco",
            "--out-md",
            str(out_md),
            "--out-json",
            str(out_json),
        ]
    )
    assert code == 0
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["winner"] == "c"
    assert payload["candidates"][0]["threshold"] == 0.50
    assert payload["candidates"][0]["eligible"] is True
    assert "banco" in out_md.read_text(encoding="utf-8")


def test_cli_ids_que_faltan_falla_cerrado(tmp_path: Path) -> None:
    """Si al candidato le falta un id, la orden sale con 2."""
    base_rows = _perfect_rows("f", 20)
    base_path = tmp_path / "base.json"
    cand_path = tmp_path / "c.json"
    _write_nli(base_path, base_rows, [])
    _write_nli(cand_path, base_rows[1:], [])
    code = nli_select.main(
        [
            "--base",
            str(base_path),
            "--candidate",
            f"c={cand_path}",
            "--out-md",
            str(tmp_path / "t.md"),
            "--out-json",
            str(tmp_path / "t.json"),
        ]
    )
    assert code == 2


def test_cli_llm_discreto(tmp_path: Path) -> None:
    """Un llm-rows.jsonl sintético se evalúa sin umbral."""
    base_rows = _perfect_rows("g", 20)
    base_path = tmp_path / "base.json"
    _write_nli(base_path, base_rows, [])
    llm_lines = [
        json.dumps(
            {
                "id": r["id"],
                "y": r["y"],
                "kind": r["kind"],
                "set": "inferes",
                "v": "supported" if r["y"] == "supported" else "unsupported",
            }
        )
        for r in base_rows
        if r["kind"] != "Automated"
    ]
    llm_path = tmp_path / "llm.jsonl"
    llm_path.write_text("\n".join(llm_lines), encoding="utf-8")
    code = nli_select.main(
        [
            "--base",
            str(base_path),
            "--llm",
            f"l1={llm_path}",
            "--out-md",
            str(tmp_path / "t.md"),
            "--out-json",
            str(tmp_path / "t.json"),
        ]
    )
    assert code == 0
    payload = json.loads((tmp_path / "t.json").read_text(encoding="utf-8"))
    assert payload["discrete"][0]["confirmation"] is not None
    assert payload["discrete"][0]["eligible"] is False  # sin EU de la base


N03_CASES = [
    ("base", "base-nli-out.json", 0.90, 0.0484, 0.5134, 0.0460, 0.4972),
    ("c2", "c2-nli-out.json", 0.95, 0.0887, 0.5480, 0.0734, 0.5537),
]


@pytest.mark.parametrize(
    ("name", "filename", "threshold", "sel_fs", "sel_rc", "con_fs", "con_rc"), N03_CASES
)
def test_n03_reproduce_cifras(
    name: str,
    filename: str,
    threshold: float,
    sel_fs: float,
    sel_rc: float,
    con_fs: float,
    con_rc: float,
    tmp_path: Path,
) -> None:
    """Con las filas de N03 el barrido elige el umbral publicado y confirma igual."""
    base_path = N03_DIR / "base-nli-out.json"
    cand_path = N03_DIR / filename
    if not base_path.exists() or not cand_path.exists():
        pytest.skip("sin filas de N03: la reproducción pasa a V03")
    args = [
        "--base",
        str(base_path),
        "--hardware",
        "RTX 5080",
        "--out-md",
        str(tmp_path / "t.md"),
        "--out-json",
        str(tmp_path / "t.json"),
    ]
    if filename != "base-nli-out.json":
        args += ["--candidate", f"c2={cand_path}"]
    assert nli_select.main(args) == 0
    payload = json.loads((tmp_path / "t.json").read_text(encoding="utf-8"))
    entry = payload["base"] if name == "base" else payload["candidates"][0]
    assert entry["threshold"] == pytest.approx(threshold)
    assert entry["selection"]["fs"] == pytest.approx(sel_fs, abs=5e-5)
    assert entry["selection"]["recall"] == pytest.approx(sel_rc, abs=5e-5)
    assert entry["confirmation"]["fs"] == pytest.approx(con_fs, abs=5e-5)
    assert entry["confirmation"]["recall"] == pytest.approx(con_rc, abs=5e-5)


def _noisy_rows(prefix: str, count: int, e_sup: float, e_other: float) -> list[dict[str, Any]]:
    """Filas ruidosas: apoyo en e_sup y resto en e_other (misma y que perfectas)."""
    rows = []
    for i, ident in enumerate(_ids(prefix, count)):
        if i % 2 == 0:
            rows.append(_nli_row(ident, "supported", e_sup, 0.0))
        else:
            human = "contradicted" if i % 4 == 1 else "unsupported"
            rows.append(_nli_row(ident, human, e_other, 0.0))
    return rows


def test_and_eu_usa_pareja_de_la_rejilla() -> None:
    """AND NLI: la EU se calcula con (tb,tx) de la rejilla, no con el umbral solo."""
    base_main = _perfect_rows("ka", 30)
    other_main = _noisy_rows("ka", 30, 0.80, 0.75)
    base_eu = _perfect_rows("ke", 10)
    other_eu = [_nli_row(str(r["id"]), str(r["y"]), 0.60, 0.0) for r in base_eu]
    other_threshold, _ = nli_select.sweep_selection(
        [r for r in other_main if nli_data.half_of(str(r["id"])) == "selection"]
    )
    best, _ = nli_select.and_grid(base_main, other_main)
    assert best is not None and other_threshold is not None
    tb, tx = best
    assert other_threshold != tx
    halves = nli_select.split_inferes(base_main)
    base_threshold, _ = nli_select.sweep_selection(halves["selection"])
    assert base_threshold is not None
    base_eu_figs = nli_select.figures_at(base_eu, base_threshold)
    other_report = nli_select.evaluate_nli(
        "other", {"rows": other_main, "eu_rows": other_eu}, None, None, {}, False
    )
    assert other_report.threshold == other_threshold
    reports = nli_select.evaluate_and_nli(
        base_main, other_report, other_main, base_eu, other_eu, base_eu_figs
    )
    assert len(reports) == 1
    combo = reports[0]
    assert (combo.base_threshold, combo.other_threshold) == (tb, tx)
    expected = nli_select.and_figures(base_eu, other_eu, tb, tx)
    assert combo.eu == expected
    wrong = nli_select.and_figures(base_eu, other_eu, tb, other_threshold)
    assert combo.eu != wrong


def test_and_llm_con_eu_publica_cifras_y_es_elegible(tmp_path: Path) -> None:
    """AND-LLM con filas EU completas publica su EU y puede ser elegible."""
    base_rows = _perfect_rows("h", 40)
    base_eu = _perfect_rows("he", 10)
    base_path = tmp_path / "base.json"
    _write_nli(base_path, base_rows, base_eu)
    llm_lines = [
        json.dumps(
            {
                "id": r["id"],
                "y": r["y"],
                "kind": r["kind"],
                "set": "inferes",
                "v": "supported" if r["y"] == "supported" else "unsupported",
            }
        )
        for r in base_rows
        if r["kind"] != "Automated"
    ]
    llm_lines += [
        json.dumps(
            {
                "id": r["id"],
                "y": r["y"],
                "kind": r["kind"],
                "set": "eu",
                "v": "supported" if r["y"] == "supported" else "unsupported",
            }
        )
        for r in base_eu
    ]
    llm_path = tmp_path / "llm.jsonl"
    llm_path.write_text("\n".join(llm_lines), encoding="utf-8")
    code = nli_select.main(
        [
            "--base",
            str(base_path),
            "--llm",
            f"l1={llm_path}",
            "--out-md",
            str(tmp_path / "t.md"),
            "--out-json",
            str(tmp_path / "t.json"),
        ]
    )
    assert code == 0
    payload = json.loads((tmp_path / "t.json").read_text(encoding="utf-8"))
    combos = [c for c in payload["combinations"] if c["name"] == "AND(base,l1)"]
    assert len(combos) == 1
    combo = combos[0]
    assert combo["exploration"] is False
    assert combo["eu"] is not None
    assert combo["r2"]["status"] == "pass"
    assert combo["eligible"] is True


def test_and_llm_ignora_automated_de_la_base(tmp_path: Path) -> None:
    """AND-LLM: las filas `Automated` de la base no rompen la combinación.

    El LLM solo mide pares principales; la base trae además `Automated`.
    Regresión: el AND se calculaba sobre todas las filas y fallaba con
    `KeyError` en el primer id `Automated` (reparación heredada V01 en V06).
    """
    base_rows = _perfect_rows("h", 40)
    base_rows[0]["kind"] = "Automated"
    base_rows[1]["kind"] = "Automated"
    base_eu = _perfect_rows("he", 10)
    base_path = tmp_path / "base.json"
    _write_nli(base_path, base_rows, base_eu)
    auto_ids = {r["id"] for r in base_rows if r["kind"] == "Automated"}
    assert len(auto_ids) == 2
    llm_lines = [
        json.dumps(
            {
                "id": r["id"],
                "y": r["y"],
                "kind": r["kind"],
                "set": "inferes",
                "v": "supported" if r["y"] == "supported" else "unsupported",
            }
        )
        for r in base_rows
        if r["kind"] != "Automated"
    ]
    llm_lines += [
        json.dumps(
            {
                "id": r["id"],
                "y": r["y"],
                "kind": r["kind"],
                "set": "eu",
                "v": "supported" if r["y"] == "supported" else "unsupported",
            }
        )
        for r in base_eu
    ]
    llm_path = tmp_path / "llm.jsonl"
    llm_path.write_text("\n".join(llm_lines), encoding="utf-8")
    code = nli_select.main(
        [
            "--base",
            str(base_path),
            "--llm",
            f"l1={llm_path}",
            "--out-md",
            str(tmp_path / "t.md"),
            "--out-json",
            str(tmp_path / "t.json"),
        ]
    )
    assert code == 0
    payload = json.loads((tmp_path / "t.json").read_text(encoding="utf-8"))
    combos = [c for c in payload["combinations"] if c["name"] == "AND(base,l1)"]
    assert len(combos) == 1


def test_n03_reproduce_and(tmp_path: Path) -> None:
    """AND(base, C2) elige (0,65; 0,75) con las cifras publicadas."""
    base_path = N03_DIR / "base-nli-out.json"
    cand_path = N03_DIR / "c2-nli-out.json"
    if not base_path.exists() or not cand_path.exists():
        pytest.skip("sin filas de N03: la reproducción pasa a V03")
    assert (
        nli_select.main(
            [
                "--base",
                str(base_path),
                "--candidate",
                f"c2={cand_path}",
                "--out-md",
                str(tmp_path / "t.md"),
                "--out-json",
                str(tmp_path / "t.json"),
            ]
        )
        == 0
    )
    payload = json.loads((tmp_path / "t.json").read_text(encoding="utf-8"))
    and_entry = payload["combinations"][0]
    assert (and_entry["base_threshold"], and_entry["other_threshold"]) == (0.65, 0.75)
    assert and_entry["selection"]["fs"] == pytest.approx(0.0507, abs=5e-5)
    assert and_entry["selection"]["recall"] == pytest.approx(0.5008, abs=5e-5)
    assert and_entry["confirmation"]["fs"] == pytest.approx(0.0449, abs=5e-5)
    assert and_entry["confirmation"]["recall"] == pytest.approx(0.5014, abs=5e-5)
