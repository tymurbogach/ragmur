"""Segunda prueba EU y sonda de coste (V03).

Todo corre sin red ni GPU: la descarga real y el cálculo en la RTX 5080 los
hace la etapa ``nli`` del runner sobre Skynet. Aquí se comprueba, con el
`skynet.remote` simulado, que cada ejecución `nli` mide también los 233
pares EU de desarrollo y el coste del modelo, sin tocar sellados ni valores
por defecto del servicio.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
import yaml  # type: ignore[import-untyped]

from eval.phase1 import datasets, nli, nli_compute, nli_data, skynet

EU_DEV_YAML = Path(__file__).resolve().parents[3] / "eval" / "eu_nli_dev.yaml"


def _eu_cases() -> list[dict[str, Any]]:
    """Casos EU de desarrollo desde el yaml revisado a mano."""
    data = yaml.safe_load(EU_DEV_YAML.read_text(encoding="utf-8"))
    assert isinstance(data, list)
    return data


def test_eu_dev_da_233_filas_con_id_caso_posicion() -> None:
    """El yaml bueno da 233 afirmaciones con id `<caso>#<n>`."""
    pairs = nli_data.load_eu_dev(EU_DEV_YAML)
    assert len(pairs) == nli_data.EU_EXPECTED_CLAIMS == 233
    by_case: dict[str, list[nli_data.EuPair]] = {}
    for pair in pairs:
        assert pair.premise.strip() and pair.hypothesis.strip() and pair.document_id
        assert pair.label in nli_data.EU_LABELS
        case, _, pos = pair.id.rpartition("#")
        assert case and pos.isdigit()
        by_case.setdefault(case, []).append(pair)
    for case, rows in by_case.items():
        assert [row.id for row in rows] == [f"{case}#{n}" for n in range(len(rows))]
    labels = {pair.label for pair in pairs}
    assert labels == {"supported", "contradicted", "unsupported"}


def test_eu_dev_falla_cerrado_con_otro_split() -> None:
    """Un caso con `split` distinto de `dev` es fallo cerrado."""
    cases = _eu_cases()
    tocadas = [dict(case) for case in cases]
    tocadas[0] = {**tocadas[0], "split": "test"}
    with pytest.raises(ValueError, match="solo admite split dev"):
        nli_data.select_eu_pairs(tocadas)


def test_eu_dev_falla_cerrado_si_el_conteo_no_es_233() -> None:
    """Sin 233 afirmaciones no hay preparado: fallo cerrado."""
    with pytest.raises(ValueError, match="233"):
        nli_data.select_eu_pairs(_eu_cases()[:10])
    with pytest.raises(ValueError, match="etiqueta"):
        tocadas = [dict(case) for case in _eu_cases()]
        claims = [dict(claim) for claim in tocadas[0]["claims"]]
        claims[0] = {**claims[0], "label": "weak"}
        tocadas[0] = {**tocadas[0], "claims": claims}
        nli_data.select_eu_pairs(tocadas)


def test_eu_dev_nunca_abre_el_test() -> None:
    """El sellado se rechaza por su nombre antes de tocar el disco."""
    faltante = Path("/tmp/no-existe/eu_nli_test.yaml")
    assert not faltante.exists()
    with pytest.raises(ValueError, match="sellado"):
        nli_data.load_eu_dev(faltante)


def test_ningun_codigo_de_la_etapa_abre_el_test() -> None:
    """Ningún módulo propio menciona cómo abrir el sellado.

    Solo `nli_data` conoce su nombre, y solo para rechazarlo sin leerlo.
    """
    root = Path(__file__).resolve().parents[3] / "eval" / "phase1"
    for name in ("nli.py", "nli_compute.py", "datasets.py"):
        source = (root / name).read_text(encoding="utf-8")
        assert "eu_nli_test" not in source, f"{name} menciona el sellado"
    source = (root / "nli_data.py").read_text(encoding="utf-8")
    assert source.count('"eu_nli_test.yaml"') == 1, "el sellado solo se nombra en la guarda"


def test_prepare_eu_escribe_el_preparado(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`prepare_eu` escribe `eu_dev.json` con una fila por afirmación."""
    monkeypatch.setattr(datasets, "PREPARED_DIR", tmp_path)
    pairs, prepared, notes = nli.prepare_eu()
    assert len(pairs) == 233
    assert prepared == tmp_path / "eu_dev.json"
    assert notes and prepared.is_file()
    payload = json.loads(prepared.read_text(encoding="utf-8"))
    assert len(payload) == 233
    assert set(payload[0]) == {"id", "premise", "hypothesis", "label", "document_id"}


