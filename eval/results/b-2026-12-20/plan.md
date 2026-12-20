# Ciclo B: Ragmur sólido con cualquier redactor (plan, 2026-12-20)

## Encargo

Tymur, 2026-12-20: «el `gemma4:e4b` que usamos el día de mañana puede ser otro, por lo tanto lo importante no es afinar Ragmur a ese agente sino hacerlo sólido para cualquiera que se ponga en un futuro». Me deja al mando: plan, ejecución y pruebas en Skynet.

## Principio

El LLM que redacta es una pieza cambiable. `PUT /v1/config/llm` ya lo cambia en caliente, y `answer` tiene un modelo de reserva. Por eso:

1. **No entra nada afinado a un modelo concreto.** Ni reentrenar el 4b ni un prompt que solo se midió con un modelo.
2. **Un cambio de la tubería se adopta si no empeora a ningún modelo del panel** (McNemar en la misma sesión) y mejora la media.
3. **Lo que depende del modelo se ata al modelo.** Una calibración solo se aplica al modelo con el que se midió. Con otro modelo, esa parte se apaga y lo dice. Recalibrar es una orden.
4. **Las señales que no usan LLM son la base:** corte del reordenador, verificador NLI de `core` y los 100 candidatos.

Panel de redactores (ya instalados en Skynet): `qwen3.5:4b` (producción), `qwen3.5:9b`, `gemma4:e4b` y `gemma3:12b`. Son dos familias y tres tamaños.

## Corrección al plan anterior

Dije que la fase 1 nunca se había medido con documentos reales. Es falso. Con PDF reales en español (BOE y RAGQuAS, 221 preguntas humanas) el párrafo bueno sale entre los 5 primeros en el 99,6 %. Con UniDoc (inglés, PDF reales) en el 75,3 % (§3.77). Lo que no se ha medido con documentos reales es la respuesta completa de la fase 2.

## Qué depende hoy del modelo (revisión del código)

| # | Dónde | Problema | Arreglo |
|---|---|---|---|
| D1 | `ANSWER_DOUBT_THRESHOLD_EN=0,9294…` | Es una probabilidad cruda de `qwen3.5:4b`. Si se cambia de modelo, el listón sigue y avisa al azar | Atar el listón a su modelo; con otro, la revisión no corre |
| D2 | `probability_of_no` | Solo funciona con modelos `ollama_chat/`. Con otro proveedor, cada petición falla en silencio | Lo mismo que D1, más un aviso único en el registro |
| D3 | `cited_numbers` | Solo lee `[n]`. Un modelo que escribe `[1, 2]` o `[3-4]` pierde todas esas citas (comprobado) | Una sola gramática de cita, la de `MARKER` |
| D4 | Abstención | Solo cuenta el texto exacto `NO_INFO`. El 4b dice «no se menciona» con palabras en el 4,7 % de sus respuestas en español, y salen como respuesta | Variantes de `NO_INFO` y detector de negativas completas |
| D5 | Razonamiento | Un modelo que escribe `<think>…</think>` dentro del texto lo entregaría al usuario | Quitar ese bloque si aparece |
| D6 | `LLM_THINK=false` | Se envía a cualquier modelo. Si un modelo sin razonamiento lo rechaza, todas las peticiones fallan | Lo mide el panel con `gemma3:12b` |

## Tareas

| Id | Tarea | Hecho cuando | GPU |
|---|---|---|---|
| B0 | Este plan, el principio en `DECISIONS.md` y la sección en `TASKS.md` | Commit antes de medir | No |
| B1 | Desplegar los 100 candidatos (G5 pasó) | Etiqueta de vuelta atrás, copia de `.env.answer`, prueba de humo en español e inglés | 5 min |
| B2 | Arreglos D1 a D5 en `answer`, con tests | `ruff`, `mypy` y tests en verde; el detector de D4 nace apagado | No |
| B3 | Examen de homologación: una orden que mide cualquier modelo y guarda su salida cruda | Tests; mismo examen para todos | No |
| B4 | Pasar el panel en Skynet | Los cuatro modelos medidos en la misma sesión | ~5 h |
| B5 | Decidir con las puertas de abajo y desplegar lo que pase | Etiqueta, copia de `.env.answer`, humo | 10 min |
| B6 | Ocho fragmentos en vez de cinco, en todo el panel (opcional) | Puertas de cambio de tubería | ~2 h |

Tareas de Tymur, que no bloquean nada: revisar 100 fallos a mano para saber cuánto falla el corrector, y escribir preguntas sobre documentos propios.

