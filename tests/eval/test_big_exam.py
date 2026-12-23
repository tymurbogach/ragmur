"""Examen grande: carga por lados, nota por tipo, juicio a ciegas y puertas."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pytest
from eval.big_exam import Case, Fact, Kind
from eval.own_exam import private_write

from eval import big_exam

NODE = Fact("Node 24", ("Node.js 24",))
GPU = Fact("RTX 5080", ())


def case(kind: Kind = "para", *facts: Fact, case_id: str = "a", author: str = "gemini") -> Case:
    return Case(case_id, kind, "main", "¿Qué uso?", facts, ("d.md",), author)


def row(kind: str, grade: str, *, warned: bool = False, doc: str = "d.md") -> dict[str, Any]:
    return {
        "kind": kind,
        "grade": grade,
        "warned": warned,
        "docs": [doc],
        "docs_found": 1,
        "program_right": grade == "good",
    }


def test_load_cases_returns_only_the_asked_side(tmp_path: Path) -> None:
    base = {"type": "absent", "question": "¿?", "docs": ["d.md"], "author": "x"}
    lines = [{**base, "id": "m", "side": "main"}, {**base, "id": "r", "side": "reserve"}]
    path = tmp_path / "q.jsonl"
    path.write_text("\n".join(json.dumps(line) for line in lines), encoding="utf-8")
    assert [c.case_id for c in big_exam.load_cases(path, "main")] == ["m"]
    assert [c.case_id for c in big_exam.load_cases(path, "reserve")] == ["r"]


@pytest.mark.parametrize(
    ("answer", "right"),
    [
        ("Uso Node 24 y una RTX 5080 [1].", True),
        ("Uso node.js 24 con la rtx 5080.", True),
        ("Uso Node 24.", False),
        ("Uso Node 2 [4] y una RTX 5080.", False),
    ],
)
def test_program_asks_for_every_fact(answer: str, right: bool) -> None:
    assert big_exam.states_all(case("multi", NODE, GPU), answer) is right


def test_a_question_without_facts_is_never_right_by_program() -> None:
    assert big_exam.states_all(case("absent"), "lo que sea") is False


@pytest.mark.parametrize(
    ("kind", "answered", "verdict", "grade"),
    [
        ("absent", False, None, "good"),
        ("absent", True, "correct", "good"),
        ("absent", True, "incorrect", "false"),
        ("para", False, None, "refused"),
        ("para", True, "partial", "partial"),
        ("para", True, None, "unscored"),
    ],
)
def test_final_grade(kind: str, answered: bool, verdict: str | None, grade: str) -> None:
    assert big_exam.final_grade({"kind": kind, "answered": answered}, verdict) == grade


def test_http_error_is_unscored_and_not_a_refusal() -> None:
    assert big_exam.final_grade({"kind": "absent", "error": True}, None) == "unscored"


def test_judge_does_not_see_the_run_and_equal_answers_are_judged_once() -> None:
    cases = [case("para", NODE, case_id="a"), case("para", GPU, case_id="b")]
    runs: dict[str, list[dict[str, Any]]] = {
        "run-one": [{"case_id": "a", "answer": "Node 24 [1]"}, {"case_id": "b", "answer": None}],
        "run-two": [{"case_id": "a", "answer": "Node 24"}, {"case_id": "b", "answer": "Otra"}],
    }
    items, key = big_exam.blind_items(cases, runs)
    assert "run-" not in json.dumps(items)
    assert sorted(key.values()) == [["a", "run-one", "run-two"], ["b", "run-two"]]


def test_silent_false_ignores_answers_with_a_warning() -> None:
    rows = [
        row("absent", "false", warned=True),
        row("absent", "false"),
        row("absent", "good"),
        row("absent", "good"),
    ]
    assert big_exam.summarize(rows)["absent"]["silent_false"]["percent"] == 25.0


def test_interval_is_wider_when_failures_share_a_document() -> None:
    spread = [row("para", "good" if i % 2 else "false", doc=f"{i}.md") for i in range(40)]
    joined = [row("para", "good" if i % 2 else "false", doc=f"{i % 2}{i % 4}") for i in range(40)]

    def width(rows: list[dict[str, Any]]) -> float:
        cell = big_exam.interval(rows, lambda r: r["grade"] == "good")
        assert cell["percent"] == 50.0
        return float(cell["high"] - cell["low"])

    assert width(joined) > width(spread)


def test_gates_fail_on_each_side_and_without_questions() -> None:
    good = [row("para", "good")] * 9 + [row("para", "refused")] + [row("absent", "good")] * 5
    assert all(big_exam.check_gates(big_exam.summarize(good)).values())
    silent = [row("para", "good")] * 9 + [row("para", "false")] + [row("absent", "false")] * 5
    result = big_exam.check_gates(big_exam.summarize(silent))
    assert result["para: aciertos"] is True
    assert result["para: falso sin aviso"] is False
    assert result["absent: falso sin aviso"] is False
    assert not any(big_exam.check_gates(big_exam.summarize([])).values())


def test_export_and_score_join_the_verdicts_and_compare_the_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(big_exam, "PRIVATE_DIR", tmp_path)
    monkeypatch.setattr(big_exam, "QUESTIONS_FILE", tmp_path / "questions.jsonl")
    monkeypatch.setattr(big_exam, "RESULTS_DIR", tmp_path / "results")
    questions = [
        {
            "id": f"q{number}",
            "type": "para",
            "side": "main",
            "question": "¿Qué Node uso?",
            "facts": [{"answer": "Node 24", "aliases": []}],
            "docs": [f"{number}.md"],
            "author": "gemini",
        }
        for number in range(8)
    ]
    private_write(tmp_path / "questions.jsonl", [json.dumps(q) for q in questions])
    meta = {
        "label": "x",
        "side": "main",
        "questions_sha256": big_exam.fingerprint(tmp_path / "questions.jsonl"),
    }
    cases = big_exam.load_cases(tmp_path / "questions.jsonl", "main")
    for run, answer in (("old", "Uso Node 20."), ("new", "Uso Node 24 [1].")):
        rows = [big_exam.make_row(c, list(c.docs), {"answer": answer}, 1.0) for c in cases]
        private_write(tmp_path / "runs" / run / "rows.jsonl", [json.dumps(r) for r in rows])
        private_write(tmp_path / "runs" / run / "meta.json", [json.dumps(meta)])
    runs = argparse.Namespace(runs=["old", "new"])
    big_exam.export(runs)
    lines = (tmp_path / "judge" / "items.jsonl").read_text(encoding="utf-8").splitlines()
    verdicts = {
        item["id"]: "correct" if "Node 24" in item["answer"] else "incorrect"
        for item in map(json.loads, lines)
    }
    private_write(tmp_path / "judge" / "verdicts.json", [json.dumps(verdicts)])
    big_exam.score(runs)
    results = tmp_path / "results" / "new"
    summary = json.loads((results / "summary.json").read_text(encoding="utf-8"))
    assert summary["summary"]["para"]["good"]["percent"] == 100.0
    compared = json.loads((results / "compare.json").read_text(encoding="utf-8"))
    assert compared["para_good"] == {"cases": 8, "only_before": 0, "only_after": 8, "p": 0.0078}
    assert compared["silent_false"]["only_before"] == 8
    assert "Node" not in (results / "summary.json").read_text(encoding="utf-8")


def test_runs_with_other_questions_are_not_mixed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(big_exam, "PRIVATE_DIR", tmp_path)
    monkeypatch.setattr(big_exam, "QUESTIONS_FILE", tmp_path / "questions.jsonl")
    private_write(tmp_path / "questions.jsonl", ["{}"])
    meta = json.dumps({"questions_sha256": "another"})
    private_write(tmp_path / "runs" / "r" / "meta.json", [meta])
    with pytest.raises(SystemExit, match="other questions"):
        big_exam.read_meta("r")
