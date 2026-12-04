"""Etapa verify_e2e R08: constructor, métricas y contratos, sin red ni GPU.

El cálculo real (ingesta y `/verify` por la API desechable de Skynet) lo hace
la etapa `verify_e2e` del runner. Aquí se prueba lo mismo en pequeño: que el
constructor respeta sus invariantes con pares inventados, que las métricas
dan la nota esperada con respuestas cocinadas y que la limpieza solo toca
recursos de la ejecución.
"""

import time as tiempo
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from eval.phase1.nli_data import Pair
from eval.phase1.runner import STAGE_TIMEOUTS, STAGES
from eval.phase1.verify_cases import VerifyCase

from eval.phase1 import nli_data, skynet, stages, verify_cases, verify_e2e
from eval.phase1 import service as service_stage


def _pair(pid: str, label: str, topic: str) -> Pair:
    """Un par inventado con premisa única (sin datos reales)."""
    return Pair(
        id=pid,
        premise=f"premisa inventada {pid}",
        hypothesis=f"hipótesis inventada {pid}",
        label=label,
        topic=topic,
        anno="Generate",
    )


def _pairs(n_ent: int = 12, n_cnt: int = 10, n_neutral: int = 10) -> list[Pair]:
    """Juego sintético repartido por los temas 1-5."""
    out: list[Pair] = []
    for i in range(n_ent):
        out.append(_pair(f"ent-{i}", "supported", str(1 + i % 5)))
    for i in range(n_cnt):
        out.append(_pair(f"cnt-{i}", "contradicted", str(1 + (i + 2) % 5)))
    for i in range(n_neutral):
        out.append(_pair(f"neu-{i}", "unsupported", str(1 + (i + 4) % 5)))
    return out


def test_registro_en_runner() -> None:
    """La etapa existe con su plazo de 7.200 s."""
    assert "verify_e2e" in STAGES
    assert STAGE_TIMEOUTS["verify_e2e"] == 7200.0
    assert stages.VERIFY_E2E_TIMEOUT_FALLBACK == 7200.0


def test_ids_estables_y_esperado_por_clase() -> None:
    """Id `r08-<par>-<clase>`, mitad por hash y etiqueta esperada."""
    cases = verify_cases.build_cases(_pairs())
    by_id = {case.case_id: case for case in cases}
    assert by_id["r08-ent-0-K1"].expected == "supported"
    assert by_id["r08-ent-0-K2"].expected == "not-supported"
    for case in cases:
        assert case.half == nli_data.half_of(case.case_id)
        assert case.half in ("selection", "confirmation")
        assert case.case_id == f"r08-{case.pair_id}-{case.kind}"
    kinds = {case.case_id: case.kind for case in cases}
    assert kinds["r08-cnt-0-K3"] == "K3"
    assert kinds["r08-neu-0-K4"] == "K4"


def test_k1_k3_k4_llevan_su_premisa_y_k2_no() -> None:
    """La evidencia propia solo va en K1/K3/K4; K2 son solo distractoras."""
    pairs = _pairs()
    by_id = {pair.id: pair for pair in pairs}
    cases = verify_cases.build_cases(pairs, n_cnt=6, n_neutral=6)
    for case in cases:
        own = by_id[case.pair_id]
        evidence = [by_id[pid] for pid in case.evidence_pair_ids]
        assert case.hypothesis == own.hypothesis
        if case.kind == "K2":
            assert case.pair_id not in case.evidence_pair_ids
            assert len(evidence) == 3
            assert all(item.premise != own.premise for item in evidence)
        else:
            assert case.evidence_pair_ids[0] == case.pair_id
            assert len(evidence) == 3
            assert all(item.premise != own.premise for item in evidence[1:])


def test_distractoras_de_otro_tema_y_de_la_misma_mitad() -> None:
    """Ninguna distractora comparte tema ni viene de la otra mitad."""
    pairs = _pairs()
    by_id = {pair.id: pair for pair in pairs}
    cases = verify_cases.build_cases(pairs, n_cnt=6, n_neutral=6)
    for case in cases:
        own = by_id[case.pair_id]
        for pid in case.evidence_pair_ids:
            if pid == case.pair_id:
                continue
            other = by_id[pid]
            assert other.topic != own.topic
            assert nli_data.half_of(pid) == case.half


