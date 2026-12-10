"""Etapa nli_ext R07: mapeo de etiquetas, métricas y contratos, sin red ni GPU.

El cálculo real en la RTX 5080 lo hace la etapa `nli_ext` del runner sobre
Skynet. Aquí se prueba lo mismo en pequeño: el mapeo de etiquetas de cada
conjunto, las tasas FS/recall con Wilson sobre predicciones inventadas, los
cajones de ventanas, la limpieza de recursos con dobles y que ningún dato
real entra en Git.
"""

from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from eval.phase1.runner import STAGE_TIMEOUTS, STAGES

from eval.phase1 import nli_ext, nli_ext_data, skynet, stages


def _scored(
    source: str,
    gold: bool,
    accepted: bool,
    half: str = "selection",
    windows: int = 1,
    index: int = 0,
) -> dict[str, Any]:
    """Una fila puntuada con la decisión ya cocinada (entailment 0,95 o 0,10)."""
    ent = 0.95 if accepted else 0.10
    return {
        "id": f"{source}#{half}#{windows}#{index}",
        "group": "g",
        "source": source,
        "split": "test",
        "half": half,
        "official_test": True,
        "gold": gold,
        "doc_chars": 1000,
        "e": ent,
        "c": 0.05,
        "n_windows": windows,
        "rejected": False,
    }


def test_registro_en_runner() -> None:
    """La etapa existe con su plazo de 10.800 s."""
    assert "nli_ext" in STAGES
    assert STAGE_TIMEOUTS["nli_ext"] == 10800.0
    assert stages.NLI_EXT_TIMEOUT_FALLBACK == 10800.0


def test_mapeo_de_etiquetas() -> None:
    """AttributionBench `attributable` y AggreFact 1 son apoyo; lo demás falla."""
    assert nli_ext_data.attribution_label("attributable") is True
    assert nli_ext_data.attribution_label("not attributable") is False
    with pytest.raises(ValueError, match="inválida"):
        nli_ext_data.attribution_label("attributable?")
    assert nli_ext_data.aggrefact_label(1) is True
    assert nli_ext_data.aggrefact_label(0) is False
    with pytest.raises(ValueError, match="inválida"):
        nli_ext_data.aggrefact_label(2)


def test_fs_recall_wilson_con_respuestas_conocidas() -> None:
    """Con 4 apoyadas (3 aceptadas) y 4 no (1 aceptada): FS 0,25, recall 0,75."""
    rows = [
        _scored("s", True, True, index=0),
        _scored("s", True, True, index=1),
        _scored("s", True, True, index=2),
        _scored("s", True, False, index=3),
        _scored("s", False, True, index=4),
        _scored("s", False, False, index=5),
        _scored("s", False, False, index=6),
        _scored("s", False, False, index=7),
    ]
    metrics = nli_ext_data.summarize_scored(rows, 0.9, 0.5, 0.75, 0.15)
    overall = metrics["global"]
    assert overall["n"] == 8
    assert overall["fs"] == pytest.approx(0.25)
    assert overall["recall"] == pytest.approx(0.75)
    assert overall["wilson_lo"] < 0.25 < overall["wilson_hi"]
    assert metrics["by_source"]["s"]["fs"] == pytest.approx(0.25)
    assert metrics["n_rejected"] == 0
    assert metrics["n_over_window"] == 0


def test_mitades_y_rechazadas() -> None:
    """Las mitades se separan y las rechazadas no entran en las tasas."""
    rows = [
        _scored("s", True, True, half="selection", index=0),
        _scored("s", False, False, half="selection", index=1),
        _scored("s", True, False, half="confirmation", index=2),
        _scored("s", False, True, half="confirmation", index=3),
    ]
    rejected = dict(_scored("s", False, True, half="selection", index=9))
    rejected["rejected"] = True
    rows.append(rejected)
    metrics = nli_ext_data.summarize_scored(rows, 0.9, 0.5, 0.75, 0.15)
    assert metrics["n_rejected"] == 1
    assert metrics["by_half"]["selection"]["n"] == 2
    assert metrics["by_half"]["selection"]["fs"] == pytest.approx(0.0)
    assert metrics["by_half"]["confirmation"]["fs"] == pytest.approx(1.0)
    assert metrics["global"]["n"] == 4


def test_cajones_de_ventanas() -> None:
    """Los límites 1, 2-3, 4-8 y 9+ caen donde toca."""
    assert nli_ext_data.bucket_of(1) == "1"
    assert nli_ext_data.bucket_of(2) == "2-3"
    assert nli_ext_data.bucket_of(3) == "2-3"
    assert nli_ext_data.bucket_of(4) == "4-8"
    assert nli_ext_data.bucket_of(8) == "4-8"
    assert nli_ext_data.bucket_of(9) == "9+"
    assert nli_ext_data.bucket_of(2000) == "9+"
    rows = [
        _scored("s", False, False, windows=1, index=0),
        _scored("s", False, True, windows=3, index=1),
        _scored("s", False, False, windows=8, index=2),
        _scored("s", False, True, windows=12, index=3),
    ]
    metrics = nli_ext_data.summarize_scored(rows, 0.9, 0.5, 0.75, 0.15)
    assert metrics["by_windows"]["1"]["fs"] == pytest.approx(0.0)
    assert metrics["by_windows"]["2-3"]["fs"] == pytest.approx(1.0)
    assert metrics["by_windows"]["4-8"]["n"] == 1
    assert metrics["by_windows"]["9+"]["n"] == 1
    assert metrics["over_window_share"] == pytest.approx(0.75)


