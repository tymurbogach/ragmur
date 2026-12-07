# Plan de reentrenamiento del verificador en español (opción A)

Escrito el 2026-12-07, antes de entrenar nada. Es un experimento con puerta de decisión: si los números previos no justifican gastar GPU, se para.

## Qué problema se quiere arreglar

El examen final (U03, 2026-12-06) dio, con el modelo actual (`MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7`, umbral 0,90):

| Conjunto | Acepta algo falso | Acepta verdades |
|---|---|---|
| InferES test (frases cortas, 180 pares) | 3,3 % | **31,7 %** (objetivo 50 %) |
| EU test (documentos reales, 70 pares) | 2,2 % | 76 % |

El modelo es seguro pero prudente con frases cortas en español.

## Lo que ya se sabe (y limita lo que se puede esperar)

1. **El modelo base ya vio mucho español.** Su ficha dice que se entrenó con `multilingual-NLI-26lang-2mil7` (2,7 millones de pares traducidos, con español), XNLI, MNLI, ANLI, FEVER, LingNLI y WANLI. Entrenarlo otra vez con `xnli_es` o `esxnli` aporta poco: casi todo eso ya lo vio. La receta del ciclo vigilante (`eval/results/vigilante-2026-11-26.md`) usaba esos datos y queda **descartada** por este motivo.
2. **Lo único nuevo y del mismo tipo que el examen que falló** son las frases de InferES, escritas en español nativo por anotadores humanos. Los temas 1 a 5 de `train.csv` ya son la práctica del proyecto.
3. **Umbrales y rasgos baratos ya se probaron** (§3.35 de `DECISIONS.md`): ninguno separa los falsos apoyos de los apoyos correctos. No queda margen sin cambiar el modelo.
4. **La medida que más importa para el producto** es la de documentos reales (EU, fragmentos de 800 caracteres), donde el recall ya es 0,76. InferES son frases sueltas. Mejorar InferES sin mover EU no mejora el servicio.

## Licencias (anotadas antes de entrenar)

| Dato | Licencia | Uso |
|---|---|---|
| InferES (`venelin/inferes`) | CC BY 4.0 | Sí: entrenar y medir |
| XNLI-es | CC BY-NC 4.0 (no comercial) | **No**: contaminaría el modelo para uso comercial |
| esXNLI | Sin aclarar en su README | **No** hasta confirmarla |
| nli-es | Confusa (BY-SA o BY-NC-SA) | **No** |
| Modelo base | MIT | Sí |

Con estos datos, el modelo nuevo solo se entrena con InferES (CC BY 4.0). El modelo resultante conserva la licencia MIT del base.

## Datos: qué entrena, qué mide, qué es el examen

Todo parte de `train.csv` de InferES (`eval.inferes.load_rows`, SHA-256 comprobado), sin las filas `Automated`.

| Parte | Filas | Para qué |
|---|---|---|
| Temas 1 a 5, mitad `selection` del hash de la premisa (`nli_data.half_of`) | 1.571 pares, 378 premisas | **Entrenar** |
| Temas 1 a 5, mitad `confirmation` | 1.553 pares, 401 premisas | Elegir época y parar (validación). Nunca entrena |
| EU dev (233 afirmaciones) | 233 | **No entrena nunca.** Línea de no regresión |
| Temas 6 y 10 de `train.csv` | 1.568 pares, 803 premisas (575 apoyada, 398 neutral, 595 contradicha) | **Examen nuevo, una sola lectura.** Hoy sellado y sin usar |
| `test.csv` temas 6 y 10, `eu_nli_test.yaml` | 180 + 70 | Ya gastados el 2026-12-06. Se informan otra vez sin decidir nada con ellos |

Entre el examen nuevo y lo que entrena no puede haber premisas repetidas: se comprueba por hash del texto normalizado antes de entrenar (`eval.external.leak_check` ya vigila los temas 6 y 10; se amplía para el entrenamiento).

## Qué se prueba (un experimento pequeño primero)

1. **Ajuste fino ligero** (tasa de aprendizaje baja, 2 a 4 épocas, semilla fija) del modelo base con los 1.571 pares de entrenamiento. Se guarda el mejor punto por la validación.
2. Se recalibra el umbral de apoyo del modelo nuevo **solo en `selection`/`confirmation`** con la misma regla de siempre (FS 0,05, suelo de recall 0,50 de la práctica).
3. Hardware: Skynet (RTX 5080). Un experimento así tarda menos de una hora. Si falla, se pierde poco.

## Puerta antes del examen nuevo (se mide en validación, nada sellado)

Se pasa al examen solo si, en `confirmation` y en EU dev, el modelo nuevo cumple **todo** esto:

- Recall de apoyo en `confirmation` sube al menos 8 puntos sobre el modelo actual con el mismo FS (<= 0,05).
- EU dev: FS no sube de 0,05 y el recall no baja más de 3 puntos.
- Las matrices de `verify_e2e` (celdas de `nli_data.EXPECTED_CELLS`) quedan dentro de la tolerancia, o se recalibran con decisión escrita.
- El camino de inglés (MiniCheck) no se toca.

Si no se cumple, el modelo nuevo se descarta y se anota el resultado: el límite del verificador en español queda documentado como definitivo con este modelo.