def test_evidencia_propia_de_una_mitad_no_distrae_en_la_otra() -> None:
    """Ningún par es evidencia en una mitad y distractora en la otra."""
    pairs = _pairs()
    cases = verify_cases.build_cases(pairs, n_cnt=6, n_neutral=6)
    own_in: dict[str, set[str]] = {"selection": set(), "confirmation": set()}
    for case in cases:
        if case.kind in ("K1", "K3", "K4"):
            own_in[case.half].add(case.pair_id)
    for case in cases:
        other = "confirmation" if case.half == "selection" else "selection"
        for pid in case.evidence_pair_ids:
            if pid != case.pair_id:
                assert pid not in own_in[other]


def test_determinismo_con_la_semilla() -> None:
    """Misma entrada y misma semilla dan los mismos casos; otra, distintos."""
    pairs = _pairs(n_ent=20, n_cnt=14, n_neutral=14)
    first = verify_cases.build_cases(pairs, n_cnt=8, n_neutral=8)
    second = verify_cases.build_cases(pairs, n_cnt=8, n_neutral=8)
    assert [(c.case_id, c.evidence_pair_ids) for c in first] == [
        (c.case_id, c.evidence_pair_ids) for c in second
    ]
    other = verify_cases.build_cases(pairs, n_cnt=8, n_neutral=8, seed=7)
    assert [(c.case_id, c.evidence_pair_ids) for c in first] != [
        (c.case_id, c.evidence_pair_ids) for c in other
    ]


def test_tamano_minimo_por_clase() -> None:
    """Con 700/650/650 pares cada clase ronda al menos 600 casos."""
    pairs = _pairs(n_ent=700, n_cnt=650, n_neutral=650)
    cases = verify_cases.build_cases(pairs)
    counts = verify_cases.count_by_kind_half(cases)
    for kind in ("K1", "K2", "K3", "K4"):
        assert counts[kind]["selection"] + counts[kind]["confirmation"] >= 600


def test_agregado_de_veredictos() -> None:
    """Una frase manda; con varias, el apoyo exige unanimidad."""
    assert verify_cases.case_verdict(["supported"]) == "supported"
    assert verify_cases.case_verdict(["contradicted"]) == "contradicted"
    assert verify_cases.case_verdict(["weak"]) == "weak"
    assert verify_cases.case_verdict(["unsupported"]) == "unsupported"
    assert verify_cases.case_verdict(["supported", "supported"]) == "supported"
    assert verify_cases.case_verdict(["supported", "unsupported"]) == "weak"
    assert verify_cases.case_verdict(["supported", "contradicted"]) == "weak"
    assert verify_cases.case_verdict(["contradicted", "unsupported"]) == "contradicted"
    assert verify_cases.case_verdict(["weak", "unsupported"]) == "weak"
    with pytest.raises(ValueError, match="al menos una frase"):
        verify_cases.case_verdict([])
    with pytest.raises(ValueError, match="inválido"):
        verify_cases.case_verdict(["inventado"])


def _scored_case(case_id: str, kind: str, half: str) -> VerifyCase:
    """Un caso mínimo para probar las métricas."""
    return VerifyCase(
        case_id=case_id,
        kind=kind,
        hypothesis="hipótesis",
        pair_id="par",
        topic="1",
        evidence_pair_ids=("a", "b", "c"),
        expected=verify_cases.expected_of(kind),
        half=half,
    )


def test_metricas_con_respuestas_conocidas() -> None:
    """FS 2/6, recall 1/2 y contradicción 1/2 con veredictos cocinados."""
    cases = [
        _scored_case("r08-a-K1", "K1", "selection"),
        _scored_case("r08-b-K1", "K1", "confirmation"),
        _scored_case("r08-c-K2", "K2", "selection"),
        _scored_case("r08-d-K2", "K2", "confirmation"),
        _scored_case("r08-e-K3", "K3", "selection"),
        _scored_case("r08-f-K3", "K3", "confirmation"),
        _scored_case("r08-g-K4", "K4", "selection"),
        _scored_case("r08-h-K4", "K4", "confirmation"),
    ]
    verdicts = {
        "r08-a-K1": "supported",
        "r08-b-K1": "unsupported",
        "r08-c-K2": "supported",
        "r08-d-K2": "unsupported",
        "r08-e-K3": "contradicted",
        "r08-f-K3": "supported",
        "r08-g-K4": "weak",
        "r08-h-K4": "unsupported",
    }
    summary = verify_cases.summarize(cases, verdicts)
    assert summary["n_cases"] == 8
    assert summary["n_scored"] == 8
    assert summary["n_missing"] == 0
    total = summary["total"]
    assert isinstance(total, dict)
    assert total["false_support"]["rate"] == pytest.approx(0.3333)
    assert total["recall_support"]["rate"] == pytest.approx(0.5)
    assert total["recall_contradicted"]["rate"] == pytest.approx(0.5)
    assert total["k3_not_supported"]["rate"] == pytest.approx(0.5)
    for key in ("false_support", "recall_support", "recall_contradicted"):
        entry = total[key]
        assert entry["wilson_lo"] <= entry["rate"] <= entry["wilson_hi"]
    assert summary["by_half"]["selection"]["n"] == 4
    assert summary["by_half"]["confirmation"]["n"] == 4
    assert summary["counts"]["K1"] == {"selection": 1, "confirmation": 1}