def test_decision_igual_que_verify() -> None:
    """La decisión usa la misma regla que `/verify` con umbral 0,90."""
    assert nli_ext_data.is_supported(0.95, 0.1, 0.9, 0.5, 0.75, 0.15) is True
    assert nli_ext_data.is_supported(0.89, 0.1, 0.9, 0.5, 0.75, 0.15) is False
    # Apoyo fuerte con margen gana a la contradicción aislada (D7).
    assert nli_ext_data.is_supported(0.95, 0.80, 0.9, 0.5, 0.75, 0.15) is True
    assert nli_ext_data.is_supported(0.95, 0.85, 0.9, 0.5, 0.75, 0.15) is False


def test_grupos_en_orden_de_prioridad() -> None:
    """Si el plazo corta, AggreFact test y AttributionBench test van primero."""
    ids = [spec.group_id for spec in nli_ext_data.GROUPS]
    assert ids[0] == "aggrefact-test"
    assert ids[1] == "attribution-merged_test"
    assert ids[2] == "attribution-test_ood"
    assert "aggrefact-dev" in ids[-2:]
    assert len(set(ids)) == len(ids)


def test_etapa_sin_skynet_es_infra(tmp_path: Path) -> None:
    """Sin host no hay GPU: la etapa queda como infraestructura."""
    resultado = stages.run_nli_ext(tmp_path, None, timeout=10.0)
    assert resultado["state"] == "infra_error"
    assert (tmp_path / "nli_ext.json").is_file()


def test_limpieza_con_dobles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Aun con fallo del cálculo, el contenedor y la red se retiran.

    Ningún recurso lleva otro prefijo ni toca `ragmur_deploy*`: los nombres
    salen del `run_id` por `skynet.prefix` y la etiqueta de la ejecución.
    """
    vistos: list[tuple[str, ...]] = []

    def falso_remote(host: str | None, *args: str, **kwargs: Any) -> str:
        vistos.append(args)
        if args[:1] == ("nvidia-smi",):
            return "40000"
        if args[:3] == ("docker", "ps", "--format"):
            return ""
        if args[:2] == ("docker", "network") and args[2] == "create":
            return "red-falsa"
        if args[:2] == ("docker", "run"):
            return "id-falso"
        raise skynet.SkynetError("corte simulado")

    monkeypatch.setattr(skynet, "remote", falso_remote)
    monkeypatch.setattr(nli_ext, "prepare", Mock(return_value=({}, {}, ["nota de prueba"])))
    with pytest.raises(skynet.SkynetError, match="corte simulado"):
        nli_ext.run_remote(
            "skynet-ts", "miid", lambda mensaje: None, tmp_path / "x.log", tmp_path, 999.0
        )
    ordenes = [" ".join(args) for args in vistos]
    assert any("ragmur-p1-miid-net" in orden for orden in ordenes)
    assert any("ragmur-p1-miid-api" in orden for orden in ordenes)
    # El volumen de modelos (`ragmur_deploy_model_data`) se monta de solo
    # lectura, como en la etapa `nli`: lo prohibido es parar o borrar los
    # contenedores `ragmur_deploy*`, nunca montar su caché.
    assert any(":ro" in orden for orden in ordenes)
    destructivas = [
        orden
        for orden in ordenes
        if orden.startswith(("docker stop", "docker rm ", "docker network rm"))
    ]
    assert destructivas
    assert all("ragmur-p1-miid" in orden for orden in destructivas)
    assert all("ragmur_deploy-api" not in orden for orden in destructivas)
    assert any("--label ragmur.p1.run=miid" in orden for orden in ordenes)


def test_copy_code_empaqueta_los_preparados(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El tar que viaja lleva el código y los preparados de cada grupo."""
    import subprocess as proceso

    vistos_tar: list[list[str]] = []
    vistos_ssh: list[list[str]] = []

    class _FalsoProc:
        stdout: Any = None

        def wait(self, timeout: float | None = None) -> int:
            return 0

        def poll(self) -> int:
            return 0

        def kill(self) -> None:
            return None

    def falso_popen(argv: Any, **kwargs: Any) -> _FalsoProc:
        if isinstance(argv, list) and argv[0] == "tar":
            vistos_tar.append(argv)
        else:
            vistos_ssh.append(list(argv))
        return _FalsoProc()

    monkeypatch.setattr(proceso, "Popen", falso_popen)
    monkeypatch.setattr(skynet, "remote", Mock(return_value=""))
    nli_ext.copy_code("skynet-ts", "api-falsa", tmp_path / "x.log")
    assert vistos_tar, "el tar local debe lanzarse"
    empaquetado = " ".join(vistos_tar[0])
    for spec in nli_ext_data.GROUPS:
        assert nli_ext.prepared_name(spec.group_id) in empaquetado
    assert any("docker" in argv for argv in vistos_ssh)


