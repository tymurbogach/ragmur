"""Etapa nli C03: cargador cerrado, selección, métricas y paridad con /verify.

Todo corre sin red ni GPU: la descarga real y el cálculo en la RTX 5080 los
hace la etapa ``nli`` del runner sobre Skynet.
"""

import asyncio
import hashlib
import json
import time
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any
from unittest.mock import Mock
from uuid import uuid4

import pytest
from eval.phase1.nli_data import Pair

from eval.phase1 import datasets, nli, nli_data, skynet, stages


def _pair(pair_id: str, topic: str, premise: str, anno: str = "Generate") -> Pair:
    """Construye un par sintético con etiqueta válida."""
    return Pair(
        id=pair_id,
        premise=premise,
        hypothesis=f"hipótesis {pair_id}",
        label="supported",
        topic=topic,
        anno=anno,
    )


def test_cargador_rechaza_sellados_y_otras_urls_sin_red(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nada fuera de la lista cerrada provoca ni una petición de red."""

    def _prohibido(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("el cargador no debe tocar la red para rechazar")

    monkeypatch.setattr(urllib.request, "urlopen", _prohibido)
    with pytest.raises(ValueError, match="lista cerrada"):
        datasets.download_allowed("https://example.com/train.csv")
    with pytest.raises(ValueError, match="lista cerrada"):
        datasets.download_allowed(
            "https://huggingface.co/datasets/venelin/inferes/resolve/otro/train.csv"
        )
    with pytest.raises(ValueError, match="lista cerrada"):
        datasets.download_allowed(
            "https://huggingface.co/datasets/venelin/inferes/resolve/"
            "c371a1915e6902b40182b2ae83c5ec7fe5e6cbd2/test.csv"
        )
    with pytest.raises(ValueError, match="lista cerrada"):
        datasets.allowed_target(
            "https://huggingface.co/datasets/PlanTL-GOB-ES/SQAC/resolve/x/dev.json"
        )


def test_descarga_atomica_y_con_huella(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """La descarga verifica la huella y no deja el temporal con el nombre final."""
    payload = b"ID,Premise\n1,hola\n"
    digest = hashlib.sha256(payload).hexdigest()
    url = "https://huggingface.test/only/train.csv"
    monkeypatch.setitem(datasets.ALLOWED, url, ("solo/train.csv", digest))
    monkeypatch.setattr(datasets, "DATASETS_DIR", tmp_path)

    class _Respuesta:
        def __enter__(self) -> "_Respuesta":
            return self

        def __exit__(self, *args: Any) -> None:
            return None

        def read(self) -> bytes:
            return payload

    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _Respuesta())
    target = datasets.download_allowed(url)
    assert target.read_bytes() == payload
    assert not target.with_name(target.name + ".tmp").exists()

    def _red(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("con el fichero presente no debe haber red")

    monkeypatch.setattr(urllib.request, "urlopen", _red)
    assert datasets.download_allowed(url) == target


def test_sellados_y_reserva_fallan_sin_red(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """dev.json, test.json, test.csv o una pregunta reserva son fallo cerrado."""
    data = tmp_path / "data"
    prepared = tmp_path / "prepared"
    (data / "inferes").mkdir(parents=True)
    (data / "inferes" / "train.csv").write_text("ID\n1\n", encoding="utf-8")
    assert datasets.sealed_precheck(data, prepared, set()) == []
    (data / "sqac").mkdir()
    (data / "sqac" / "dev.json").write_text("{}", encoding="utf-8")
    errors = datasets.sealed_precheck(data, prepared, set())
    assert any("dev.json" in error for error in errors)
    (data / "sqac" / "dev.json").unlink()
    (data / "x").mkdir()
    (data / "x" / "test.csv").write_text("a", encoding="utf-8")
    assert datasets.sealed_precheck(data, prepared, set()), "test.csv debe fallar"
    (data / "x" / "test.csv").unlink()
    prepared.mkdir()
    (prepared / "nli.json").write_text(json.dumps([{"id": "q-reserva-1"}]), encoding="utf-8")
    errors = datasets.sealed_precheck(data, prepared, {"q-reserva-1"})
    assert any("reserva" in error for error in errors)
    # Con XQuAD-es descargado se usa un id real de la reserva. CI no lo tiene: se simula.
    reales = datasets.load_reserve_ids()
    reserva = next(iter(reales), "q-reserva-2")
    if not reales:
        monkeypatch.setattr(datasets, "load_reserve_ids", lambda: {reserva})
    (prepared / "nli.json").write_text(json.dumps([{"id": reserva}]), encoding="utf-8")
    monkeypatch.setattr(datasets, "DATASETS_DIR", data)
    monkeypatch.setattr(datasets, "PREPARED_DIR", prepared)
    with pytest.raises(datasets.SealedError):
        datasets.assert_no_sealed()


def test_vectores_de_distractores_con_datos_reales() -> None:
    """1968 y 2148 eligen sus 4 distractores con el algoritmo exacto."""
    fixture = Path(__file__).parent / "fixtures" / "inferes_vectors.json"
    rows = json.loads(fixture.read_text(encoding="utf-8"))["rows"]
    assert len(rows) == nli_data.EXPECTED_TOTAL
    ordered = [
        Pair(id=r[0], premise=r[2], hypothesis="h", label="supported", topic=r[1], anno="Generate")
        for r in rows
    ]
    by_id = {pair.id: pair for pair in ordered}
    for wanted_id, wanted in nli_data.EXPECTED_VECTORS.items():
        got = tuple(extra.id for extra in nli_data.distractors(ordered, by_id[wanted_id], 5)[1:])
        assert got == wanted, f"vector {wanted_id}"
        single = nli_data.distractors(ordered, by_id[wanted_id], 1)
        assert [pair.id for pair in single] == [wanted_id]


def test_seleccion_congelada() -> None:
    """Temas 1-5, textos no vacíos, orden del fichero y etiquetas traducidas."""
    rows = [
        {
            "ID": "1",
            "Premise": "p",
            "Hypothesis": "h",
            "Label": "ent",
            "Topic": "1",
            "Anno_Type": "Generate",
        },
        {
            "ID": "2",
            "Premise": "  ",
            "Hypothesis": "h",
            "Label": "ent",
            "Topic": "1",
            "Anno_Type": "Generate",
        },
        {
            "ID": "3",
            "Premise": "p",
            "Hypothesis": "h",
            "Label": "cnt",
            "Topic": "6",
            "Anno_Type": "Generate",
        },
        {
            "ID": "4",
            "Premise": "p",
            "Hypothesis": "h",
            "Label": "neutral",
            "Topic": "5",
            "Anno_Type": "Automated",
        },
    ]
    selected = nli_data.select_pairs(rows)
    assert [pair.id for pair in selected] == ["1", "4"]
    assert [pair.label for pair in selected] == ["supported", "unsupported"]
    assert [pair.id for pair in nli_data.principal_only(selected)] == ["1"]
    with pytest.raises(ValueError, match="etiqueta desconocida"):
        nli_data.select_pairs([{**rows[0], "Label": "otra"}])
    with pytest.raises(ValueError):
        nli_data.distractors(selected, selected[0], 0)


def test_veredicto_precedencia_y_wilson() -> None:
    """La contradicción gana salvo apoyo fuerte con margen; Wilson acota."""
    assert nli_data.apply_verdict(0.9, 0.8) == "contradicted"
    assert nli_data.apply_verdict(0.9, 0.1) == "supported"
    assert nli_data.apply_verdict(0.6, 0.1) == "weak"
    assert nli_data.apply_verdict(0.1, 0.1) == "unsupported"
    # D7: el apoyo fuerte con margen suficiente gana a la contradicción aislada.
    assert nli_data.apply_verdict(0.95, 0.80) == "supported"
    assert nli_data.apply_verdict(0.95, 0.80, conflict_margin=0.2) == "contradicted"
    low, high = nli_data.wilson(0, 0)
    assert (low, high) == (0.0, 1.0)
    low, high = nli_data.wilson(70, 1000)
    assert low < 0.07 < high and high - low < 0.05


def test_metricas_y_celdas() -> None:
    """Matrices, referencias y comparación ±5 sobre datos sintéticos."""
    rows: list[dict[str, str]] = []
    for human, cells in nli_data.EXPECTED_CELLS[1].items():
        for verdict, count in zip(nli_data.VERDICTS, cells, strict=True):
            rows.extend([{"y": human, "v": verdict}] * count)
    matrix = nli_data.confusion(rows, "v")
    assert matrix["supported"]["supported"] == 1027
    assert nli_data.cell_mismatches(matrix, 1) == []
    refs = nli_data.quality_refs(matrix)
    assert refs["recall_support"] == pytest.approx(1027 / 1343)
    assert refs["false_support"] == pytest.approx(70 / 1781)
    assert nli_data.quality_errors({**refs, "false_support": 0.0, "recall_support": 1.0}) == []
    assert nli_data.quality_errors({**refs, "false_support": 0.06}), "detecta el respaldo falso"
    desviada = dict(matrix)
    desviada["supported"] = matrix["supported"] + Counter({"supported": 100})
    fallo = nli_data.cell_mismatches(desviada, 1)
    assert len(fallo) == 1 and "1 textos supported/supported" in fallo[0]


def test_calculo_sin_cargadores_de_conjuntos() -> None:
    """El cálculo del contenedor no importa cargadores de datasets.

    La única descarga permitida es la de pesos del modelo y su tokenizador
    desde Hugging Face (`snapshot_download` de `huggingface_hub` con patrones
    cerrados a `safetensors` y ficheros de tokenizador, V02): nunca conjuntos,
    reservas ni cachés de datasets.
    """
    root = Path(__file__).resolve().parents[3] / "eval" / "phase1"
    forbidden = (
        "eval.inferes",
        "eval.reader",
        "load_dataset",
        "git clone",
        "datasets.download",
    )
    for name in ("nli_compute.py", "nli_data.py"):
        source = (root / name).read_text(encoding="utf-8")
        for marker in forbidden:
            assert marker not in source, f"{name} menciona {marker}"
    compute = (root / "nli_compute.py").read_text(encoding="utf-8")
    assert "snapshot_download" in compute
    assert "allow_patterns" in compute


def test_etapa_nli_sin_skynet_es_infra(tmp_path: Path) -> None:
    """Sin host no hay GPU: la etapa queda como infraestructura, sin red."""
    result = stages.run_nli(tmp_path, None, timeout=10.0)
    assert result["state"] == "infra_error"
    assert (tmp_path / "nli.json").is_file()


def test_paridad_con_la_ruta_verify(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """La regla de veredicto coincide con /verify llamando a la ruta."""
    from ragmur.api.routes import verify as verify_module
    from ragmur.api.routes.verify import router  # noqa: F401  (la ruta existe)
    from ragmur.api.schemas import VerifyRequest
    from ragmur.core.config import get_settings
    from ragmur.retrieval import store

    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://x:x@127.0.0.1:59999/x")
    monkeypatch.setenv("QDRANT_URL", "http://127.0.0.1:59998")
    monkeypatch.setenv("API_KEY_HMAC_SECRET", "test-only-hmac-secret")
    get_settings.cache_clear()

    tenant_id, document_id, chunk_id = uuid4(), uuid4(), uuid4()

    class _Sesion:
        def __init__(self, valid: set[object]) -> None:
            self._valid = valid

        async def __aenter__(self) -> "_Sesion":
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def scalars(self, *args: object, **kwargs: object) -> Mock:
            consultas = Mock()
            consultas.all.return_value = list(self._valid)
            return consultas

    points = [
        store.StoredPoint(
            id=chunk_id,
            payload={"document_id": str(document_id), "text": "El plazo es 48 horas."},
        )
    ]

    async def _puntos(*args: object, **kwargs: object) -> Any:
        return points

    monkeypatch.setattr(store, "retrieve_points", _puntos)

    async def _llamar(ent: float, contra: float) -> str:
        verificador = Mock()
        verificador.check_hypothesis.return_value = None
        verificador.score_pairs.side_effect = lambda ps, hs, b: [(ent, contra)] * len(hs)
        recursos = Mock()
        recursos.verifier = verificador
        recursos.models.lock = asyncio.Lock()
        recursos.sessions.return_value = _Sesion({document_id})
        respuesta = await verify_module.verify(
            VerifyRequest(answer="El plazo es 48 horas.", chunk_ids=[chunk_id]),
            tenant_id,
            recursos,
        )
        assert len(respuesta.claims) == 1
        return respuesta.claims[0].verdict

    for ent, contra in [(0.9, 0.8), (0.9, 0.1), (0.6, 0.1), (0.1, 0.1), (0.95, 0.80)]:
        esperado = nli_data.apply_verdict(ent, contra)
        assert asyncio.run(_llamar(ent, contra)) == esperado
    get_settings.cache_clear()


def test_mapa_de_etiquetas_lee_id2label_en_los_dos_ordenes() -> None:
    """El mapa se lee de la configuración del modelo, no de un orden supuesto.

    El modelo actual usa 0:entailment y los candidatos C1/C3 de N01 usan el
    orden invertido 0:contradiction (N01): ambos deben resolverse al concepto.
    No se instancia ningún modelo: solo la función pura de búsqueda de índice.
    """
    from ragmur.verification.nli import _find_label_index

    actual = {0: "ENTAILMENT", 1: "NEUTRAL", 2: "CONTRADICTION"}
    assert _find_label_index(actual, ("entail",)) == 0
    assert _find_label_index(actual, ("neutral",)) == 1
    assert _find_label_index(actual, ("contradict", "contra")) == 2

    invertido = {0: "contradiction", 1: "neutral", 2: "entailment"}
    assert _find_label_index(invertido, ("entail",)) == 2
    assert _find_label_index(invertido, ("neutral",)) == 1
    assert _find_label_index(invertido, ("contradict", "contra")) == 0


def test_mitades_por_hash_son_estables_y_cubren_todo() -> None:
    """El reparto por hash del id es determinista, disjunto y completo."""
    pares = [_pair(f"p{i:04d}", "1", f"premisa {i}") for i in range(200)]
    mitades = nli_data.split_halves(pares)
    assert set(mitades) == {"selection", "confirmation"}
    assert len(mitades["selection"]) + len(mitades["confirmation"]) == len(pares)
    assert {par.id for par in mitades["selection"]}.isdisjoint(
        {par.id for par in mitades["confirmation"]}
    )
    assert mitades["selection"] and mitades["confirmation"]
    assert abs(len(mitades["selection"]) - len(mitades["confirmation"])) < 60
    # Estable entre llamadas y ajeno al orden de la lista: cada id cae
    # siempre en la misma mitad, aunque el orden interno siga a la entrada.
    repetidas = nli_data.split_halves(list(reversed(pares)))
    for nombre in nli_data.HALVES:
        assert {par.id for par in repetidas[nombre]} == {par.id for par in mitades[nombre]}
    assert all(nli_data.half_of(par.id) in nli_data.HALVES for par in pares)


def test_resumen_publica_modelo_y_mitades(monkeypatch: pytest.MonkeyPatch) -> None:
    """``nli.json`` registra el modelo usado y las cifras de cada mitad.

    Con 40 negativos sin fallos el Wilson superior queda bajo 0,10 y el
    resumen sale en verde: lo que se comprueba son las claves nuevas, no la
    calidad.
    """
    pares = [_pair(f"p{i:04d}", "1", f"premisa {i}") for i in range(100)]
    monkeypatch.setattr(nli_data, "EXPECTED_TOTAL", len(pares))
    monkeypatch.setattr(nli_data, "EXPECTED_PRINCIPAL", len(pares))
    monkeypatch.setattr(nli_data, "cell_mismatches", Mock(return_value=[]))
    filas = [
        {"id": par.id, "y": "supported", "v": "supported", "v3": "supported", "v5": "supported"}
        for par in pares
    ]
    for index in range(20):
        filas[index] = {
            **filas[index],
            "y": "unsupported",
            "v": "unsupported",
            "v3": "unsupported",
            "v5": "unsupported",
        }
    for index in range(20, 40):
        filas[index] = {
            **filas[index],
            "y": "contradicted",
            "v": "contradicted",
            "v3": "contradicted",
            "v5": "contradicted",
        }
    carga: dict[str, Any] = {
        "rows": filas,
        "model": "candidato/modelo",
        "revision": "rev-falsa",
        "thresholds": [0.9, 0.5, 0.75, 0.15],
        "device": "cpu",
    }
    estado, _motivo, resumen = nli.summarize(pares, carga)
    assert estado == "passed"
    assert resumen["model"] == "candidato/modelo"
    assert resumen["revision"] == "rev-falsa"
    assert set(resumen["halves"]) == {"selection", "confirmation"}
    total = sum(int(mitad["counts"]["principal"]) for mitad in resumen["halves"].values())
    assert total == len(pares)
    for mitad in resumen["halves"].values():
        assert {"false_support", "recall_support"} <= set(mitad["refs"])


def test_contenedor_recibe_modelo_solo_con_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sin variable no viaja nada; la revisión solo viaja con un modelo."""
    llamadas: list[list[str]] = []

    def falso_remote(host: str | None, *args: str, **kwargs: Any) -> str:
        llamadas.append(list(args))
        return ""

    monkeypatch.setattr(skynet, "remote", falso_remote)
    monkeypatch.delenv("RAGMUR_NLI_MODEL", raising=False)
    monkeypatch.delenv("RAGMUR_NLI_REVISION", raising=False)
    nli.start_api("skynet-ts", "run1", "red1")
    assert "NLI_MODEL" not in " ".join(llamadas[-1])
    assert "NLI_DTYPE=float16" in " ".join(llamadas[-1])
    monkeypatch.setenv("RAGMUR_NLI_MODEL", "candidato/modelo")
    nli.start_api("skynet-ts", "run1", "red1")
    assert "NLI_MODEL=candidato/modelo" in " ".join(llamadas[-1])
    assert "NLI_DTYPE" not in " ".join(llamadas[-1])
    assert "NLI_REVISION" not in " ".join(llamadas[-1])
    monkeypatch.setenv("RAGMUR_NLI_REVISION", "rev-falsa")
    nli.start_api("skynet-ts", "run1", "red1")
    assert "NLI_REVISION=rev-falsa" in " ".join(llamadas[-1])
    monkeypatch.delenv("RAGMUR_NLI_MODEL", raising=False)
    nli.start_api("skynet-ts", "run1", "red1")
    assert "NLI_REVISION" not in " ".join(llamadas[-1])


def test_candidato_viaja_al_contenedor_y_descarga_dentro(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """El candidato traduce modelo, revisión y tokenizador al contenedor.

    Un candidato distinto de `base` descarga dentro del contenedor desechable
    (`HF_HUB_OFFLINE=0` con caché en `/tmp/candidates`); el volumen sigue de
    solo lectura.
    """
    llamadas: list[list[str]] = []

    def falso_remote(host: str | None, *args: str, **kwargs: Any) -> str:
        llamadas.append(list(args))
        return ""

    monkeypatch.setattr(skynet, "remote", falso_remote)
    monkeypatch.delenv("RAGMUR_NLI_MODEL", raising=False)
    monkeypatch.delenv("RAGMUR_NLI_REVISION", raising=False)
    monkeypatch.setenv("RAGMUR_NLI_CANDIDATE", "C1")
    nli.start_api("skynet-ts", "run1", "red1")
    texto = " ".join(llamadas[-1])
    assert "NLI_MODEL=joeddav/xlm-roberta-large-xnli" in texto
    assert "NLI_TOKENIZER=FacebookAI/xlm-roberta-large" in texto
    assert "NLI_TOKENIZER_REVISION=c23d21b" in texto
    assert "HF_HUB_OFFLINE=0" in texto
    assert "MODEL_CACHE_DIR=/tmp/candidates" in texto
    assert "NLI_DTYPE" not in texto
    assert ":ro" in texto
    monkeypatch.setenv("RAGMUR_NLI_CANDIDATE", "C4")
    nli.start_api("skynet-ts", "run1", "red1")
    assert "NLI_MODEL=MoritzLaurer/bge-m3-zeroshot-v2.0" in " ".join(llamadas[-1])


def test_base_sigue_desde_la_cache_de_solo_lectura(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sin candidato, la etapa usa la caché del volumen sin red."""
    llamadas: list[list[str]] = []

    def falso_remote(host: str | None, *args: str, **kwargs: Any) -> str:
        llamadas.append(list(args))
        return ""

    monkeypatch.setattr(skynet, "remote", falso_remote)
    monkeypatch.delenv("RAGMUR_NLI_MODEL", raising=False)
    monkeypatch.delenv("RAGMUR_NLI_REVISION", raising=False)
    monkeypatch.delenv("RAGMUR_NLI_CANDIDATE", raising=False)
    nli.start_api("skynet-ts", "run1", "red1")
    texto = " ".join(llamadas[-1])
    assert "HF_HUB_OFFLINE=1" in texto
    assert "MODEL_CACHE_DIR=/app/models/huggingface" in texto
    assert "NLI_MODEL" not in texto
    assert "NLI_CANDIDATE" not in texto


def test_candidato_desconocido_falla_en_el_portatil(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Un `id` fuera del registro ni siquiera toca Skynet."""

    def _prohibido(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("no debe tocar Skynet con un candidato desconocido")

    monkeypatch.setattr(skynet, "remote", _prohibido)
    monkeypatch.setenv("RAGMUR_NLI_CANDIDATE", "C9")
    resultado = nli.run(tmp_path, "skynet-ts", timeout=10.0)
    assert resultado["state"] == "hard_failed"
    assert "desconocido" in resultado["reason"]
    with pytest.raises(ValueError, match="desconocido"):
        nli.start_api("skynet-ts", "run1", "red1")


def _remote_por_marcadores(
    monkeypatch: pytest.MonkeyPatch,
    hecho: bool = False,
    error: str | None = None,
    pid: str | None = None,
    proceso_vivo: bool = True,
) -> None:
    """Simula el contenedor de cálculo con los marcadores dados."""

    def falso_remote(host: str | None, *args: str, **kwargs: Any) -> str:
        cola = list(args[3:])
        if cola == ["test", "-f", nli.NLI_DONE_PATH]:
            if hecho:
                return ""
            raise skynet.SkynetError("sin marcador")
        if cola == ["cat", nli.NLI_ERROR_PATH]:
            if error is not None:
                return error
            raise skynet.SkynetError("sin marcador")
        if cola == ["cat", nli.NLI_PID_PATH]:
            if pid is not None:
                return pid
            raise skynet.SkynetError("sin marcador")
        if len(cola) == 3 and cola[:2] == ["test", "-d"] and cola[2].startswith("/proc/"):
            if proceso_vivo:
                return ""
            raise skynet.SkynetError("sin proceso")
        if cola == ["test", "-f", nli.NLI_OUT_PATH]:
            raise skynet.SkynetError("sin salida")
        if cola == ["docker", "ps", "-q", "--filter", "name=api"]:
            return "id-falso"
        raise AssertionError(f"orden inesperada: {cola}")

    monkeypatch.setattr(skynet, "remote", falso_remote)
    monkeypatch.setattr(nli, "POLL_EVERY_SECONDS", 0)


def test_wait_compute_termina_con_el_marcador(monkeypatch: pytest.MonkeyPatch) -> None:
    """Con el marcador de fin, la espera sale sin error."""
    _remote_por_marcadores(monkeypatch, hecho=True)
    nli.wait_compute("skynet-ts", "api", time.time() + 30.0, lambda mensaje: None)


def test_wait_compute_falla_con_el_marcador_de_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """El marcador de error sale con error sin esperar al plazo."""
    _remote_por_marcadores(monkeypatch, error="OSError: no se pudo descargar")
    with pytest.raises(skynet.SkynetError, match="falló"):
        nli.wait_compute("skynet-ts", "api", time.time() + 30.0, lambda mensaje: None)


def test_wait_compute_falla_si_el_proceso_muere_sin_salida(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Proceso muerto sin salida: error inmediato, no 5.400 s de espera."""
    _remote_por_marcadores(monkeypatch, pid="4242", proceso_vivo=False)
    with pytest.raises(skynet.SkynetError, match="sin dejar salida"):
        nli.wait_compute("skynet-ts", "api", time.time() + 30.0, lambda mensaje: None)


def test_resumen_incluye_candidato_y_costes(monkeypatch: pytest.MonkeyPatch) -> None:
    """`nli.json` publica candidato, tokenizador y segundos de cada fase."""
    pares = [_pair(f"p{i:04d}", "1", f"premisa {i}") for i in range(100)]
    monkeypatch.setattr(nli_data, "EXPECTED_TOTAL", len(pares))
    monkeypatch.setattr(nli_data, "EXPECTED_PRINCIPAL", len(pares))
    monkeypatch.setattr(nli_data, "cell_mismatches", Mock(return_value=[]))
    filas = [
        {"id": par.id, "y": "supported", "v": "supported", "v3": "supported", "v5": "supported"}
        for par in pares
    ]
    for index in range(20):
        filas[index] = {
            **filas[index],
            "y": "unsupported",
            "v": "unsupported",
            "v3": "unsupported",
            "v5": "unsupported",
        }
    for index in range(20, 40):
        filas[index] = {
            **filas[index],
            "y": "contradicted",
            "v": "contradicted",
            "v3": "contradicted",
            "v5": "contradicted",
        }
    carga: dict[str, Any] = {
        "rows": filas,
        "candidate": "C2",
        "model": "MoritzLaurer/mDeBERTa-v3-base-mnli-xnli",
        "revision": "8adb042d524ecd5c26d3e3ba0e3fbcf7e2d0864c",
        "tokenizer": "MoritzLaurer/mDeBERTa-v3-base-mnli-xnli",
        "tokenizer_revision": "8adb042d524ecd5c26d3e3ba0e3fbcf7e2d0864c",
        "label_kind": "three-way",
        "download_s": 41.2,
        "load_s": 6.8,
        "thresholds": [0.9, 0.5, 0.75, 0.15],
        "device": "cuda",
    }
    estado, _motivo, resumen = nli.summarize(pares, carga)
    assert estado == "passed"
    assert resumen["candidate"] == "C2"
    assert resumen["tokenizer"] == "MoritzLaurer/mDeBERTa-v3-base-mnli-xnli"
    assert resumen["label_kind"] == "three-way"
    assert resumen["download_s"] == 41.2
    assert resumen["load_s"] == 6.8


def test_resumen_solo_compara_celdas_con_la_base(monkeypatch: pytest.MonkeyPatch) -> None:
    """Un candidato distinto no falla por celdas distintas de la base; la base sí."""
    pares = [_pair(f"q{i:04d}", f"t{i}", f"premisa {i}") for i in range(100)]
    filas = []
    for index, par in enumerate(pares):
        etiqueta = "supported" if index < 40 else ("unsupported" if index < 70 else "contradicted")
        filas.append(
            {
                "id": par.id,
                "y": etiqueta,
                "v": etiqueta,
                "v3": etiqueta,
                "v5": etiqueta,
            }
        )
    monkeypatch.setattr(nli_data, "EXPECTED_TOTAL", len(pares))
    monkeypatch.setattr(nli_data, "EXPECTED_PRINCIPAL", len(pares))
    base: dict[str, Any] = {"candidate": "base", "model": "m", "revision": "r", "rows": filas}
    estado, motivo, _resumen = nli.summarize(pares, base)
    assert estado == "hard_failed"
    assert "textos" in motivo
    candidato: dict[str, Any] = {
        "candidate": "C2",
        "model": "MoritzLaurer/mDeBERTa-v3-base-mnli-xnli",
        "revision": "8adb042d524ecd5c26d3e3ba0e3fbcf7e2d0864c",
        "rows": filas,
    }
    estado_c2, _motivo_c2, resumen_c2 = nli.summarize(pares, candidato)
    assert estado_c2 == "passed"
    assert resumen_c2["candidate"] == "C2"
    assert {"matrices", "refs", "halves"} <= set(resumen_c2)


def test_etapa_guarda_las_filas_completas(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """La salida del cálculo queda en `nli-rows.json` del directorio."""
    pares = [_pair(f"p{i:04d}", f"t{i % 2}", f"premisa {i}") for i in range(6)]
    carga: dict[str, Any] = {
        "candidate": "base",
        "model": "m",
        "revision": "r",
        "tokenizer": "m",
        "tokenizer_revision": "r",
        "label_kind": "three-way",
        "download_s": 0.0,
        "load_s": 1.0,
        "thresholds": [0.9, 0.5, 0.75, 0.15],
        "device": "cpu",
        "rows": [
            {"id": par.id, "y": "supported", "v": "supported", "v3": "supported", "v5": "supported"}
            for par in pares
        ],
    }
    monkeypatch.setattr(nli, "prepare", Mock(return_value=(pares, tmp_path, ["nota"])))
    monkeypatch.setattr(nli, "run_remote", Mock(return_value=carga))
    monkeypatch.setattr(nli_data, "EXPECTED_TOTAL", len(pares))
    monkeypatch.setattr(nli_data, "EXPECTED_PRINCIPAL", len(pares))
    monkeypatch.setattr(nli_data, "cell_mismatches", Mock(return_value=[]))
    # La puerta de calidad ya la cubren los tests de métricas: aquí solo se
    # comprueba el fichero de filas y el fontanero del candidato.
    monkeypatch.setattr(nli_data, "quality_errors", Mock(return_value=[]))
    monkeypatch.delenv("RAGMUR_NLI_CANDIDATE", raising=False)
    resultado = nli.run(tmp_path, "skynet-ts", timeout=10.0)
    assert resultado["state"] == "passed"
    filas = json.loads((tmp_path / "nli-rows.json").read_text(encoding="utf-8"))
    assert len(filas["rows"]) == 6
    assert filas["candidate"] == "base"
    assert (tmp_path / "nli.json").is_file()


def _prepared_compute(tmp_path: Path, count: int = 6) -> Path:
    """Escribe un preparado mínimo con temas únicos.

    `distractors` exige 4 textos con tema distinto y premisa distinta: con
    temas repetidos el bucle no terminaría nunca.
    """
    pares = [
        {
            "id": f"c{i:04d}",
            "premise": f"premisa {i} con texto",
            "hypothesis": f"hipótesis {i}",
            "label": "supported",
            "topic": str(i),
            "anno": "Generate",
        }
        for i in range(count)
    ]
    prepared = tmp_path / "nli.json"
    prepared.write_text(json.dumps(pares), encoding="utf-8")
    return prepared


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


def test_calculo_escribe_salida_y_marcadores(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """El cálculo publica candidato, costes y filas, y marca el final."""
    from eval.phase1 import nli_compute

    _compute_env(monkeypatch)
    prepared = _prepared_compute(tmp_path)
    out = tmp_path / "salida" / "nli-out.json"
    assert (
        nli_compute.main(
            ["--prepared", str(prepared), "--out", str(out), "--log", str(tmp_path / "run.log")]
        )
        == 0
    )
    carga = json.loads(out.read_text(encoding="utf-8"))
    assert len(carga["rows"]) == 6
    assert carga["candidate"] == "base"
    assert carga["tokenizer"] == carga["model"]
    assert carga["download_s"] == 0.0
    assert carga["load_s"] >= 0.0
    assert carga["label_kind"] == "three-way"
    assert (out.parent / "nli-done").is_file()
    assert not (out.parent / "nli-error").exists()
    assert (out.parent / "nli-pid").is_file()


def test_calculo_fallido_escribe_el_marcador_de_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Si la carga falla, sale con 1 y deja el motivo en `nli-error`."""
    from eval.phase1 import nli_compute

    _compute_env(monkeypatch)
    monkeypatch.setattr(
        "ragmur.verification.nli.load_verifier",
        Mock(side_effect=RuntimeError("boom de prueba")),
    )
    prepared = _prepared_compute(tmp_path)
    out = tmp_path / "salida" / "nli-out.json"
    assert nli_compute.main(["--prepared", str(prepared), "--out", str(out)]) == 1
    assert "boom de prueba" in (out.parent / "nli-error").read_text(encoding="utf-8")
    assert not (out.parent / "nli-done").exists()
    assert not out.exists()


def test_calculo_descarga_pesos_y_tokenizador_con_red(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Con red, los pesos y el tokenizador se descargan antes de cargar."""
    import huggingface_hub

    from eval.phase1 import nli_compute

    _compute_env(monkeypatch, offline="0")
    monkeypatch.setenv("NLI_TOKENIZER", "FacebookAI/xlm-roberta-large")
    monkeypatch.setenv("NLI_TOKENIZER_REVISION", "c23d21b")
    descarga = Mock()
    monkeypatch.setattr(huggingface_hub, "snapshot_download", descarga)
    prepared = _prepared_compute(tmp_path)
    out = tmp_path / "salida" / "nli-out.json"
    assert nli_compute.main(["--prepared", str(prepared), "--out", str(out)]) == 0
    assert descarga.call_count == 2
    modelos = [llamada.kwargs["repo_id"] for llamada in descarga.call_args_list]
    assert "FacebookAI/xlm-roberta-large" in modelos
    carga = json.loads(out.read_text(encoding="utf-8"))
    assert carga["tokenizer"] == "FacebookAI/xlm-roberta-large"
    assert carga["download_s"] >= 0.0
