# Control anti-fuga externo — 2026-12-04 (verde)

Pasada completa del control `eval/external/leak_check.py`: ningún caso ni
pasaje externo coincide con lo sellado. Solo conteos; ningún contenido sellado.

- Commit: `a0d5083`. Máquina: portátil (sin GPU; el control es solo texto y hashes).
- Orden: `uv run python -m eval.external.leak_check` (salida 0, 265 s).
- Revisado: 10.453.913 elementos (70.409 casos y 10.383.504 pasajes).
  - Casos: MIRACL-es dev 648, MLDR-es dev 200 + test 200, UniDoc-Bench 1.600,
    AttributionBench 8.021 (89 filas HAGRID de `test_ood` sin citas, saltadas),
    LLM-AggreFact 59.740.
  - Pasajes: MIRACL-es 10.373.953, MLDR-es 9.551 (streaming, sin cargarlos en memoria).
- Sellados comparados (ids exactos y huellas SHA-256 de texto normalizado):
  - InferES `train.csv` temas 6 y 10 (reserva): 3.684 ids, 1.445 huellas.
  - `eval/eu_nli_test.yaml`: 76 ids, 129 huellas.
  - Quemados (`BURNT_GLOBS` de `eval/check_nli_leak.py`): 10 ficheros.
  - XQuAD `reserve`: 282 casos.
  - InferES `test.csv`: ausente en el portátil (no descargado); se salta con aviso.
- Regla: un texto normalizado de menos de 40 caracteres no cuenta como
  coincidencia (cadenas como «1» o «Charles Darwin» aparecen por azar; sin este
  umbral la primera pasada marcó 4 falsos positivos).
- Puerta (`--fast`, sin corpus): `anti-fuga externa en verde: 70409 casos
  revisados`, salida 0 en ~7 s (presupuesto: menos de 20 s).