def test_run_recoge_grupos_y_escribe_resultados(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con dobles, el run une preparados con puntuaciones y escribe el informe."""
    prepared = {
        "aggrefact-test": [
            {
                "id": "a:1",
                "document": "doc",
                "claim": "afirmación",
                "supported": True,
                "source": "llm-aggrefact/X",
                "split": "test",
                "family": "llm-aggrefact",
                "half": "selection",
                "official_test": True,
            }
        ]
    }
    monkeypatch.setattr(nli_ext, "prepare", Mock(return_value=(prepared, {}, [])))
    grupos = {
        "aggrefact-test": {
            "group": "aggrefact-test",
            "rows": [{"id": "a:1", "e": 0.95, "c": 0.05, "n_windows": 1, "rejected": False}],
        }
    }
    resto = {spec.group_id: {"group": spec.group_id, "rows": []} for spec in nli_ext_data.GROUPS}
    monkeypatch.setattr(
        nli_ext,
        "run_remote",
        Mock(
            return_value={
                "groups": {**resto, **grupos},
                "compute": {
                    "device": "cpu",
                    "model": "m",
                    "revision": "r",
                    "thresholds": [0.80116, 0.52055, 0.75, 0.15],
                },
            }
        ),
    )
    monkeypatch.setattr(nli_ext, "REPO_ROOT", tmp_path)
    resultado = nli_ext.run(tmp_path, "skynet-ts", timeout=10.0)
    assert resultado["state"] == "passed"
    assert (tmp_path / "nli_ext.json").is_file()
    informe = tmp_path / "eval" / "results" / f"nli-ext-{nli_ext.NLI_EXT_DATE}.md"
    assert informe.is_file()
    texto = informe.read_text(encoding="utf-8")
    assert "0,90" in texto and "inglés" in texto


def test_sin_datos_reales_en_git() -> None:
    """Los tests solo usan pares inventados: ningún documento externo."""
    fuente = Path(__file__).read_text(encoding="utf-8")
    # Partidos para no nombrarlos en claro dentro del propio test.
    for marca in ("contamination" + "_identifier", "par" + "quet", "refer" + "ence"):
        assert marca not in fuente
    for nombre in ("nli_ext_data", "nli_ext_compute", "nli_ext"):
        origen = Path(__file__).resolve().parents[3] / "eval" / "phase1" / f"{nombre}.py"
        texto = origen.read_text(encoding="utf-8")
        assert "load_dataset" not in texto and "git clone" not in texto


def test_calculo_por_lotes_con_falso_verificador() -> None:
    """El cálculo agrupa por lotes, cuenta ventanas y aparta las largas."""
    from eval.phase1 import nli_ext_compute

    class _FalsoTok:
        def num_special_tokens_to_add(self, pair: bool = False) -> int:
            return 3

        def __call__(self, text: object, add_special_tokens: bool = False) -> dict[str, list[int]]:
            return {"input_ids": [1] * (len(str(text)) // 4 + 1)}

    class _FalsoVerificador:
        max_length = 512
        tokenizer = _FalsoTok()

        def check_hypothesis(self, hypothesis: str) -> None:
            if len(hypothesis) > 100:
                raise ValueError("hipótesis larga")

        def score_pairs(
            self, premises: list[str], hypotheses: list[str], batch_size: int
        ) -> list[tuple[float, float]]:
            return [(0.9, 0.1)] * len(hypotheses)

    pares = [{"id": f"p{i}", "document": "texto " * 50, "claim": "corta"} for i in range(5)] + [
        {"id": "larga", "document": "texto", "claim": "x" * 101}
    ]
    filas, rechazadas = nli_ext_compute.score_group(
        _FalsoVerificador(), pares, batch_size=8, outer_batch=2
    )
    assert rechazadas == 1
    assert len(filas) == 6
    assert sum(1 for fila in filas if fila.get("rejected")) == 1
    assert all(fila["n_windows"] >= 1 for fila in filas if not fila.get("rejected"))


def test_resumen_falla_si_cambia_el_umbral() -> None:
    """Un umbral distinto de 0,90 no se mide: la etapa falla en duro."""
    estado, motivo, _ = nli_ext.summarize(
        {}, {}, {"groups": {}, "compute": {"thresholds": [0.75, 0.5, 0.75, 0.15]}}
    )
    assert estado == "hard_failed" and "umbral" in motivo
