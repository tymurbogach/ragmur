"""Pruebas del ciclo Y sin datos descargados ni modelos."""

from __future__ import annotations

from typing import Any

import pytest
import torch
from training.finetune_x import NOT_SUPPORTED

from training import filler, finetune_y, prepare_y, select_y


def _row(label: str, entailment: float, contradiction: float = 0.0, **extra: Any) -> dict[str, Any]:
    return {
        "id": extra.get("id", f"{label}-{entailment}-{contradiction}"),
        "label": label,
        "group": extra.get("group", "g"),
        "entailment": entailment,
        "contradiction": contradiction,
    }


def _texts(count: int) -> list[dict[str, Any]]:
    return [
        {"id": str(i), "topic": str(i), "premises": [f"texto {i}"], "source": "inferes"}
        for i in range(count)
    ]


def test_el_relleno_es_de_otro_tema_y_estable() -> None:
    rows = _texts(8)
    pool = filler.Pool(rows)

    chosen = pool.pick(rows[0], 4)

    assert len(set(chosen)) == 4
    assert "texto 0" not in chosen
    assert chosen == filler.Pool(list(reversed(rows))).pick(rows[0], 4)
    with pytest.raises(ValueError, match="otros temas"):
        pool.pick(rows[0], 8)


def test_el_relleno_se_corta_al_tamano_de_un_fragmento() -> None:
    assert len(filler.cut("a " * 500).split()) == filler.FILLER_WORDS


def test_la_etiqueta_sale_de_los_errores_que_tocan_la_frase() -> None:
    marks = [
        {"start": 0, "end": 5, "label_type": "Subtle Baseless Info"},
        {"start": 12, "end": 15, "label_type": "Evident Conflict"},
    ]

    assert prepare_y.label_of(0, 10, marks) == "unsupported"
    assert prepare_y.label_of(10, 20, marks) == "contradicted"
    assert prepare_y.label_of(20, 30, marks) == "supported"


def test_las_frases_conservan_su_posicion() -> None:
    text = "Primera frase. Segunda frase."

    assert [text[a:b] for a, b, _ in prepare_y.sentences(text)] == [
        "Primera frase.",
        "Segunda frase.",
    ]


def test_ragtruth_solo_toma_respuestas_buenas_de_la_particion() -> None:
    sources = {
        "q": {
            "task_type": "QA",
            "source_info": {"passages": "passage 1:uno\n\npassage 2:dos\n\npassage 3:tres"},
        },
        "d": {"task_type": "Data2txt", "source_info": {}},
    }
    answer = "Esta es una frase bastante larga. Corta. Aquí tienes el resumen pedido hoy:"
    good = {"split": "train", "quality": "good", "labels": [], "response": answer}
    responses = [
        good | {"id": "1", "source_id": "q"},
        good | {"id": "2", "source_id": "q", "quality": "truncated"},
        good | {"id": "3", "source_id": "q", "split": "test"},
        good | {"id": "4", "source_id": "d"},
    ]

    pairs = prepare_y.ragtruth_pairs(responses, sources, "train", set())

    assert [p["id"] for p in pairs] == ["rt-1#0"]
    assert pairs[0]["premises"] == ["uno", "dos", "tres"]
    assert prepare_y.ragtruth_pairs(responses, sources, "train", {"q"}) == []


def test_una_fuga_en_cualquier_pasaje_quita_la_fila() -> None:
    train = [{"premises": ["libre", "visto"]}, {"premises": ["libre"]}]

    kept = prepare_y.drop_leaks(train, [{"premises": ["VISTO"]}], set())

    assert kept == [{"premises": ["libre"]}]


def test_cinco_fragmentos_salvo_en_qa() -> None:
    rows = _texts(6)
    rows[0] = rows[0] | {"task": "QA", "premises": ["a", "b", "c"]}

    filled = prepare_y.with_fillers(rows)

    assert len(filled[0]["premises"]) == 3
    assert all(len(row["premises"]) == prepare_y.PASSAGES for row in filled[1:])


