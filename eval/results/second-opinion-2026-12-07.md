# Segunda opinión de un LLM en español (2026-12-07)

## Reglas fijadas antes de medir

**Pregunta:** si `qwen3.5:4b` (el modelo de `answer`) revisa cada frase, ¿se reconocen más frases ciertas sin dar por buenas más falsas?

**Base:** el verificador actual (mDeBERTa, umbral 0,90). Sus veredictos son los de la ejecución `20261207T010533-bf462eb5`.

**LLM:** `qwen3.5:4b` con el texto congelado `eval/phase1/prompts/verify_llm_v1.md`, temperatura 0, semilla 7, razonamiento apagado, tope 1.024 y una petición a la vez.

**Datos:** InferES práctica (3.124 pares, mitades de selección y confirmación) y EU dev (233 pares). Etiquetas humanas. Ningún sellado: los temas 6 y 10 de `train.csv` y `eu_nli_test.yaml` no se abren.

**Políticas:** `llm` (solo el LLM), `either` (apoyo si apoya la base **o** el LLM) y `both` (apoyo solo si apoyan los dos).

**Regla principal:** `either` pasa si en confirmación **y** en EU dev el falso apoyo (FS) es de 5 % o menos y el recall supera al de la base.

`llm` y `both` se informan con la misma regla, pero no sustituyen a la principal. Esta medida no adopta nada.

**Límites declarados antes de medir:**

- EU dev ya se usó en el ciclo V y como puerta en dos reentrenamientos: su resultado pesa menos.
- Las frases las escribió una persona o salen de EU dev. No son respuestas de `4b`, así que no se mide si repite sus propios errores al revisarse.

## Resultado

**No pasa.** Ninguna política cumple la regla con `qwen3.5:4b`. 3.357 de 3.357 pares, 0 errores, 0 respuestas ilegibles, 146 ms de mediana (RTX 5080, Skynet, GPU libre). Cifras completas en `second-opinion-2026-12-07.json`.

FS = frases no apoyadas que se dan por buenas. Recall = frases ciertas que se reconocen.

| Política | Confirmación FS / recall (1.621) | EU dev FS / recall (233) | Pasa |
|---|---|---|---|
| base (hoy) | 4,6 % / 49,7 % | 3,8 % / 47,3 % | referencia |
| `either` (principal) | 9,6 % / 79,9 % | 9,4 % / 98,7 % | no |
| `llm` | 6,9 % / 74,4 % | 6,9 % / 98,7 % | no |
| `both` | 1,9 % / 44,2 % | 1,3 % / 47,3 % | no (baja el recall) |

- El LLM reconoce muchas más frases ciertas, pero también acepta más falsas. En InferES, 98 de sus 130 falsos apoyos son frases que el texto **contradice**.
- `both` reduce el falso apoyo a menos de la mitad y pierde unos 5 puntos de recall en confirmación. Sirve para otro objetivo (ser más estricto), no para el de esta medida.

## Referencia posterior: `gemma4:12b`

Se aplicó el mismo programa a las filas del 2026-11-26. No estaba fijado antes de medir: es solo orientación.

| Política | Confirmación FS / recall | EU dev FS / recall | Cumpliría la regla |
|---|---|---|---|
| `either` | 6,7 % / 77,8 % | 6,9 % / 100 % | no |
| `llm` | 3,6 % / 71,5 % | 3,1 % / 100 % | sí |

Como segunda opinión (`either`), `gemma4:12b` **tampoco pasa**. Solo cumpliría usado en lugar del verificador, que es otro diseño y no estaba fijado. No se ha medido junto a `core` y el modelo que redacta.

## Cómo repetirlo

Por un túnel SSH, `eval.phase1.llm_verify` falla hacia el par 250 y anota los fallos como `unsupported`. Causa probable, sin comprobar: abre una conexión por par y no la cierra. Hay que conectar directo por la red privada y descartar cualquier fichero con filas que tengan `error`. La primera ejecución de este día falló así y se descartó entera.
