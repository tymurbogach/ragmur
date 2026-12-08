"""Pruebas del ciclo X sin datos descargados ni modelos."""

from __future__ import annotations

import math
import pickle
from typing import Any

import pytest
import torch

from training import finetune_x, prepare_x, score_x, select_x


def _row(label: str, entailment: float, contradiction: float = 0.0, **extra: Any) -> dict[str, Any]:
    return {
        "id": extra.get("id", f"{label}-{entailment}-{contradiction}"),
        "label": label,
        "group": extra.get("group", "g"),
        "entailment": entailment,
        "contradiction": contradiction,
    }


def test_plain_unpickle_acepta_datos_y_rechaza_objetos() -> None:
    assert prepare_x.plain_unpickle(pickle.dumps([{"id": "a", "n": 1}])) == [{"id": "a", "n": 1}]
    with pytest.raises(pickle.UnpicklingError, match="no se permite"):
        prepare_x.plain_unpickle(pickle.dumps(print))


def test_la_union_se_comprueba_con_las_referencias() -> None:
    rows = [
        {"model": "reference", "gem_id": "mlsum_es-validation-1", "summary": "Un  Resumen."},
        {"model": "reference", "gem_id": "mlsum_es-validation-2", "summary": "Otro."},
        {"model": "mt5", "gem_id": "mlsum_es-validation-3", "summary": "No cuenta."},
    ]
    articles = {
        "mlsum_es-validation-1": ("texto", "un resumen."),
        "mlsum_es-validation-2": ("texto", "distinto"),
    }

    assert prepare_x.join_rates(rows, articles)["mlsum_es"] == {
        "reference_rows": 2,
        "matched": 1,
        "rate": 0.5,
    }


def test_las_fugas_salen_del_entrenamiento() -> None:
    train = [{"premises": [text]} for text in ("En examen", "Sellada", "Libre")]
    held_out = [{"premises": ["en  EXAMEN", "otra"]}]

    kept = prepare_x.drop_leaks(train, held_out, {prepare_x.text_key("sellada")})

    assert [row["premises"][0] for row in kept] == ["Libre"]


def test_los_titulares_sin_relacion_no_entran() -> None:
    records = [
        {"label": label, "body": "cuerpo", "headline": "titular"}
        for label in ("compatible", "contradiction", "unrelated")
    ]

    assert [p["label"] for p in prepare_x.efe_pairs(records)] == ["supported", "contradicted"]


def test_la_perdida_binaria_deja_libre_neutral_o_contradiccion() -> None:
    targets = torch.tensor([finetune_x.NOT_SUPPORTED])
    neutral = finetune_x.mixed_loss(torch.tensor([[0.0, 5.0, 0.0]]), targets, entail=0)
    contradiction = finetune_x.mixed_loss(torch.tensor([[0.0, 0.0, 5.0]]), targets, entail=0)
    support = finetune_x.mixed_loss(torch.tensor([[5.0, 0.0, 0.0]]), targets, entail=0)

    assert neutral.item() == pytest.approx(contradiction.item())
    assert support.item() > neutral.item()


def test_la_perdida_de_tres_clases_es_la_entropia_cruzada() -> None:
    logits = torch.tensor([[1.0, 2.0, 0.5]])
    targets = torch.tensor([1])

    assert finetune_x.mixed_loss(logits, targets, entail=0).item() == pytest.approx(
        torch.nn.functional.cross_entropy(logits, targets).item()
    )


def test_la_destilacion_es_cero_si_no_hay_cambio() -> None:
    logits = torch.tensor([[1.0, 2.0, 0.5]])

    assert finetune_x.distillation_loss(logits, logits).item() == pytest.approx(0.0, abs=1e-6)


def test_como_mucho_dos_negativos_por_positivo() -> None:
    items = [{"id": "p", "source": "seahorse", "label": "supported"}]
    items += [{"id": f"n{i}", "source": "seahorse", "label": "not_supported"} for i in range(5)]
    items += [{"id": "i", "source": "inferes", "label": "unsupported"}]

    kept = finetune_x.cap_negatives(items)

    assert sum(i["label"] == "not_supported" for i in kept) == 2
    assert {"p", "i"} <= {i["id"] for i in kept}


def test_un_apoyo_que_no_cabe_se_descarta_y_un_no_apoyo_se_recorta() -> None:
    class Words:
        def num_special_tokens_to_add(self, pair: bool) -> int:
            return 0

        def __call__(self, *texts: str, **kwargs: Any) -> dict[str, list[int]]:
            premise, claim = (texts[0], texts[1]) if len(texts) == 2 else ("", texts[0])
            words, tail = premise.split(), claim.split()
            if kwargs.get("truncation"):
                words = words[: kwargs["max_length"] - len(tail)]
            return {"input_ids": list(range(len(words) + len(tail)))}

    long = {"premises": ["a b c d e f"], "hypothesis": "g h", "source": "seahorse"}
    rows = [
        long | {"id": "yes", "label": "supported"},
        long | {"id": "no", "label": "not_supported"},
        long | {"id": "claim", "label": "not_supported", "hypothesis": "g h i j k"},
        long | {"id": "short", "label": "supported", "premises": ["a b"]},
    ]

    kept = finetune_x.encode(Words(), rows, {"supported": 0}, max_length=4)

    assert {k["id"]: (len(k["input_ids"]), k["target"]) for k in kept} == {
        "no": (4, finetune_x.NOT_SUPPORTED),
        "short": (4, 0),
    }


