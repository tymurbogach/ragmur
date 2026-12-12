# Q00: fuentes y sellado de los exámenes nuevos (2026-12-12)

Este informe solo da recuentos. No contiene ningún texto ni ninguna fila de examen.
Los recuentos salen de una orden y están también en `q00-fuentes.json`:

```sh
uv run python -m eval.external.leak_check --q-exams --summary eval/results/q-2026-12-12/q00-fuentes.json
```

La orden tarda unos 8 s en el portátil (CPU, sin GPU ni Docker).

## Palabras que usa este informe

- **Examen sellado**: un conjunto que nadie mira hasta el día de puntuar. Así la nota no se infla.
- **Fuga**: un texto del examen que el modelo ya vio al entrenar o al practicar. Con fuga, el modelo «se sabe la respuesta».
- **Huella (hash)**: un número largo que sale de un texto. Dos textos iguales dan la misma huella. Sirve para comparar sin mostrar el texto.
- **Teja (shingle)**: un trozo de 80 letras seguidas de un texto, sin espacios ni signos.
- **Mayoría**: la etiqueta que dieron más de la mitad de los evaluadores.
- **Empate**: dos evaluadores en desacuerdo (uno sí, otro no). No hay mayoría.
- **Mitad A y mitad B**: esXNLI se parte en dos por la huella de cada premisa. A es examen. B queda guardada para el futuro.

## Fuentes

| Conjunto | Fichero (fuera de Git) | SHA-256 | Licencia |
|---|---|---|---|
| mFACE | `~/.local/share/ragmur/external-benchmarks/mface/mface_annotated_data.csv` (159.029.914 bytes) | `23d84ead1d1d651c858413ee9248e79e52d3b9b39e1ad975f0c18f7877b4d715` | CC BY-NC-SA 4.0 (juicios de mFACE y XLSum). Uso no comercial |
| esXNLI | `~/.local/share/ragmur/external-benchmarks/esxnli/esxnli.tsv` (commit `b03a5a4`) | `e5a4ac15738511c8d021f66046234482bf57013b861ae536a86d08bef4ac3ffd` | Sin licencia declarada. Solo evaluación privada; no se redistribuye |

- mFACE se descargó el 2026-12-12 del enlace directo de Google Drive del README de `google-research/mface`. La huella coincide con la medida en la investigación.
- Las dos huellas están en `eval/external/registry.py`. Los cargadores comprueban la huella antes de leer.

## Hechos de la investigación (copiados de `TASKS.md`, Q.1)

- **mFACE-es**: 700 filas (100 artículos de XLSum `test` × 7 sistemas), tres hablantes nativos, pregunta q2 «¿todo el resumen se atribuye al artículo?». 4 artículos están también en SEAHORSE `test` (examen M06): fuera. Quedan 96 artículos y **628 pares puntuables (289 apoyados, 339 no) más 4 empates fuera**. CC BY-NC-SA 4.0. `e2e_nli_score` es salida de un modelo: nunca es etiqueta. Mismo dominio que SEAHORSE (BBC Mundo): es un examen con **filas nuevas, no un dominio nuevo**. La investigación ya vio agregados de etiquetas (media de q2 por sistema, unanimidad): no usan ningún modelo y se anotan aquí.
- **esXNLI**: 2.490 pares escritos de origen en español (830 por clase, 5 géneros), una etiqueta por par. Sin licencia declarada: solo se evalúa.
- **bge-m3-zeroshot-v2.0** (base de B1) se entrenó solo con NLI en inglés y sintéticos: no vio XNLI ni esXNLI. B1 se entrenó con SEAHORSE e InferES (datos de Y1); RAGTruth era del brazo B2.
- **RAGQuAS**: 50 respuestas distintas, sin etiquetas de apoyo y con señales de redacción asistida. Solo da negativos construidos, informativos.
- Antes del plan se vieron por error dos filas de esXNLI. No decide nada.

## mFACE-es

Reglas del cargador (`eval/external/mface.py`):

- Solo filas con `lang == "spanish"`.
- Etiqueta por mayoría de q2: media mayor que 0,5 es apoyada; menor que 0,5, no apoyada; 0,5 exacto es empate y sale.
- Las columnas de modelo o métrica (`e2e_nli_score`, `e2e_nli_logprob`, `rouge*`) no se leen: el lector solo convierte una lista cerrada de columnas.
- Duplicados (mismo artículo y mismo resumen) se unen en un par. El CSV no dice cuántos evaluadores tuvo cada fila, así que no se suman respuestas sueltas. Si las filas unidas dan la misma mayoría, el par se queda. Si discrepan, sale como conflicto.
- Grupo = artículo (`doc_id`). Se guardan los sistemas y si la etiqueta es unánime.

| Etapa | Apoyada | No apoyada | Empate | Conflicto | Total |
|---|---|---|---|---|---|
| Filas en español | 334 | 362 | 4 | — | 700 |
| Pares tras unir duplicados (43 filas unidas) | 297 | 356 | 4 | 0 | 657 |
| Sin empates ni conflictos | 297 | 356 | — | — | 653 |
| Sin los 4 artículos de SEAHORSE `test` | 289 | 339 | — | — | 628 |
| Tras la pasada anti-fuga 1 | 289 | 337 | — | — | **626** |