## Examen de homologación (B3)

Mismo examen para cada modelo, con los fragmentos de producción (100 candidatos, 5 fragmentos) y el prompt de producción:

- MLQA `sel`: 1.000 preguntas por idioma, las primeras por huella SHA-256.
- Trampas por construcción: F04 en español (1.265 casos) y su par inglés (1.287).
- NoMIRACL `dev`: español (245 trampas) e inglés, para calibrar la revisión.

Se guarda la salida cruda del modelo. Así, un cambio en cómo se lee la respuesta (B2) se mide sobre el mismo texto, sin volver a generar y sin ruido de GPU.

Medidas, todas por programa:

- **Contrato.** Porcentaje de respuestas con al menos una cita válida, porcentaje con el idioma de la pregunta, bloques de razonamiento filtrados, negativas con palabras y respuestas vacías.
- **Calidad.** Acierto literal y tolerante (G1), y negativas con el párrafo bueno delante.
- **Seguridad.** Trampas contestadas sin aviso: solo el corte del reordenador, y con la revisión calibrada para ese modelo.
- **Coste.** Mediana y percentil 95 del tiempo de redacción.

La calibración de la revisión usa la regla de §3.82 con el corte del reordenador fijo (0,75 en español, 1,75 en inglés). Elige el listón que menos trampas deja sin aviso con un 11,5 % de falsas alarmas como mucho en NoMIRACL `dev`.

## Puertas, escritas antes de medir

**Arreglos de lectura (B2), sobre la salida cruda del panel:**

1. Citas (D3): ninguna respuesta pierde citas. Con cada modelo, el porcentaje con cita válida sube o queda igual.
2. Detector de negativas (D4): se activa si salta en el 0,5 % o menos de las respuestas con acierto literal de cada modelo. Si no, queda apagado y documentado.
3. Ningún arreglo de lectura baja el acierto literal de ningún modelo. La comparación es exacta, sobre el mismo texto.

**Revisión atada al modelo (D1):** con un listón calibrado para cada modelo, las trampas inglesas sin aviso no suben frente a no tener revisión, y la falsa alarma queda en el 13 % o menos en las trampas por construcción.

**Contrato mínimo para que un modelo sea apto como redactor de Ragmur** (informe, no se despliega solo): 95 % o más de respuestas con cita válida, 97 % o más en el idioma de la pregunta y ningún bloque de razonamiento filtrado.

**Ocho fragmentos (B6):** ningún modelo pierde acierto literal (McNemar, p < 0,05 en contra) y la media sube 1 punto o más. Límite del techo, medido sin GPU: el párrafo bueno pasa de 83,2 a 85,0 % (español) y de 87,1 a 89,0 % (inglés).

## No se hace (y por qué)

| Idea | Motivo |
|---|---|
| Reentrenar `qwen3.5:4b` | Ata Ragmur a un modelo |
| `gemma4:e4b` como revisor fijo (G4) | Lo mismo; queda como «cualquier revisor se calibra con B3» |
| Prompt G3a | Solo se midió en serio con un modelo y suelta trampas (§3.86) |
| Examen con BOE `generated` y Open RAGBench | Sus preguntas las hizo un LLM |
| RAGQuAS y BOE de punta a punta | Valen (respuestas humanas, solo evaluación), pero piden otra tubería de ingesta. Queda para después del panel |

## Coste

GPU de Skynet: unas 5 horas para B4 y 2 para B6. Antes de cada tanda se comprueba que nadie está jugando.

## Adenda del 2026-12-20, antes de medir el panel

**Corrección de una puerta mal escrita.** En las trampas inglesas por construcción, el corte del reordenador solo (1,75) ya da un 36,6 % de falsas alarmas (§3.86). La puerta «13 % o menos» no se podía cumplir y no medía la revisión. Queda así: con el listón calibrado para cada modelo, la revisión añade 3 puntos de falsa alarma como mucho sobre el corte solo. Cuánto baja las trampas sin aviso se informa, sin puerta.

**Tamaños fijados por el programa** (`eval/phase1/panel.py`): `es:sel` 1.000, `en:sel` 1.000, `es:trap` 1.275, `en:trap` 1.287 y NoMIRACL-en `dev` 1.048. NoMIRACL-es queda fuera: la revisión en español está apagada (§3.82) y F04 ya mide el aviso. Límite de salida: el de producción, `LLM_MAX_TOKENS='1024'`. Una respuesta que lo agota cuenta como cortada en el contrato. Corrección del mismo día: las primeras tandas de `qwen3.5:4b` salieron con 512; toda respuesta que llegó a 512 se vuelve a generar con 1.024 (el resto no cambia, porque terminó antes).