def test_rechazados_no_entran_en_tasas() -> None:
    """Los casos sin veredicto se cuentan aparte y no puntúan."""
    cases = [_scored_case("r08-a-K1", "K1", "selection")]
    summary = verify_cases.summarize(cases, {})
    assert summary["n_missing"] == 1
    assert summary["n_scored"] == 0


def _respuesta(verdicts: list[str], best: list[str | None] | None = None) -> Any:
    """Respuesta falsa de `/verify` con veredictos y evidencias dadas."""
    claims = []
    for index, verdict in enumerate(verdicts):
        chunk = None if best is None else best[index]
        score = 0.0 if verdict == "unsupported" else 0.9
        claims.append(
            {"text": f"frase {index}", "verdict": verdict, "score": score, "best_chunk_id": chunk}
        )
    return {"claims": claims}


def test_aislamiento_sin_fugas() -> None:
    """La sonda igual que la base (todo sin apoyo) no deja fugas."""
    base = {
        "claims": [{"text": "x", "verdict": "unsupported", "score": 0.0, "best_chunk_id": None}]
    }
    assert verify_e2e.probe_leak(base, dict(base)) is None


def test_aislamiento_detecta_veredicto_evidencia_y_score() -> None:
    """Apoyo, contradicción, evidencia citada o score delatan la fuga."""
    base = {
        "claims": [{"text": "x", "verdict": "unsupported", "score": 0.0, "best_chunk_id": None}]
    }
    assert verify_e2e.probe_leak(base, _respuesta(["supported"])) is not None
    assert verify_e2e.probe_leak(base, _respuesta(["weak"])) is not None
    assert verify_e2e.probe_leak(base, _respuesta(["contradicted"])) is not None
    assert verify_e2e.probe_leak(base, _respuesta(["unsupported"], ["algun-chunk"])) is not None
    con_score = {
        "claims": [{"text": "x", "verdict": "unsupported", "score": 0.2, "best_chunk_id": None}]
    }
    assert verify_e2e.probe_leak(base, con_score) is not None
    assert verify_e2e.probe_leak(base, {"claims": []}) is not None


def _http(status: int | None, data: dict[str, Any]) -> Any:
    """Respuesta HTTP falsa con el estado y el cuerpo dados."""
    return service_stage.HttpResponse(status=status, data=data)


def test_evaluar_aislamiento() -> None:
    """Códigos distintos o conexión perdida también cuentan como fuga."""
    base = _http(200, _respuesta(["unsupported"], [None]))
    misma = _http(200, _respuesta(["unsupported"], [None]))
    assert verify_e2e.evaluate_isolation(base, {"sonda": misma}) == []
    distinta = _http(200, _respuesta(["supported"], [None]))
    assert verify_e2e.evaluate_isolation(base, {"tenant": distinta}) != []
    otro_codigo = _http(404, _respuesta(["unsupported"], [None]))
    assert verify_e2e.evaluate_isolation(base, {"tenant": otro_codigo}) != []
    perdida = _http(None, {})
    assert verify_e2e.evaluate_isolation(perdida, {"tenant": misma}) != []


def test_etapa_sin_skynet_es_infra(tmp_path: Path) -> None:
    """Sin host no hay servicio aislado: la etapa queda como infraestructura."""
    resultado = stages.run_verify_e2e(tmp_path, None, timeout=10.0)
    assert resultado["state"] == "infra_error"
    assert (tmp_path / "verify_e2e.json").is_file()


def test_resumen_falla_con_fugas_y_sin_medir() -> None:
    """Fugas o casos sin veredicto son fallo duro; lo limitado no tumba."""
    cases = [_scored_case("r08-a-K1", "K1", "selection")]
    estado, _, _ = verify_e2e.summarize(
        cases, {"r08-a-K1": "supported"}, {}, ["tenant: fuga"], 0, None, {}
    )
    assert estado == "hard_failed"
    estado, _, _ = verify_e2e.summarize(cases, {}, {}, [], 0, None, {})
    assert estado == "hard_failed"
    estado, motivo, _ = verify_e2e.summarize(cases, {"r08-a-K1": "supported"}, {}, [], 3, None, {})
    assert estado == "passed" and "limitados" in motivo