def test_score_rows_toma_el_maximo_entre_premisas() -> None:
    class Fake:
        def check_hypothesis(self, hypothesis: str) -> None:
            if hypothesis == "larga":
                raise ValueError("demasiado larga")

        def score_pairs(
            self, premises: list[str], hypotheses: list[str], batch_size: int
        ) -> list[tuple[float, float]]:
            return [(len(p) / 10, 1 - len(p) / 10) for p in premises]

    row: dict[str, Any] = {"id": "a", "label": "supported", "group": "g", "hypothesis": "h"}
    rows = [row | {"premises": ["xx", "xxxxxxxx"]}]
    rows.append(row | {"id": "b", "premises": ["xxxx"], "hypothesis": "larga"})

    scored, rejected = score_x.score_rows(Fake(), rows, 4)

    assert (scored["entailment"], scored["contradiction"]) == (0.8, 0.8)
    assert (rejected["entailment"], rejected["rejected"]) == (0.0, True)


def test_accepted_aplica_la_regla_d7() -> None:
    assert select_x.accepted(_row("supported", 0.95, 0.5), 0.9)
    assert not select_x.accepted(_row("supported", 0.9, 0.8), 0.9)
    assert not select_x.accepted(_row("supported", 0.89), 0.9)


def test_threshold_for_respeta_el_maximo_de_falso_apoyo() -> None:
    rows = [_row("unsupported", value / 100) for value in range(0, 100, 5)]  # 20 negativas
    rows += [_row("supported", 0.99), _row("supported", 0.92)]

    threshold = select_x.threshold_for(rows, 0.05)

    assert threshold == math.nextafter(0.90, math.inf)
    assert select_x.figures(rows, threshold)["false_support"] == 0.05
    assert select_x.recall_at(rows) == 1.0


def test_calibrate_elige_el_umbral_mas_estricto() -> None:
    current = {
        "a": [_row("supported", 0.99), _row("unsupported", 0.1)],
        "b": [_row("supported", 0.99), _row("unsupported", 0.1)],
    }
    candidate = {
        "a": [_row("supported", 0.99), _row("unsupported", 0.3)],
        "b": [_row("supported", 0.99), _row("unsupported", 0.7)],
    }

    assert select_x.calibrate(candidate, current) == math.nextafter(0.7, math.inf)


def test_eligible_pide_mejora_media_sin_caidas() -> None:
    current = {"per_set": {"a": 0.40, "b": 0.50}, "mean": 0.45}

    assert select_x.eligible({"per_set": {"a": 0.52, "b": 0.49}, "mean": 0.505}, current)
    assert not select_x.eligible({"per_set": {"a": 0.60, "b": 0.47}, "mean": 0.535}, current)
    assert not select_x.eligible({"per_set": {"a": 0.44, "b": 0.52}, "mean": 0.48}, current)


def test_mcnemar_exacta() -> None:
    assert select_x.mcnemar_exact(0, 0) == 1.0
    assert select_x.mcnemar_exact(5, 0) == pytest.approx(1 / 32)
    assert select_x.mcnemar_exact(1, 1) == pytest.approx(0.75)


def test_paired_exige_las_mismas_frases() -> None:
    new = [_row("supported", 0.99, id=str(i), group=str(i % 3)) for i in range(9)]
    old = [_row("supported", 0.5, id=str(i), group=str(i % 3)) for i in range(9)]

    result = select_x.paired(new, old, 0.9)

    assert (result["only_candidate"], result["only_current"]) == (9, 0)
    assert result["recall_gain_bootstrap_95"] == [1.0, 1.0]
    with pytest.raises(ValueError, match="mismas frases"):
        select_x.paired(new, old[1:], 0.9)


def test_adopt_exige_las_tres_condiciones() -> None:
    exam = {
        "paired": {"mcnemar_p": 0.01},
        "candidate": {"false_support": 0.10},
        "current": {"false_support": 0.10},
    }
    good = {"candidate": {"false_support": 0.05}, "current": {"false_support": 0.04}}
    bad = {"candidate": {"false_support": 0.09}, "current": {"false_support": 0.04}}

    assert select_x.adopt(exam, good)["adopt"]
    assert not select_x.adopt(exam, bad)["adopt"]