def test_prepare_incluye_eu(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`prepare` deja también el preparado EU, con la misma guarda."""
    monkeypatch.setattr(datasets, "PREPARED_DIR", tmp_path)
    import eval.phase1.nli_data as data_module

    monkeypatch.setattr(data_module, "EXPECTED_TOTAL", 2)
    monkeypatch.setattr(data_module, "EXPECTED_PRINCIPAL", 1)
    monkeypatch.setattr(nli, "check_vectors", Mock(return_value=[]))
    rows = [
        {
            "ID": "1",
            "Premise": "premisa",
            "Hypothesis": "hipótesis",
            "Label": "ent",
            "Topic": "1",
            "Anno_Type": "Generate",
        },
        {
            "ID": "2",
            "Premise": "premisa",
            "Hypothesis": "hipótesis",
            "Label": "cnt",
            "Topic": "2",
            "Anno_Type": "Automated",
        },
    ]
    monkeypatch.setattr(nli, "ensure_practice", Mock(return_value={"inferes": tmp_path}))
    monkeypatch.setattr(nli, "read_train_rows", Mock(return_value=rows))
    _pairs, _prepared, notes = nli.prepare()
    assert (tmp_path / "eu_dev.json").is_file()
    assert (tmp_path / "nli.json").is_file()
    assert any("EU dev" in note for note in notes)


def _compute_env(monkeypatch: pytest.MonkeyPatch, offline: str = "1") -> Mock:
    """Entorno mínimo del cálculo con el verificador simulado."""
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://x:x@127.0.0.1:59999/x")
    monkeypatch.setenv("API_KEY_HMAC_SECRET", "test-only-hmac-secret")
    monkeypatch.setenv("HF_HUB_OFFLINE", offline)
    monkeypatch.delenv("NLI_TOKENIZER", raising=False)
    monkeypatch.delenv("NLI_TOKENIZER_REVISION", raising=False)
    monkeypatch.delenv("NLI_CANDIDATE", raising=False)
    monkeypatch.delenv("NLI_MODEL", raising=False)
    verifier = Mock()
    verifier.score_pairs.side_effect = lambda ps, hs, b: [(0.95, 0.1)] * len(hs)
    verifier.label_kind = "three-way"
    verifier.safetensors = True
    monkeypatch.setattr("ragmur.verification.nli.load_verifier", Mock(return_value=verifier))
    return verifier


def _prepared_pair_rows(tmp_path: Path, name: str, count: int) -> Path:
    """Prepara pares principales sintéticos con temas únicos."""
    pares = [
        {
            "id": f"{name}{i:04d}",
            "premise": f"premisa {i} con texto",
            "hypothesis": f"hipótesis {i}",
            "label": "supported",
            "topic": str(i),
            "anno": "Generate",
        }
        for i in range(count)
    ]
    prepared = tmp_path / f"{name}.json"
    prepared.write_text(json.dumps(pares), encoding="utf-8")
    return prepared


def test_calculo_puntua_eu_con_el_mismo_verificador(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`eu_rows` sale del mismo verificador, con un texto y sin distractores."""
    verifier = _compute_env(monkeypatch)
    prepared = _prepared_pair_rows(tmp_path, "nli", 70)
    eu = [
        {
            "id": f"eu-c-001#{n}",
            "premise": "premisa real del documento",
            "hypothesis": f"afirmación {n}",
            "label": "supported",
            "document_id": "doc-1",
        }
        for n in range(3)
    ]
    eu_path = tmp_path / "eu_dev.json"
    eu_path.write_text(json.dumps(eu), encoding="utf-8")
    out = tmp_path / "salida" / "nli-out.json"
    args = ["--prepared", str(prepared), "--eu-prepared", str(eu_path), "--out", str(out)]
    assert nli_compute.main(args) == 0
    carga = json.loads(out.read_text(encoding="utf-8"))
    assert len(carga["eu_rows"]) == 3
    for row in carga["eu_rows"]:
        assert row["kind"] == "eu_dev"
        esperado = nli_data.apply_verdict(row["e"], row["c"], 0.9, 0.5, 0.75, 0.15)
        assert esperado == "supported"
    assert verifier.score_pairs.call_count >= 2
    assert carga["probe"]["pairs"] == 64
    assert carga["probe"]["batch_size"] == 8


def test_sonda_mediana_de_tres_con_lote_8_y_calentamiento(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Un lote de calentamiento, tres repeticiones y mediana de ms/par."""
    verifier = _compute_env(monkeypatch)
    llamadas: list[tuple[int, int, int]] = []
    original = verifier.score_pairs.side_effect
    assert original is not None

    def _espia(premises: list[str], hypotheses: list[str], lote: int) -> list[tuple[float, float]]:
        llamadas.append((len(premises), len(hypotheses), lote))
        result = original(premises, hypotheses, lote)
        assert isinstance(result, list)
        return result

    verifier.score_pairs.side_effect = _espia
    tiempos = iter([0.0, 0.064, 10.0, 10.192, 20.0, 20.128])
    monkeypatch.setattr(time, "perf_counter", lambda: next(tiempos))
    prepared = _prepared_pair_rows(tmp_path, "nli", 70)
    out = tmp_path / "salida" / "nli-out.json"
    assert nli_compute.main(["--prepared", str(prepared), "--out", str(out)]) == 0
    carga = json.loads(out.read_text(encoding="utf-8"))
    sonda = carga["probe"]
    assert [lote for _, _, lote in llamadas] and all(lote == 8 for _, _, lote in llamadas)
    primeras = llamadas[:4]
    assert primeras[0] == (8, 8, 8), "primero calienta un lote sin cronometrar"
    assert all(cantidad == 64 for cantidad, _, _ in primeras[1:])
    assert len(primeras) == 4, "calentamiento más tres repeticiones"
    assert sonda["pairs"] == 64
    assert sonda["repeats"] == 3
    assert sonda["warmup_batches"] == 1
    assert sonda["ms_per_pair"] == pytest.approx(2.0)
    assert isinstance(sonda["cuda_available"], bool)
    assert "peak_mb" in sonda


def test_eu_no_cambia_la_nota(monkeypatch: pytest.MonkeyPatch) -> None:
    """EU mala con práctica buena sigue en verde, y al revés sigue en rojo."""
    pares = [
        nli_data.Pair(
            id=f"p{i:04d}",
            premise=f"premisa {i}",
            hypothesis=f"hipótesis {i}",
            label="supported",
            topic="1",
            anno="Generate",
        )
        for i in range(100)
    ]
    monkeypatch.setattr(nli_data, "EXPECTED_TOTAL", len(pares))
    monkeypatch.setattr(nli_data, "EXPECTED_PRINCIPAL", len(pares))
    monkeypatch.setattr(nli_data, "cell_mismatches", Mock(return_value=[]))

    def _fila(par: nli_data.Pair, verdict: str, human: str | None = None) -> dict[str, str]:
        return {
            "id": par.id,
            "y": human or "supported",
            "v": verdict,
            "v3": verdict,
            "v5": verdict,
        }

    buenas = [_fila(par, "supported") for par in pares[:60]]
    buenas += [_fila(par, "unsupported", "unsupported") for par in pares[60:80]]
    buenas += [_fila(par, "contradicted", "contradicted") for par in pares[80:100]]
    malas_eu = [{"id": f"eu#{i}", "y": "contradicted", "e": 0.99, "c": 0.0} for i in range(10)]
    carga: dict[str, Any] = {
        "rows": buenas,
        "eu_rows": malas_eu,
        "model": "m",
        "revision": "r",
        "thresholds": [0.9, 0.5, 0.75, 0.15],
        "device": "cpu",
        "probe": {"ms_per_pair": 3.0},
        "host_probe": {"ollama_models": [], "deploy_api_on": True},
    }
    estado, _motivo, resumen = nli.summarize(pares, carga)
    assert estado == "passed", "EU no tumba una práctica en verde"
    assert resumen["eu"]["n"] == 10
    assert resumen["eu"]["fs"] == pytest.approx(1.0)
    assert resumen["probe"] == {"ms_per_pair": 3.0}
    assert resumen["host_probe"] == {"ollama_models": [], "deploy_api_on": True}
    malas = [
        {**fila, "v": "unsupported", "v3": "unsupported", "v5": "unsupported"}
        for fila in buenas
        if fila["y"] == "supported"
    ] + [fila for fila in buenas if fila["y"] != "supported"]
    buenas_eu = [{"id": f"eu#{i}", "y": "supported", "e": 0.99, "c": 0.0} for i in range(10)]
    estado_malo, _, resumen_malo = nli.summarize(
        pares, {**carga, "rows": malas, "eu_rows": buenas_eu}
    )
    assert estado_malo == "quality_failed", "EU buena no salva una práctica en rojo"
    assert resumen_malo["eu"]["recall"] == pytest.approx(1.0)


def test_sonda_del_anfitrion_ollama_y_despliegue(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ollama vacío es lista vacía; si falla la mirada, None. El despliegue se lee."""

    def falso_remote(host: str | None, *args: str, **kwargs: Any) -> str:
        if args[:3] == ("docker", "exec", "ollama-general"):
            return "\n"
        raise AssertionError(f"orden inesperada: {args}")

    monkeypatch.setattr(skynet, "remote", falso_remote)
    assert nli.ollama_loaded_models("skynet-ts") == []
    assert nli.deploy_api_on({"abc,ragmur_deploy-api-1", "def,ragmur_deploy-postgres-1"})
    assert not nli.deploy_api_on({"def,ragmur_deploy-postgres-1"})

    def roto(_host: str | None, *args: str, **kwargs: Any) -> str:
        raise skynet.SkynetError("sin docker")

    monkeypatch.setattr(skynet, "remote", roto)
    assert nli.ollama_loaded_models("skynet-ts") is None


def test_run_remote_envia_eu_y_anota_el_anfitrion(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """El contenedor recibe `--eu-prepared` y la salida trae la sonda del anfitrión."""
    ordenes: list[list[str]] = []

    def falso_remote(host: str | None, *args: str, **kwargs: Any) -> str:
        ordenes.append(list(args))
        if args[:2] == ("docker", "ps"):
            return "abc,ragmur_deploy-api-1\n"
        if args[:3] == ("docker", "exec", "ollama-general"):
            return "\n"
        if args[:2] == ("docker", "exec"):
            return ""
        if args[:2] == ("docker", "run"):
            return "id-falso"
        raise AssertionError(f"orden inesperada: {args}")

    monkeypatch.setattr(skynet, "remote", falso_remote)
    monkeypatch.setattr(skynet, "create_network", Mock(return_value="red1"))
    monkeypatch.setattr(skynet, "stop_container", Mock())
    monkeypatch.setattr(skynet, "remove_network", Mock())
    monkeypatch.setattr(nli, "wait_for_gpu", Mock())
    monkeypatch.setattr(nli, "copy_code", Mock())
    monkeypatch.setattr(nli, "wait_compute", Mock())
    monkeypatch.delenv("RAGMUR_NLI_CANDIDATE", raising=False)
    monkeypatch.delenv("RAGMUR_NLI_MODEL", raising=False)
    monkeypatch.delenv("RAGMUR_NLI_REVISION", raising=False)
    carga = {"rows": [], "eu_rows": [], "model": "m", "revision": "r"}
    monkeypatch.setattr(nli, "collect_text", Mock(return_value=json.dumps(carga)))
    salida = nli.run_remote("skynet-ts", "run1", lambda mensaje: None, tmp_path / "log", 30.0)
    ejecuciones = [o for o in ordenes if o[:2] == ["docker", "exec"] and "-d" in o]
    assert ejecuciones and "--eu-prepared" in ejecuciones[0]
    assert "/tmp/code/eval/.datasets/phase1/prepared/eu_dev.json" in ejecuciones[0]
    assert salida["host_probe"] == {"ollama_models": [], "deploy_api_on": True}


def test_ficheros_que_viajan_cerrados_y_sin_sellados() -> None:
    """La lista cerrada trae los dos preparados y ningún sellado."""
    assert "eval/.datasets/phase1/prepared/nli.json" in nli.TRAVEL_FILES
    assert "eval/.datasets/phase1/prepared/eu_dev.json" in nli.TRAVEL_FILES
    assert "eval/.datasets/phase1/prepared" not in nli.TRAVEL_FILES, (
        "el directorio entero no viaja: solo ficheros nombrados"
    )
    for entry in nli.TRAVEL_FILES:
        assert Path(entry).name not in datasets.SEALED_NAMES, f"sellado en viaje: {entry}"
        assert "eu_nli_test" not in entry


def test_eu_dev_no_dispara_el_anti_sellados(tmp_path: Path) -> None:
    """`eu_dev.json` en preparados no es un sellado."""
    data = tmp_path / "data"
    prepared = tmp_path / "prepared"
    (data / "inferes").mkdir(parents=True)
    (data / "inferes" / "train.csv").write_text("ID\n1\n", encoding="utf-8")
    prepared.mkdir()
    (prepared / "eu_dev.json").write_text(json.dumps([{"id": "eu-c-1#0"}]), encoding="utf-8")
    assert datasets.sealed_precheck(data, prepared, set()) == []
    (data / "sqac").mkdir()
    (data / "sqac" / "dev.json").write_text("{}", encoding="utf-8")
    assert datasets.sealed_precheck(data, prepared, set()), "dev.json sigue siendo fallo"