**Orden en Skynet:** `qwen3.5:4b`, `gemma4:e4b`, `qwen3.5:9b` y `gemma3:12b`. Con cada uno, `LLM_THINK=false` como en producción. Si un modelo rechaza ese ajuste, se anota como fallo de contrato y se repite sin enviarlo.

## Resultado del panel (B4, 2026-12-20) y decisiones

Cuatro modelos en la misma sesión, 5.610 casos cada uno, misma búsqueda y mismo prompt (`panel.json`).

| Modelo | Acierto literal es / en (selección) | Se niega con el párrafo delante, es | Trampas sin aviso es / en | Con cita | Idioma equivocado | Listón inglés calibrado | Mediana |
|---|---|---:|---|---:|---:|---:|---:|
| `qwen3.5:4b` (producción) | 56,3 / 72,5 | 10,2 % | 20,0 / 9,1 % | 99,1 % | 0,25 % | 0,932 | 0,56 s |
| `qwen3.5:9b` | 49,8 / 73,5 | 29,8 % | 10,1 / 8,1 % | 97,9 % | 0 % | 0,936 | 0,52 s |
| `gemma4:e4b` | 57,6 / 70,6 | 11,9 % | 19,1 / 8,4 % | 99,2 % | 2,87 % | 0,993 | 0,27 s |
| `gemma3:12b` | **60,7 / 74,9** | 5,1 % | 21,6 / 9,4 % | 99,1 % | 0,35 % | 0,999 | 0,84 s |

Frente a producción, en las mismas 1.000 preguntas: `gemma3:12b` +4,4 en español (109 / 65, p = 0,001) y +2,4 en inglés (78 / 54, p = 0,045). `qwen3.5:9b` −6,5 en español (p < 0,001). `gemma4:e4b` sin diferencia clara.

**Puertas de B2, todas pasan:**

1. Citas: ninguna respuesta pierde citas. Los dos `gemma` escriben `[1, 2]`: con la lectura anterior perdían todas esas citas (de 4 a 103 respuestas por examen).
2. Detector de negativas: salta en el 0,21 % o menos de las respuestas acertadas de cada modelo. **Se enciende.**
3. Ningún arreglo de lectura cambia el acierto literal de ningún modelo.

**Revisión atada al modelo:** los listones calibrados van de 0,932 a 0,999. Un listón no sirve para otro modelo, como se sospechaba. Con su listón, cada modelo añade de 0,6 a 1,6 puntos de falsa alarma (puerta: 3 como mucho). Baja las trampas sin aviso solo entre 0,2 y 1,2 puntos en este examen.

**Contrato mínimo:** los cuatro son aptos. `gemma4:e4b` queda justo (97,1 % en el idioma de la pregunta).

**Observado:** lo que más cambia entre modelos es cuánto se niegan con la respuesta delante (del 5 % al 30 % en español). La lectura y los avisos de Ragmur se comportan igual con los cuatro.

## Siguiente plan, fijado antes de medir

| Id | Tarea | Hecho cuando | GPU |
|---|---|---|---|
| B5 | Desplegar B2 con `ANSWER_DOUBT_MODEL='ollama_chat/qwen3.5:4b'` y `ANSWER_REFUSAL_DETECTOR='true'` | Etiqueta, copia de `.env.answer`, humo | 10 min |
| B7 | Confirmar `gemma3:12b` como redactor de producción | Puertas de abajo, lectura única | ~2,5 h |
| B6 | Ocho fragmentos con `qwen3.5:4b` y `gemma3:12b` | Puertas de cambio de tubería (arriba) | ~2 h |
| B8 | Desplegar lo que pase, con su listón calibrado | Etiqueta, copia, humo y memoria de GPU | 10 min |

**Puertas de B7** (cambiar de redactor es configuración; esto mide si conviene). Exámenes no usados para elegir este cambio: `reserve` español (853), las 1.500 finales inglesas y NoMIRACL `test` en los dos idiomas. Los dos modelos se generan en la misma sesión con 100 candidatos.

