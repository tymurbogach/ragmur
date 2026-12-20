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