## Examen nuevo (preinscrito, una lectura)

- Conjunto: temas 6 y 10 de `train.csv`, sin `Automated`, una hipótesis por premisa (misma regla de `eval.inferes.select_rows`).
- Se puntúan **los dos modelos sobre los mismos pares**: el actual y el nuevo.
- Comparación: prueba de McNemar sobre los aciertos de apoyo de cada modelo (más sensible que comparar intervalos de Wilson con n de cientos). Varias hipótesis comparten premisa, así que se confirma además con un remuestreo por premisa (bootstrap de 10.000 vueltas) y se publican las dos. Además FS, recall y recall de contradicción con Wilson 95 %.
- Se adopta el modelo nuevo solo si: McNemar con p < 0,05 a favor, FS <= 0,05 y sin regresión en EU test (segunda lectura informada).
- Si pasa, se adopta con nueva revisión fijada en `NLI_MODEL`/`NLI_REVISION` y Z01 completo antes de desplegar. Si no, se publica el resultado y el modelo actual se queda.

## Notas técnicas de P2

- El punto de control base declara `float16` y `transformers` 5.22 lo carga así, también en el servicio. El entrenamiento fuerza `float32`. En P4 el modelo nuevo se mide por el mismo camino de carga que usa `/verify`, y se anota el tipo de dato con que corre cada modelo.
- La métrica de elección de época usa solo la probabilidad de entailment. La medida con la regla D7 llega en P4.
- Con 7 % de pares neutrales en entrenamiento (108 de 1.571), el modelo casi no aprende a separar neutral de apoyo. Si P3 muestra que sube el falso apoyo, el remedio es ponderar la clase neutral. No se añade antes de verlo.

## Riesgos conocidos

- Con 1.571 pares (378 premisas, la mayoría de la clase contradicha) la ganancia puede ser pequeña o nula. Por eso la puerta mide antes de gastar el examen.
- InferES puede mejorar y EU no: es el riesgo de aprender el estilo del examen. La línea de no regresión en EU lo vigila.
- Un cambio de modelo cambia las celdas esperadas de `verify_e2e`: se recalibran con decisión escrita, nunca en silencio.
- El examen nuevo se gasta con una sola lectura. Cualquier arreglo posterior lo invalida.

## Pasos y estado

| Paso | Estado |
|---|---|
| P1 Preparar los datos (filtros, hash, mitades) y comprobar solapes (`training/prepare.py`, manifiesto en `training/data/manifest.json`) | Hecho 2026-12-07: 0 premisas compartidas entre las tres partes |
| P2 Script de ajuste fino (`training/finetune.py`) y prueba pequeña en CPU | Hecho 2026-12-07: 48 pares, 1 época, CPU, el bucle corre de punta a punta (no es un resultado, solo una prueba de humo) |
| P3 Entrenar en Skynet y medir en `confirmation` y EU dev | Hecho 2026-12-07: mejor época 2; confirmación 54,15 % → 63,05 % recall con FS 4,94 %; EU dev con el umbral de confirmación: FS 9,43 % (supera el máximo), recall 51,35 %. Informe en `eval/results/w-2026-12-07/p3-training.md`. El candidato se descarta tras P4. |
| P4 Puerta: decidir si se abre el examen nuevo | Hecho 2026-12-07: no pasa; el falso apoyo del candidato en EU dev es 9,43 % (máximo 5 %). Se descarta el candidato y no se abre P5. Matrices E2E adicionales no ejecutadas porque ya falló una condición obligatoria. |
| P5 Examen nuevo con McNemar (solo con orden expresa del usuario) | Cerrado 2026-12-07 sin ejecutar: P4 no pasó y no queda candidato que examinar. Los temas 6 y 10 de `train.csv` siguen sin leer |

## Segundo intento: clase neutral ponderada (preinscrito el 2026-12-07, antes de entrenar)

Orden del usuario del 2026-12-07: «dale al segundo intento». Es un solo intento, sin barrido.

**Un solo cambio** respecto a P3: la pérdida pondera cada clase por la inversa de su frecuencia en entrenamiento, `peso = pares / (3 * pares_de_la_clase)`. Con 680 apoyadas, 108 neutrales y 783 contradichas salen 0,770, 4,849 y 0,669. Un *peso de clase* hace que fallar un ejemplo de esa clase cueste más durante el entrenamiento.

**Igual que en P3:** datos, 3 épocas, tasa 1e-5, lote 16, longitud 256, semilla 13, elección de época y umbral solo con `confirmation`, y las mismas condiciones de la puerta. La pérdida de validación sigue sin pesos para poder compararla.

**Aviso:** es la segunda mirada a EU dev como puerta. Si pasa, pesa menos que un primer intento. No habrá un tercer intento que se elija mirando EU dev.

**Parada:** aunque pase la puerta, el examen nuevo (temas 6 y 10) no se abre sin orden expresa del usuario.

**Resultado (2026-12-07): no pasa.** `confirmation` sube de 54,15 % a 64,25 % de recall con falso apoyo 4,94 %. En EU dev el falso apoyo del candidato es 13,21 % (máximo 5 %). Candidato descartado y examen sin abrir. Informe en `eval/results/w-2026-12-07/p3b-training.md`.