def test_la_mitad_de_las_filas_gana_una_copia_neutral() -> None:
    rows = [row | {"label": "supported"} for row in _texts(40)]

    copies = finetune_y.filler_rows(rows)

    assert 5 < len(copies) < 35
    assert {c["label"] for c in copies} == {"unsupported"}
    by_id = {row["id"]: row for row in rows}
    assert all(c["premises"] != by_id[c["id"].removesuffix("#filler")]["premises"] for c in copies)


def test_los_topes_de_ragtruth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(finetune_y, "RAGTRUTH_CAPS", {"supported": 2})
    items = [{"id": str(i), "source": "ragtruth", "label": "supported"} for i in range(5)]
    items.append({"id": "s", "source": "seahorse", "label": "supported"})

    kept = finetune_y.cap_ragtruth(items)

    assert len(kept) == 3
    assert any(i["id"] == "s" for i in kept)


def test_la_perdida_anclada_respeta_el_reparto_original() -> None:
    targets = torch.tensor([NOT_SUPPORTED])
    split = torch.tensor([[0.9, 0.1]])  # el modelo original decía casi siempre neutral

    neutral = finetune_y.anchored_loss(torch.tensor([[0.0, 5.0, 0.0]]), targets, split, entail=0)
    contra = finetune_y.anchored_loss(torch.tensor([[0.0, 0.0, 5.0]]), targets, split, entail=0)
    support = finetune_y.anchored_loss(torch.tensor([[5.0, 0.0, 0.0]]), targets, split, entail=0)

    assert neutral.item() < contra.item()
    assert neutral.item() < support.item()


def test_la_perdida_anclada_de_tres_clases_es_la_entropia_cruzada() -> None:
    logits, targets = torch.tensor([[1.0, 2.0, 0.5]]), torch.tensor([2])

    loss = finetune_y.anchored_loss(logits, targets, torch.zeros(1, 2), entail=0)

    assert loss.item() == pytest.approx(torch.nn.functional.cross_entropy(logits, targets).item())


def test_las_verdades_contradichas_cuentan_solo_las_apoyadas() -> None:
    rows = [
        _row("supported", 0.1, 0.9),
        _row("supported", 0.99, 0.8),
        _row("contradicted", 0.0, 0.9),
    ]

    assert select_y.true_contradicted(rows, 0.9) == 0 + 1
    assert select_y.rule_r1(rows, 0.9)["true_contradicted"] == 1


def test_la_regla_r1_da_la_razon_al_apoyo() -> None:
    rows = [_row("supported", 0.92, 0.9), _row("unsupported", 0.1)]

    assert select_y.true_contradicted(rows, 0.9) == 1
    assert select_y.rule_r1(rows, 0.9) == {
        "recall": 1.0,
        "false_support": 0.0,
        "true_contradicted": 0,
    }


def test_no_pasa_a_examen_si_marca_mas_verdades_contradichas() -> None:
    current = {"score": {"per_set": {"a": 0.4}, "mean": 0.4}, "true_contradicted": 5}
    better = {"score": {"per_set": {"a": 0.5}, "mean": 0.5}, "true_contradicted": 5}
    worse = {"score": {"per_set": {"a": 0.9}, "mean": 0.9}, "true_contradicted": 6}

    assert select_y.choose({"better": better, "worse": worse}, current) == "better"
    assert select_y.choose({"worse": worse}, current) is None


@pytest.mark.parametrize(
    ("key", "value"), [("false_support", 0.3), ("true_contradicted", 9), ("recall", 0.4)]
)
def test_el_veto_de_memerag(key: str, value: float) -> None:
    figures = {"false_support": 0.2, "true_contradicted": 8, "recall": 0.5}
    memerag = {"current": figures, "candidate": figures}
    seahorse = {"paired": {"mcnemar_p": 0.01}} | memerag
    guard = {"current": {"false_support": 0.03}, "candidate": {"false_support": 0.05}}

    assert select_y.adopt(seahorse, memerag, guard)["adopt"]
    worse = {"current": figures, "candidate": figures | {key: value}}
    assert not select_y.adopt(seahorse, worse, guard)["adopt"]
