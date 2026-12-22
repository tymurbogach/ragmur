"""Examen con documentos propios: qué preguntas se guardan y qué documentos se saltan."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from pathlib import Path

import pytest

from eval import own_exam
from eval.phase1 import topk
from ragmur_answer.core.config import LLMSettings
from ragmur_answer.llm import provider

SETTINGS = LLMSettings(_env_file=None, llm_model="gemini/test", llm_api_key="k")
DOCUMENT = "Tymur hizo las prácticas en GesinFlot by TDI. Su NAS usa un Ryzen 7 5700G."


def completion(text: str) -> provider.Completion:
    return provider.Completion(text, "gemini/test", 10, 5, 1.0, 1)


@pytest.mark.parametrize(
    ("question", "answer", "kept"),
    [
        ("¿Dónde hizo Tymur las prácticas?", "GesinFlot by TDI", True),
        ("¿Qué procesador usa el NAS de Tymur?", "ryzen 7 5700g", True),
        ("¿Qué procesador usa el NAS de Tymur", "Ryzen 7 5700G", False),
        ("¿Dónde hizo Tymur las prácticas?", "Indra", False),
        ("¿Usa el NAS un Ryzen 7 5700G?", "Ryzen 7 5700G", False),
        ("¿Cuál es su correo?", "tymur@example.com", False),
        ("¿Cuál es su teléfono?", "+34 600 000 000", False),
        ("¿Dónde hizo Tymur las prácticas?", "", False),
    ],
)
def test_keep_pair(question: str, answer: str, kept: bool) -> None:
    document = f"{DOCUMENT} Correo tymur@example.com, teléfono +34 600 000 000."
    assert own_exam.keep_pair(document, question, answer) is kept


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("El NAS está en 192.168.1.10.", True),
        ("MAC aa:bb:cc:dd:ee:ff del Pi.", True),
        ("Entra por nas.tail1234.ts.net.", True),
        ("Python 3.12 y Docker 27.1.", False),
        ("Abre http://127.0.0.1:8200 o escucha en 0.0.0.0:8000.", False),
        ("Local en 127.0.0.1, el NAS en 100.64.0.5.", True),
        ("Lee sonarr por LAN (10.1.2.3:7878/:8989) [3].", True),
        (DOCUMENT, False),
    ],
)
def test_has_network_details(text: str, found: bool) -> None:
    assert own_exam.has_network_details(text) is found


def test_parse_pairs_reads_a_json_array_and_ignores_junk() -> None:
    text = '```json\n[{"question": "¿A?", "answer": "b"}, {"question": "sin respuesta"}, 3]\n```'
    assert own_exam.parse_pairs(text) == [("¿A?", "b")]
    assert own_exam.parse_pairs("no json") == []
    assert own_exam.parse_pairs('{"question": "¿A?", "answer": "b"}') == []


def test_half_is_fixed_per_document() -> None:
    halves = {own_exam.half_of(f"doc-{index}.md") for index in range(20)}
    assert halves == {"tune", "check"}
    assert own_exam.half_of("cv.md") == own_exam.half_of("cv.md")


def test_generate_skips_network_documents_and_keeps_only_literal_answers(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    good = tmp_path / "cv.md"
    good.write_text(DOCUMENT, encoding="utf-8")
    network = tmp_path / "red.md"
    network.write_text("El router está en 10.0.0.1.", encoding="utf-8")
    seen: list[str] = []

    async def fake(messages: Sequence[provider.ChatMessage], **_: object) -> provider.Completion:
        seen.append(messages[1].content)
        return completion(
            '[{"question": "¿Dónde hizo Tymur las prácticas?", "answer": "GesinFlot by TDI"},'
            ' {"question": "¿Cuál es su lenguaje favorito?", "answer": "Rust"}]'
        )

    monkeypatch.setattr("ragmur_answer.llm.provider.complete", fake)
    records, skipped = asyncio.run(
        own_exam.generate({"cv.md": good, "red.md": network}, settings=SETTINGS)
    )
    assert skipped == {"red.md": "network details"}
    assert len(seen) == 1 and "10.0.0.1" not in seen[0]
    assert [(r["case_id"], r["answers"]) for r in records] == [("cv.md#0", ["GesinFlot by TDI"])]
    assert records[0]["half"] == own_exam.half_of("cv.md")


def test_generate_marks_documents_without_valid_questions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    document = tmp_path / "cv.md"
    document.write_text(DOCUMENT, encoding="utf-8")

    async def fake(*_: object, **__: object) -> provider.Completion:
        raise provider.LLMTimeout("slow")

    monkeypatch.setattr("ragmur_answer.llm.provider.complete", fake)
    records, skipped = asyncio.run(own_exam.generate({"cv.md": document}, settings=SETTINGS))
    assert records == []
    assert skipped == {"cv.md": "no valid question"}


def test_private_write_keeps_files_private(tmp_path: Path) -> None:
    path = tmp_path / "own" / "runs" / "x" / "cases.jsonl"
    own_exam.private_write(path, ["{}", "{}"])
    assert path.read_text(encoding="utf-8") == "{}\n{}\n"
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700


LIST = "\n".join(
    [
        "# Candidaturas",
        "- 2030-01-02 | portal-norte | Acme | Junior Engineer | ATS ok",
        "- 2030-01-03 | portal-sur | Globex | DevOps Engineer | enviada",
        "- 2030-01-03 | portal-este | Initech | Product Engineer | enviada",
        "- 2030-01-04 | portal-este | Umbrella | Backend Engineer | enviada",
        "Nota final.",
    ]
)


def test_is_list_document_needs_list_lines_and_length() -> None:
    assert own_exam.is_list_document(LIST * 12)
    assert not own_exam.is_list_document(LIST)
    assert not own_exam.is_list_document("Texto corrido sin listas. " * 200)


def test_mask_network_hides_addresses_but_not_localhost() -> None:
    text = "NAS 192.168.1.10, MAC aa:bb:cc:dd:ee:ff, nas.tail1.ts.net, local 127.0.0.1"
    masked = own_exam.mask_network(text)
    assert masked == "NAS <red>, MAC <red>, <red>, local 127.0.0.1"
    assert not own_exam.has_network_details(masked)


def test_windows_cover_the_document_and_keep_whole_lines() -> None:
    text = "".join(f"- elemento {index:03d}\n" for index in range(100))
    parts = own_exam.windows(text, size=150, most=100)
    assert "".join(parts) == text
    assert all(len(part) <= 150 and part.endswith("\n") for part in parts)
    spread = own_exam.windows(text, size=150, most=3)
    assert len(spread) == 3
    assert spread[0] == parts[0] and spread[-1] == parts[-1]


@pytest.mark.parametrize(
    ("question", "answer", "kept"),
    [
        ("¿Qué empresa tenía el puesto de DevOps Engineer?", "Globex", True),
        ("¿Por qué portal se envió la candidatura de Initech?", "portal-este", False),
        ("¿Qué empresa tenía el puesto de Backend Engineer?", "<red>", False),
        ("¿Qué puesto se pidió en 192.168.1.10?", "Product Engineer", False),
        ("¿Qué puesto se pidió llamando al +34 600 000 000?", "Product Engineer", False),
    ],
)
def test_keep_list_pair_wants_a_unique_answer(question: str, answer: str, kept: bool) -> None:
    assert own_exam.keep_list_pair(LIST, question, answer) is kept


def test_write_list_questions_masks_the_text_and_prefixes_the_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = LIST + "\n- router 10.0.0.1 | sin uso\n"
    seen: list[str] = []

    async def fake(messages: Sequence[provider.ChatMessage], **_: object) -> provider.Completion:
        seen.append(messages[1].content)
        return completion(
            '[{"question": "¿Qué empresa tenía el puesto de DevOps Engineer?",'
            ' "answer": "Globex"},'
            ' {"question": "¿Qué empresa tenía el puesto de DevOps Engineer?",'
            ' "answer": "Globex"}]'
        )

    monkeypatch.setattr("ragmur_answer.llm.provider.complete", fake)
    records = asyncio.run(own_exam.write_list_questions("log.md", text, settings=SETTINGS))
    assert len(seen) == 1 and "10.0.0.1" not in seen[0] and "<red>" in seen[0]
    assert [(r["case_id"], r["answers"]) for r in records] == [("lists:log.md#0", ["Globex"])]


def test_local_writer_uses_the_skynet_ollama_without_thinking() -> None:
    settings = own_exam.writer_settings("qwen9b-local")
    assert settings.llm_model == "ollama_chat/qwen3.5:9b"
    assert settings.llm_api_base == topk.OLLAMA_URL
    assert settings.llm_think is False
    assert settings.llm_max_tokens == own_exam.WRITER_MAX_TOKENS
