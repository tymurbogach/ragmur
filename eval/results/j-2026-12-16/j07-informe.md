# Ciclo J: ¿sirve que el LLM reescriba las preguntas? (2026-12-16)

## La respuesta corta

No lo bastante. Ayuda en unas preguntas y estropea otras, y en limpio gana poco más de 1 punto. No se ha construido ni se ha cambiado nada en Ragmur.

## La idea

Alguien busca «por qué tengo ruido en la cabeza» y el documento habla de «acúfenos». La idea era que, cuando el buscador flojea, el LLM escriba la pregunta de otras tres formas, se busque otra vez y se junten los resultados. A eso lo llamábamos el router.

## Cómo se midió

- 750 búsquedas reales de Google en español (conjunto MessIRve). Para cada una se sabe qué párrafo de Wikipedia la contesta.
- Un índice de 300.000 párrafos, con los modelos de Ragmur, en la gráfica de Skynet (RTX 5080).
- «Acierta» significa que entre los 5 fragmentos que se le pasan al LLM hay alguno del artículo correcto.
- Antes de medir se fijó la regla: **para construirlo tenía que poder ganar al menos 3 puntos**, incluso suponiendo un detector perfecto que solo reescribiera cuando el buscador falla.

## Qué salió

El buscador de hoy acierta **704 de 750 (93,9 %)**. Quedan 46 fallos que arreglar.

| Qué se probó | Fallos que arregla | Aciertos que rompe | En limpio |
|---|---:|---:|---:|
| Modelo 4b, mezclando todo por igual | 16 | 12 | +0,5 puntos |
| Modelo 4b, dando más peso a la pregunta original | 14 | 8 | +0,8 |
| Modelo 4b, respetando los 3 primeros resultados | 15 | 7 | +1,1 |
| Modelo 9b, mezclando todo por igual | 16 | 10 | +0,8 |
| Modelo 9b, dando más peso a la pregunta original | 15 | 6 | +1,2 |
| Modelo 9b, respetando los 3 primeros resultados | 15 | 5 | **+1,3** |
| Sin LLM, solo mirando 100 candidatos en vez de 30 | 7 | 3 | +0,5 |

Con un detector perfecto, el máximo sería **+2,1 puntos**. Hacían falta +3. Ahí se paró.

Además, cada reescritura añade alrededor de 1 segundo (hoy buscar tarda 0,2).

## Qué se ha hecho con esto

- **Nada en el servicio.** El código de `answer` está igual que antes del ciclo.
- **El examen final no se ha abierto.** Las 1.500 preguntas reservadas siguen limpias para otra idea.
- El código del experimento queda en `eval/`, por si se quiere repetir.

## Qué significa

Tu buscador ya es bueno para esto. El margen era de 6 puntos y reescribir solo alcanza un tercio. Construirlo habría sido más código, un segundo más de espera y una pieza más que puede fallar, a cambio de acertar una vez más de cada 75.

## Dos pistas para más adelante

Ninguna está demostrada. Se apuntan y no se han ejecutado.

1. **El párrafo exacto.** Hoy el buscador trae el artículo bueno el 94 % de las veces, pero el párrafo exacto solo el 80 %. Con el 9b, reescribir subió eso unos 3 puntos. No era lo que habíamos dicho que íbamos a medir, así que no cuenta como resultado. Se podría comprobar con las 1.500 preguntas de confirmación, que están sin usar.
2. **Darle 10 fragmentos al LLM en vez de 5.** Sin reescribir nada, con 10 el artículo correcto está el 96,4 % de las veces y el párrafo exacto el 86,4 %. Es gratis en la búsqueda. Lo que no sabemos es si el LLM contesta mejor o peor leyendo el doble, y eso es lo que habría que medir.

## Hasta dónde valen estas cifras

- El índice tiene 300.000 párrafos e incluye enteros los artículos correctos. Con toda la Wikipedia acertaría menos. Sirven para comparar con y sin reescritura.
- Cada pregunta tiene marcado un solo párrafo como correcto, aunque otros también puedan contestarla. Por eso la medida principal es por artículo.
- Es Wikipedia. Con tus propios documentos el resultado puede ser otro.
- El prompt se eligió entre dos versiones mirando 100 preguntas que incluían los 46 fallos. Eso favorece al router, y aun así no llegó.

## Detalle técnico

`DECISIONS.md` §3.73, plan en `TASKS.md` «Ciclo J», cifras completas en esta misma carpeta (`base-p1.json`, `score-p1.json`, `rewrite-p1-*.json`, `isolation.json`).
