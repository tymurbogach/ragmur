"""Examen vivo: reparto de artículos, puntuación y preguntas con un servidor falso."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

import httpx
import pytest
from eval.external.loaders import Passage
from eval.live_exam import ExamCase, doc_filename, pick_cases, plan_exam, score_case, summarize

from eval import judge, live_exam
from eval.reader import xquad
from ragmur_answer.core.config import LLMSettings

TITLES = [f"Artículo {number}" for number in range(12)]
DEV_SIZE = 8


def squad(shared: bool = False) -> dict[str, Any]:
    """Doce artículos con dos párrafos y dos preguntas por párrafo.

    Cada párrafo tiene su propia cifra. Con `shared`, todos repiten las mismas (40 y 41).
    """

    def value(number: int, index: int) -> str:
        return str(index + 40) if shared else f"{number}{index}7"

    return {
        "data": [
            {
                "title": title,
                "paragraphs": [
                    {
                        "context": f"Texto {title} {index}. La cifra es {value(number, index)}.",
                        "qas": [
                            {
                                "id": f"{title}-{index}-{q}",
                                "question": f"¿Pregunta {q} de {title} {index}?",
                                "answers": [{"text": value(number, index), "answer_start": 0}],
                            }
                            for q in range(2)
                        ],
                    }
                    for index in range(2)
                ],
            }
            for number, title in enumerate(TITLES)
        ]
    }


def plan() -> live_exam.ExamPlan:
    return plan_exam(squad(), absent_articles=2, dev_size=DEV_SIZE)


def case(kind: str = "answerable", answers: tuple[str, ...] = ("42",)) -> ExamCase:
    return ExamCase(
        case_id="c1",
        question="¿Cuál es la cifra?",
        answers=answers,
        filename="xquad-es__A__00.txt",
        kind=kind,  # type: ignore[arg-type]
        half="tune",
    )


def body(answer: str | None, cited: str = "xquad-es__A__00.txt", **extra: Any) -> dict[str, Any]:
    return {
        "answer": answer,
        "abstained": answer is None,
        "citations": [{"filename": cited}] if answer else [],
        "verification": {"claims": [{"verdict": "supported"}]} if answer else None,
        **extra,
    }


def test_plan_uses_only_dev_and_leaves_absent_articles_out() -> None:
    data = squad()
    split = xquad.split_articles(TITLES, dev_size=DEV_SIZE)
    reserve = {title for title, part in split.items() if part == "reserve"}
    exam = plan()
    articles = {case.case_id.rsplit("-", 2)[0] for case in exam.cases}
    assert articles.isdisjoint(reserve)
    assert len(articles) == DEV_SIZE
    absent = {case.filename for case in exam.cases if case.kind == "absent"}
    present = {case.filename for case in exam.cases if case.kind == "answerable"}
    assert absent and absent.isdisjoint(exam.documents)
    assert present <= set(exam.documents)
    assert {case.half for case in exam.cases} == {"tune", "check"}
    assert plan_exam(data, absent_articles=2, dev_size=DEV_SIZE) == exam


def test_plan_rejects_an_absent_count_that_empties_a_side() -> None:
    with pytest.raises(ValueError, match="absent_articles"):
        plan_exam(squad(), absent_articles=DEV_SIZE - 1, dev_size=DEV_SIZE)


def test_pick_cases_is_deterministic_and_balanced() -> None:
    cases = plan().cases
    chosen = pick_cases(cases, answerable=3, absent=1)
    assert chosen == pick_cases(cases, answerable=3, absent=1)
    counts = {(c.half, c.kind): 0 for c in chosen}
    for item in chosen:
        counts[(item.half, item.kind)] += 1
    assert counts == {
        ("tune", "answerable"): 3,
        ("tune", "absent"): 1,
        ("check", "answerable"): 3,
        ("check", "absent"): 1,
    }
    with pytest.raises(ValueError, match="asked for"):
        pick_cases(cases, answerable=99, absent=1)


def test_doc_filename_is_safe_and_unique() -> None:
    assert doc_filename("Super_Bowl 50 (¡final!)", 3) == "xquad-es__Super-Bowl-50-final__03.txt"
    assert doc_filename("A", 1) != doc_filename("A", 10)


@pytest.mark.parametrize(
    ("answer", "cited", "outcome"),
    [
        ("La cifra es 42 [1].", "xquad-es__A__00.txt", "right"),
        ("La cifra es 42 [1].", "otro.txt", "right_uncited"),
        ("La cifra es 420 [1].", "xquad-es__A__00.txt", "wrong"),
        (None, "", "abstained"),
    ],
)
def test_score_answerable(answer: str | None, cited: str, outcome: str) -> None:
    row = score_case(case(), ["xquad-es__A__00.txt"], body(answer, cited), 1.234)
    assert row["outcome"] == outcome
    assert row["search_hit"] is True
    assert row["seconds"] == 1.23


def test_score_strips_citation_marks_and_ignores_accents() -> None:
    row = score_case(case(answers=("Música clásica",)), [], body("Es musica clasica[2]."), 1)
    assert row["outcome"] == "right"
    assert row["search_hit"] is False


@pytest.mark.parametrize(("answer", "outcome"), [(None, "abstained"), ("Es 7 [1].", "answered")])
def test_score_absent(answer: str | None, outcome: str) -> None:
    assert score_case(case("absent"), [], body(answer), 1)["outcome"] == outcome


def test_score_marks_warnings() -> None:
    quiet = score_case(case(), [], body("Es 42."), 1)
    weak = score_case(case(), [], body("Es 42.", weak_evidence=True), 1)
    doubted = score_case(
        case(), [], {**body("Es 42."), "verification": {"claims": [{"verdict": "weak"}]}}, 1
    )
    assert (quiet["warned"], weak["warned"], doubted["warned"]) == (False, True, True)
    assert doubted["verdicts"] == {"weak": 1}
    assert (weak["weak_evidence"], weak["doubtful"], quiet["top_score"]) == (True, None, None)


def test_summarize_separates_halves_and_skips_errors() -> None:
    rows = [
        {**score_case(case(), ["xquad-es__A__00.txt"], body("Es 42 [1]."), 2), "half": "tune"},
        {**score_case(case(), [], body("Es 7."), 4), "half": "tune"},
        {**score_case(case("absent"), [], body(None), 6), "half": "tune"},
        {"case_id": "x", "kind": "answerable", "half": "check", "outcome": "error"},
    ]
    summary = summarize(rows)
    tune = summary["tune"]
    assert tune["search_hit_at_5"]["successes"] == 1
    assert tune["answer"]["right"]["rate"] == 0.5
    assert tune["answer"]["wrong"]["successes"] == 1
    assert tune["abstained_when_absent"]["rate"] == 1.0
    assert tune["seconds_p50"] == 4
    assert summary["check"]["errors"] == 1
    assert summary["check"]["answer"]["right"]["total"] == 0


async def test_examine_asks_search_then_answer_with_the_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[str, str | None, dict[str, Any]]] = []
    calls = {"answer": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        seen.append((request.url.path, request.headers.get("X-API-Key"), payload))
        if request.url.path == "/v1/search":
            hit = {"filename": "xquad-es__A__00.txt", "score": 0.91, "text": "La cifra es 42."}
            return httpx.Response(200, json={"results": [hit]})
        calls["answer"] += 1
        if calls["answer"] == 1:
            return httpx.Response(429, headers={"Retry-After": "1"})
        if payload["query"] == "rota":
            return httpx.Response(502)
        return httpx.Response(200, json=body("Es 42 [1]."))

    transport = httpx.MockTransport(handler)
    real_client = httpx.AsyncClient

    def client(**kwargs: Any) -> httpx.AsyncClient:
        return real_client(transport=transport, **kwargs)

    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr("eval.live_exam.httpx.AsyncClient", client)
    monkeypatch.setattr("deploy.upload_folder.asyncio.sleep", no_sleep)
    broken = ExamCase("c2", "rota", ("42",), "xquad-es__A__00.txt", "answerable", "check")
    headers = {"X-API-Key": "rgm_test"}
    rows = await live_exam.examine([case(), broken], "http://core", "http://answer", headers)
    assert [row["outcome"] for row in rows] == ["right", "error"]
    assert rows[0]["top_score"] == 0.91
    assert rows[0]["gold_in_hits"] is True
    assert rows[0]["hits"] == ["xquad-es__A__00.txt"]
    assert rows[1]["error"] == "answer 502"
    assert all(key == "rgm_test" for _, key, _ in seen)
    assert seen[0][2] == {
        "query": "¿Cuál es la cifra?",
        "top_k": 5,
        "candidates": 100,
        "rerank": True,
    }


def test_read_key_refuses_missing_or_odd_files(tmp_path: Any) -> None:
    with pytest.raises(SystemExit, match="Missing key file"):
        live_exam.read_key(tmp_path / "none.key")
    odd = tmp_path / "odd.key"
    odd.write_text("hola\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="does not hold"):
        live_exam.read_key(odd)
    good = tmp_path / "good.key"
    good.write_text("rgm_abc\n", encoding="utf-8")
    assert live_exam.read_key(good) == "rgm_abc"


def test_plan_drops_absent_cases_whose_answer_was_uploaded() -> None:
    # Todos los artículos repiten las cifras 40 y 41: ninguna pregunta ausente queda.
    shared = plan_exam(squad(shared=True), absent_articles=2, dev_size=DEV_SIZE)
    assert [case for case in shared.cases if case.kind == "absent"] == []
    unique = plan_exam(squad(), absent_articles=2, dev_size=DEV_SIZE)
    assert len([case for case in unique.cases if case.kind == "absent"]) == 8


def test_settings_round_trip_marks_missing_values_as_default() -> None:
    settings = {"answer": ("LLM_MODEL", "ANSWER_TOP_K"), "api": ("CHUNK_SIZE",)}
    command = live_exam.settings_command(settings)
    assert "printenv LLM_MODEL" in command
    assert "env " not in command.replace("printenv ", "")
    output = (
        f"{live_exam.MARK}answer LLM_MODEL\r\nollama_chat/qwen3.5:4b\r\n"
        f"{live_exam.MARK}answer ANSWER_TOP_K\r\n"
        f"{live_exam.MARK}api CHUNK_SIZE\r\n800\r\n"
    )
    assert live_exam.parse_settings(output) == {
        "answer": {"LLM_MODEL": "ollama_chat/qwen3.5:4b", "ANSWER_TOP_K": "(default)"},
        "api": {"CHUNK_SIZE": "800"},
    }


def fake_judge(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, tuple[str, ...], str]]:
    seen: list[tuple[str, tuple[str, ...], str]] = []

    async def fake_grade_many(
        items: list[tuple[str, tuple[str, ...], str]], **_: Any
    ) -> list[judge.Grade]:
        seen.extend(items)
        return [judge.Grade("correct", "ok", 0.1) for _ in items]

    monkeypatch.setattr(judge, "grade_many", fake_grade_many)
    monkeypatch.setattr(
        judge, "judge_settings", lambda _: LLMSettings(_env_file=None, llm_model="groq/test")
    )
    return seen


def records() -> list[dict[str, Any]]:
    cases = [case(), case(), case(), case("absent")]
    bodies = [body("Son cuarenta y dos [1]."), body("Es 42."), body(None), body("Inventado.")]
    return [
        {**asdict(item), **score_case(item, [], reply, 1), "half": "tune"}
        for item, reply in zip(cases, bodies, strict=True)
    ]


async def test_judge_records_grades_only_answers_the_program_marks_wrong(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = fake_judge(monkeypatch)
    original = records()
    settings = LLMSettings(_env_file=None, llm_model="groq/test")
    judged = await live_exam.judge_records(original, settings)
    assert seen == [("¿Cuál es la cifra?", ("42",), "Son cuarenta y dos .")]
    assert judged[0]["judge"] == "correct"
    assert all("judge" not in row for row in judged[1:])
    assert "judge" not in original[0]


async def test_judge_records_withholds_answers_the_filter_marks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = fake_judge(monkeypatch)
    settings = LLMSettings(_env_file=None, llm_model="groq/test")
    judged = await live_exam.judge_records(records(), settings, lambda answer: "cuarenta" in answer)
    assert seen == []
    assert judged[0]["judge"] == "error"
    assert judged[0]["judge_reason"] == "skipped: private"


async def test_regrade_rewrites_saved_rows_and_summary(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_judge(monkeypatch)
    rows_path = tmp_path / "per_query" / "cases.jsonl"
    live_exam.write_records(rows_path, records())
    summary_path = tmp_path / "summary.json"
    summary_path.write_text(json.dumps({"run": "x", "judge": None}), encoding="utf-8")
    summary = await live_exam.regrade(rows_path, summary_path, judge.JUDGES["gemini-flash"])
    assert summary["judge"]["id"] == "gemini-flash"
    tune = summary["halves"]["tune"]["judge"]
    # Uno bien para el programa, uno cambiado por el juez y una abstención.
    assert tune["correct"]["successes"] == 2
    assert tune["program_wrong_judge_correct"] == 1
    assert json.loads(summary_path.read_text(encoding="utf-8")) == summary
    assert live_exam.read_records(rows_path)[0]["judge"] == "correct"


def test_summarize_reports_judge_and_where_it_disagrees_with_the_program() -> None:
    def judged(answer: str | None, verdict: str | None) -> dict[str, Any]:
        row = {**score_case(case(), [], body(answer), 1), "half": "tune"}
        if verdict is not None:
            row["judge"] = verdict
        return row

    rows = [
        judged("Es 42.", "correct"),
        judged("Es 42.", "incorrect"),
        judged("Cuarenta y dos.", "correct"),
        judged("Es 7.", "error"),
        judged(None, None),
    ]
    tune = summarize(rows)["tune"]["judge"]
    assert tune["correct"]["successes"] == 2
    assert tune["incorrect"]["successes"] == 2
    assert tune["unscored"]["successes"] == 1
    assert tune["program_wrong_judge_correct"] == 1
    assert tune["program_right_judge_incorrect"] == 1
    assert "judge" not in summarize([judged("Es 42.", None)])["tune"]


def passages(count: int) -> list[Passage]:
    filler = "relleno " * 40
    return [Passage(f"m{index}", f"Título {index}", f"{filler}{index}.") for index in range(count)]


def test_distractors_are_bundled_deterministically_and_skip_odd_lengths() -> None:
    pool = [*passages(30), Passage("short", "Corto", "poco"), Passage("long", "L", "x" * 2000)]
    first = live_exam.distractor_documents(pool, count=12, files=4, seed=1)
    assert first == live_exam.distractor_documents(pool, count=12, files=4, seed=1)
    assert sorted(first) == [f"miracl-es__relleno__{index:03d}.txt" for index in range(4)]
    texts = "\n\n".join(first.values())
    assert texts.count("Título ") == 12
    assert "Corto" not in texts and "x" * 2000 not in texts
    with pytest.raises(ValueError, match="only 30"):
        live_exam.distractor_documents(pool, count=31, files=4)


def test_plan_uploads_distractors_and_drops_absent_cases_they_answer() -> None:
    clean = plan()
    absent = next(case for case in clean.cases if case.kind == "absent")
    filler = {"miracl-es__relleno__000.txt": f"Otro tema. La cifra es {absent.answers[0]}."}
    mixed = plan_exam(squad(), absent_articles=2, dev_size=DEV_SIZE, distractors=filler)
    assert mixed.documents == clean.documents | filler
    leaked = {case.case_id for case in clean.cases} - {case.case_id for case in mixed.cases}
    assert absent.case_id in leaked
    assert all(case.kind == "absent" for case in clean.cases if case.case_id in leaked)