1. Español: acierto literal +1,5 puntos o más, p < 0,05.
2. Inglés: el acierto literal no baja (p < 0,05 en contra).
3. Trampas sin aviso en NoMIRACL `test`: como mucho +2 puntos en cada idioma. En inglés, cada modelo con su listón calibrado.
4. Mediana de redacción: como mucho +1,5 s.
5. Memoria: con el despliegue entero y el 12b cargado, quedan 1,5 GB o más libres de los 16 GB, medido con `nvidia-smi` tras una petición.

Si una falla, producción sigue con `qwen3.5:4b`. El 12b ocupa 8,2 GB frente a 3,3 GB: mientras Ragmur esté encendido deja menos memoria para jugar. Volver atrás es una línea de `.env.answer`.

**Ocho fragmentos (B6):** con los dos modelos, selección (1.000 por idioma) y trampas por construcción. Si un fragmento no cabe en los 12.000 caracteres, se manda sin él, como hace producción.

**Tamaños de B7, fijados antes de medir:** NoMIRACL `test` con todas sus trampas (311 en español, 342 en inglés) y 400 contestables por huella SHA-256, para que la lectura quepa en unas 4 horas de GPU. Las dos lecturas usan la lectura de producción, ya con el detector de negativas.

## Resultado de B7 (2026-12-20, lectura única): `gemma3:12b` no pasa

`confirm-writer.json`. Misma sesión, lectura de producción con el detector de negativas.

| Puerta | Examen | `qwen3.5:4b` | `gemma3:12b` | A favor / en contra | p | ¿Pasa? |
|---|---|---:|---:|---|---:|---|
| 1. Español +1,5 | `reserve` (853), literal | 59,8 | 64,4 | 92 / 53 | 0,002 | Sí |
| 2. Inglés no baja | 1.500 finales, literal | 74,0 | 75,1 | 105 / 89 | 0,28 | Sí |
| 3. Trampas sin aviso +2 como mucho | NoMIRACL-es `test` (311) | 23,2 % | 25,4 % | 19 / 12 | 0,28 | **No** (+2,2) |
| 3. Trampas sin aviso +2 como mucho | NoMIRACL-en `test` (342), con su listón | 29,8 % | 34,5 % | 25 / 9 | 0,009 | **No** (+4,7) |
| 4. Mediana +1,5 s | | 0,54 s | 0,82 s | | | Sí |

La puerta 5 (memoria) no se midió: el 12b ya no se despliega. **Producción sigue con `qwen3.5:4b`.**

**Lectura:** es el mismo intercambio que el prompt G3a (§3.86). Un redactor que se niega menos acierta más y contesta también más trampas. Ni el corte del reordenador ni la revisión del propio modelo (listón 0,999) lo compensan. Para aprovechar un redactor mejor hace falta un aviso de trampas que no dependa del redactor.

**Exploración sin puerta (solo datos de selección, sin GPU): avisar con la nota del fragmento citado.** La idea era un aviso que no dependa del redactor: mirar la nota del reordenador del fragmento que el modelo cita, no la del mejor fragmento. Funciona igual con los tres modelos probados. Pero, a la misma tasa de falsas alarmas, deja pasar las mismas trampas que subir el corte actual: unas veces 2 puntos más, otras 2 menos. No es una señal mejor, solo otro punto de la misma curva. No se sigue.

## Resultado de B6 (2026-12-20): ocho fragmentos no pasan

`wide-k8.json`. Mismos casos con 5 y con 8 fragmentos, lectura de producción.

| Modelo | Acierto literal es | Acierto literal en | Trampas sin aviso es / en | Mediana |
|---|---|---|---|---|
| `qwen3.5:4b` | 56,2 a 57,6 (p = 0,22) | 72,3 a 73,7 (p = 0,17) | 20,1 a 20,4 / 9,3 a 9,4 | +0,04 s |
| `gemma3:12b` | 60,7 a 60,2 (p = 0,68) | 74,9 a 74,2 (p = 0,52) | 21,7 a 19,4 / 10,2 a 9,6 | +0,23 s |

El párrafo bueno llega en 20 casos más de 1.000 en cada idioma. Ningún modelo pierde de forma significativa, pero la media sube 0,45 (es) y 0,35 (en), por debajo del punto exigido. **No se adopta**; coincide con §3.74 (10 fragmentos). `ANSWER_TOP_K` sigue en 5.

## Cierre del ciclo B

- B8 no despliega nada nuevo: ni el 12b ni los 8 fragmentos pasaron. Producción queda como en B5.
- Siguiente paso: un aviso de trampas que no dependa del redactor. Plan en `eval/results/d-2026-12-20/plan.md`.