- Artículos: 100 en total, 4 fuera por SEAHORSE `test`, 96 en el examen.
- Pares con etiqueta unánime en el examen final: 278 (133 apoyados, 145 no).
- **Comprobación de SEAHORSE `test`**: se cruzaron los 100 artículos de mFACE-es con los 326 artículos XLSum de SEAHORSE `test` (326 de 326 encontrados). Coinciden por texto exactamente 4 artículos, los mismos 4 de la lista fija. Ninguno más.

## esXNLI-es

Reglas del cargador (`eval/external/esxnli.py`):

- Solo filas con `language == "es"`.
- `entailment` es apoyada. `neutral` y `contradiction` son no apoyada. Se guarda la clase original y el género.
- Grupo = `promptID` (la premisa). Mitad por SHA-256 de `ragmur-q-2026-12-12:esxnli:` + `promptID`, con `eval.phase1.nli_data.half_of`. Las tres hipótesis de una premisa van siempre a la misma mitad.
- Solo la mitad A tiene lector de examen. El lector de la mitad B falla salvo con `allow_reserve=True`, y nada del ciclo Q lo llama.

| Mitad | Premisas | entailment | neutral | contradiction | Apoyada | No apoyada | Total |
|---|---|---|---|---|---|---|---|
| A (examen) | 403 | 403 | 403 | 403 | 403 | 806 | 1.209 |
| B (reserva sellada) | 427 | 427 | 427 | 427 | 427 | 854 | 1.281 |
| A tras la pasada anti-fuga 1 | 403 | 403 | 403 | 402 | 403 | 805 | **1.208** |

Géneros de la mitad A antes del filtro: celebrity 252, consumer 243, economy 255, literature 237, newspaper 222.
Géneros de la mitad B: celebrity 246, consumer 255, economy 243, literature 261, newspaper 276.

## Pasada anti-fuga 1

Qué se compara:

- **Lado del examen**: artículos y resúmenes de mFACE-es (los 628 pares), y premisas e hipótesis de la mitad A de esXNLI-es. La mitad B no se lee.
- **Lo que vio B1 al entrenar**: `training/.data/m/train.jsonl`, la copia del `train.jsonl` de Y. Antes de leerlo se comprueba su huella de ids con `training/data/manifest_y.json`. B1 usa sus filas `seahorse` (SEAHORSE `train`) e `inferes` (InferES, mitad de entrenamiento). Se revisan también las filas `ragtruth` (eran del brazo B2): es más prudente y cuesta poco.
- **Rellenos**: cada relleno es el inicio (200 palabras) de una premisa del mismo fichero. Al revisar las premisas enteras, los rellenos quedan revisados.
- **Práctica del ciclo M**: SEAHORSE `validation`, InferES `confirmation` y MEMERAG-es (`dev_seahorse`, `dev_inferes` y `exam_memerag_es`), con su huella comprobada contra `training/data/manifest_m.json`.

Método:

- Textos de 80 letras o más: tejas de 80 letras con el paso de `training.prepare_y.shared_sources` (unas nueve por texto). Hay coincidencia si aparecen al menos 3 tejas, o todas si el texto tiene menos de 3.
- Textos de menos de 80 letras: huella exacta de las letras contra cada texto y cada frase de lo visto.
- Una coincidencia quita la fila del examen y se cuenta por motivo. Si coincide un artículo de mFACE, salen todos sus pares.

Textos revisados (sin repetir): 13.480 de SEAHORSE, 1.813 de InferES y 46.678 de RAGTruth en el entrenamiento; 2.718 de SEAHORSE `validation`, 1.833 de InferES `confirmation` y 1.790 de MEMERAG-es.

| Examen | Pares quitados | Motivos (un par puede tener varios) |
|---|---|---|
| mFACE-es | 2 (los dos no apoyados) | 1 por huella exacta y 1 por tejas, los dos contra SEAHORSE `train`; el par por tejas coincide también con SEAHORSE `validation` |
| esXNLI-es A | 1 (una `contradiction`) | 1 por huella exacta contra SEAHORSE `train` |

- Coincidieron 2 resúmenes de mFACE y 1 hipótesis de esXNLI. Ningún artículo de mFACE y ninguna premisa de esXNLI coincidió.
- La huella exacta de un texto corto puede coincidir por azar con una frase corriente. La regla la quita igual: es la opción prudente.

## Qué queda para Q01 y Q06

- Examen de mFACE-es: **626 pares** (289 apoyados, 337 no) en 96 artículos.
- Examen de esXNLI-es: **1.208 pares** de la mitad A (403 apoyados, 805 no) en 403 premisas.
- Las filas del examen salen de una sola función, `eval.external.leak_check.q_exams`. Los recuentos de este informe y las filas que se puntúen en Q06 salen de ella.
- La pasada anti-fuga 2 (contra los cubos de Wikipedia) es de Q01.

## Resto conocido (revisión de Q00)

Un artículo corto de mFACE comparte un trozo seguido de 170 letras (37 % de su texto) con lo que vio B1. No supera la regla fijada (3 tejas muestreadas), así que sus pares siguen en el examen. Se anota como límite. Los demás artículos comparten menos del 3 %, casi siempre texto fijo de la BBC.