def test_limpieza_con_dobles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Aun con fallo, el contenedor y la red se retiran con su etiqueta.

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
        if args[:2] == ("docker", "volume") and args[2] == "create":
            return "vol-falso"
        if args[:2] == ("docker", "run"):
            return "id-falso"
        raise skynet.SkynetError("corte simulado")

    monkeypatch.setattr(skynet, "remote", falso_remote)
    monkeypatch.setattr(verify_e2e, "prepare", Mock(return_value=([], [], {}, {}, tmp_path, [])))
    with pytest.raises(skynet.SkynetError, match="corte simulado"):
        verify_e2e.run_remote(
            "skynet-ts", "miid", tmp_path, lambda mensaje: None, 999.0, [], [], {}, {}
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


def test_run_recoge_veredicto_y_escribe_resultados(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con dobles, el run une casos con puntuaciones y escribe el informe."""
    case = _scored_case("r08-a-K1", "K1", "selection")
    monkeypatch.setattr(
        verify_e2e, "prepare", Mock(return_value=([case], [], {}, {}, tmp_path, []))
    )
    monkeypatch.setattr(
        verify_e2e,
        "run_remote",
        Mock(
            return_value={
                "state": "passed",
                "reason": "1 caso",
                "summary": verify_e2e.summarize(
                    [case], {"r08-a-K1": "supported"}, {}, [], 0, None, {"commit": "x"}
                )[2],
            }
        ),
    )
    monkeypatch.setattr(verify_e2e, "REPO_ROOT", tmp_path)
    resultado = verify_e2e.run(tmp_path, "skynet-ts", timeout=10.0)
    assert resultado["state"] == "passed"
    assert (tmp_path / "verify_e2e.json").is_file()
    informe = tmp_path / "eval" / "results" / f"verify-e2e-{verify_e2e.VERIFY_E2E_DATE}.md"
    assert informe.is_file()
    texto = informe.read_text(encoding="utf-8")
    assert "0,90" in texto and "español" in texto


def test_por_pares_ausente_no_tumba() -> None:
    """Sin fichero de comparación, el resumen sigue valiendo (se anota)."""
    assert verify_e2e.load_pairwise() is None or isinstance(verify_e2e.load_pairwise(), dict)


def test_modelo_del_servicio_sin_secretos() -> None:
    """El modelo y la revisión salen de los valores por defecto del código."""
    modelo, revision = verify_e2e._service_model()
    assert modelo.startswith("MoritzLaurer/")
    assert len(revision) == 40


def test_nombre_de_premisa_estable() -> None:
    """El modelo y la revisión salen de los valores por defecto del código."""
    modelo, revision = verify_e2e._service_model()
    assert modelo.startswith("MoritzLaurer/")
    assert len(revision) == 40
    """El TXT de una premisa siempre se llama igual."""
    assert verify_e2e.premise_filename("hola") == verify_e2e.premise_filename("hola")
    assert verify_e2e.premise_filename("hola") != verify_e2e.premise_filename("adiós")
    assert verify_e2e.premise_filename("hola").endswith(".txt")


def test_paciente_repite_503_y_devuelve_otro_codigo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Los 503 se reintentan; otra respuesta vuelve tal cual."""
    monkeypatch.setattr(tiempo, "sleep", lambda segundos: None)
    llamadas = {"n": 0}

    def lado(*args: Any, **kwargs: Any) -> Any:
        llamadas["n"] += 1
        if llamadas["n"] < 3:
            return service_stage.HttpResponse(status=503, data={"code": "x"})
        return service_stage.HttpResponse(status=200, data={"ok": True})

    corredor = Mock()
    corredor.call = lado
    caja: dict[str, Any] = {"host": "ninguno"}
    respuesta = verify_e2e.call_patiently(
        caja, corredor, lambda mensaje: None, "prueba", 60.0, lado
    )
    assert respuesta.status == 200
    assert llamadas["n"] == 3


def test_paciente_agota_presupuesto_y_anota_el_cuerpo() -> None:
    """Si el 503 persiste, vuelve la última respuesta y el cuerpo se recorta."""
    corredor = Mock()
    corredor.call = Mock(
        return_value=service_stage.HttpResponse(status=503, data={"detail": "y" * 500})
    )
    caja: dict[str, Any] = {"host": "ninguno"}
    respuesta = verify_e2e.call_patiently(
        caja, corredor, lambda mensaje: None, "prueba", 0.0, lambda: None
    )
    assert respuesta.status == 503
    assert len(verify_e2e.short_body(respuesta)) <= 300
