# Ciclo N: un modelo propio que dice si un fragmento contesta (2026-12-20)

## Por qué

§3.92 cerró las señales baratas: ni la forma de las notas, ni el lector, ni su combinación avisan mejor que el corte de 0,75. El siguiente paso era entrenar un modelo propio. Tymur lo aprobó el 2026-12-20: «adelante con entrenar el modelo propio».

## Qué se entrena

- **Base:** `BAAI/bge-reranker-v2-m3`, revisión `953dc6f`, el mismo reordenador de producción. Se entrena una copia aparte.
- **Qué no cambia:** el reordenador de producción y los 5 fragmentos que elige. El modelo nuevo solo puntúa esos 5, y su mejor nota sustituye a la del reordenador en el aviso de trampas.
- **Pérdida:** entropía cruzada binaria (la medida de error de un sí o no) sobre la etiqueta humana de cada pasaje: contesta o no contesta.

**Hipótesis y expectativa.** El reordenador ya vio MIRACL al entrenarse: está en `bge-m3-data`, sus datos de entrenamiento, en 16 idiomas. Pero lo aprendió comparando pasajes de una misma pregunta. Un corte fijo necesita otra cosa: que una nota signifique lo mismo en cualquier pregunta. Este ciclo prueba esa calibración. Se espera una mejora pequeña.

**Receta fija, sin barrido:**

| Parámetro | Valor |
|---|---|
| Épocas | 2 |
| Tasa de aprendizaje | 1e-5, calentamiento del 10 % y bajada lineal |
| Optimizador | AdamW, decaimiento 0,01 |
| Lote | 16 pares |
| Longitud máxima | 512 tokens |
| Semilla | 13 |
| Vocabulario | Congelado: conserva los otros idiomas y ahorra memoria |
| Precisión | bfloat16 al entrenar; float32 al puntuar, como producción |

**Época elegida:** la de mayor área bajo la curva ROC en los pares de validación. Es la probabilidad de que un pasaje relevante puntúe más que uno no relevante. Se elige dentro del contenedor, antes de puntuar ningún caso.

Código: `training/answerable_model.py`, autónomo, y `eval/phase1/answerable.py`.

## Datos

Las preguntas de MIRACL-es `train` se reparten en tres partes por su huella SHA-256 con sal (`ciclo-n:`). La sal hace el reparto independiente de `kind_of`, que usa la huella sin sal para decidir trampa o contestable. Las 4 preguntas que también están en NoMIRACL-es quedan fuera. El reparto está en `split.json`.

| Parte | Preguntas | Para qué |
|---|---:|---|
| Entrenamiento | 1.091 | 8.249 pares (3.763 relevantes) |
| Validación | 339 | 2.587 pares para elegir época; 277 casos para la puerta previa (130 trampas) |
| Examen | 728 | 567 casos: 293 trampas y 274 contestables |

- **Pares:** pregunta y texto del pasaje (título y cuerpo, como al indexar) con su etiqueta humana. Solo entran los pasajes que el troceador real (800 caracteres, 120 de solape) deja en un trozo. Así el texto es el que verá el modelo en producción y la etiqueta es limpia. Los pasajes largos se quitan con las dos etiquetas, para que «sin título» no sea un atajo hacia «no contesta». Quedan 8.249 de 10.859 pares.
- **Lo que nunca entra:** MIRACL `dev`, de donde sale NoMIRACL.
- **Corrección tras entrenar:** este plan decía «0 pasajes comunes con NoMIRACL-es». Era un fallo al leer el `docid`. Son 358 de 8.161 pasajes de entrenamiento, juzgados allí para otras preguntas; 60 salen entre los fragmentos de `dev`.
- **Casos de validación y de examen:** los del ciclo E (`ranked.json`), ya troceados y reordenados. No hace falta otra pasada en Skynet.
- **El examen se lee por segunda vez como población:** el ciclo E lo leyó entero para el corte y la combinación. Para este modelo es la primera lectura.

Límite: solo español. El inglés sería un segundo paso con MIRACL-en `train`, que nadie ha leído (el corpus inglés ocupa unos 5 GB).

## Licencias

| Pieza | Licencia | Uso |
|---|---|---|
| MIRACL, preguntas y juicios | Apache 2.0 (ficha de `miracl/miracl`) | Entrenar y medir |
| Pasajes de MIRACL | Texto de Wikipedia, CC BY-SA | Entrenar; el texto no entra en Git |
| `BAAI/bge-reranker-v2-m3` | Apache 2.0 | Base del ajuste |

Los pesos entrenados no entran en Git ni se publican.

## Puertas, en orden; se para en la primera que falle

1. **Validación, antes del examen.** Con la misma falsa alarma que el corte de hoy, el modelo avisa de 5 puntos más de trampas o más. Debe cumplirse en los 277 casos de validación y en NoMIRACL-es `dev`. Si falla, el examen no se abre.
2. **Listón congelado.** Se fija en NoMIRACL-es `dev`, con la falsa alarma del corte de hoy, como en el ciclo E. Va en un commit antes del examen.
3. **Examen, lectura única,** con las dos puertas del ciclo E:
   - Misma falsa alarma que el corte: +5 puntos de trampas avisadas o más, McNemar p < 0,05.
   - Listón congelado: +5 puntos de trampas o más (p < 0,05) y falsas alarmas +2 puntos como mucho.
4. **Otra familia, sin daño.** En MLQA-es (`sel` y `trap`), con el listón congelado, las falsas alarmas suben 2 puntos como mucho. MLQA ya se leyó; aquí solo comprueba que el listón se traslada a documentos de otra forma.

Se informa sin puerta: NoMIRACL-es `test`, ya leído seis veces.

## Tareas

| Id | Tarea | Dónde |
|---|---|---|
| N0 | Plan, reparto, código y pruebas en un commit | Portátil |
| N1 | Entrenar, elegir época y puntuar | Skynet, producción parada unos 15 minutos |
| N2 | Puerta de validación y listón congelado, en un commit | Portátil |
| N3 | Examen, lectura única | Portátil |
| N4 | Si pasa: inglés con MIRACL-en `train`, con plan propio | Portátil y Skynet |
| N5 | Si pasa: llevarlo a producción (diseño abajo) | Skynet |

**Parada de producción en N1.** El ajuste completo de un modelo de 568 millones de parámetros no cabe junto a producción: producción ocupa 7,7 GB de 16. Se paran `answer`, `api` y `ollama`; base de datos, Qdrant y la interfaz siguen. Una trampa del guion los vuelve a arrancar pase lo que pase. Antes se comprueba que no hay ningún juego en marcha.

**Prueba previa.** El guion entero corrió en el portátil con 32 pares. Las notas del modelo base coinciden con las de producción (diferencia máxima 0,000015).

## Producción, solo si pasa: diseño, no se ejecuta en este ciclo

- `core` carga el modelo como una carpeta local con su huella SHA-256, igual que `nli_model`. Puntúa los fragmentos que devuelve `/v1/search` y añade a cada uno una nota `answerable`. Es un campo nuevo del contrato: se anota en `ARCHITECTURE.md` y se repite Z01.
- `answer` usa la mejor nota `answerable` con el listón congelado de su idioma. Sin ese campo, sigue con el corte de hoy.
- Memoria de GPU: unos 2,3 GB más en float32, junto a Ollama. Se mide antes.
- Antes de desplegar: releer el panel de cuatro redactores con el aviso nuevo y pasar la puerta de B7 (los antiguos D2 y D3). Etiqueta de vuelta atrás, copia del `.env` y prueba de humo.

**Al terminar, pase o no, se para.**

## Resultado (2026-12-20): la puerta de validación no pasa y el examen no se abre

`fit.json`. El examen (728 preguntas, 567 casos) sigue sin leer para este modelo.

**Entrenamiento (N1).** 8.249 pares, 2 épocas en 2,8 minutos. Producción estuvo parada de 20:27 a 20:36 y volvió a arrancar sana. Las notas del modelo base en Skynet coinciden con las de producción (diferencia máxima 0,000006).

| Modelo | Área bajo la curva en 2.587 pares de validación |
|---|---:|
| Reordenador de hoy | 0,804 |
| Época 1 (elegida) | 0,855 |
| Época 2 | 0,850 |

**Puerta de validación (N2),** con la misma falsa alarma que el corte de 0,75:

| Conjunto | Trampas | Falsa alarma | Corte | Modelo nuevo | A favor / en contra | p | Puerta (+5) |
|---|---:|---:|---:|---:|---|---:|---|
| Validación de MIRACL-es `train` | 130 | 7,5 % | 30,0 % | 28,5 % | 15 / 17 | 0,86 | No |
| NoMIRACL-es `dev` | 245 | 7,7 % | 51,8 % | 60,0 % | 39 / 19 | 0,01 | Sí |

La puerta pedía los dos. No pasa, y el ciclo se para como decía el plan. El listón calculado en `dev` (0,408) queda anotado, sin uso.

**Lo que enseña:**

1. El ajuste sí aprende el juicio humano por pasaje: el área sube 5 puntos.
2. La parte de validación sale de la misma población que el entrenamiento, y aun así el aviso no mejora allí. Con 130 trampas (15 a favor, 17 en contra), esto es «sin prueba de mejora», no «prueba de que no mejora».
3. Las dos poblaciones se construyen distinto. En NoMIRACL, la trampa es una pregunta sin ningún pasaje relevante entre los juzgados. En el ciclo E, es una pregunta contestable a la que se le quitaron los pasajes relevantes. En las dos, los pasajes que quedan se recuperaron por su tema y una persona los juzgó no relevantes. Qué diferencia explica el resultado distinto es una hipótesis sin probar.
4. Los pasajes comunes no explican la ganancia en `dev`. Sin los 48 casos que llevan alguno, sigue en +7,7 puntos (53,6 % a 61,3 %, p = 0,02).
5. La ganancia en `dev` es una pista, no un resultado.

**Guardado fuera de Git:** el modelo elegido (SHA-256 de `model.safetensors`: `f1abfcf03b659db9203a36ada6707623f416d3c9fe638b6d1be1666f8cc97c1d`) se borró el 2026-12-21. Se reproduce con `training/answerable_model.py`, la receta y la semilla. Quedan sus notas por caso en `eval/.datasets/answerable/out/`.

## Confirmación en NoMIRACL-es `test` (decidida por Tymur el 2026-12-21, escrita antes de leer)

La puerta de validación falló, y el plan decía parar. Tymur decidió mirar la pista de `dev` en otro conjunto del mismo tipo. Este apartado fija la regla antes de leer nada.

**Qué se lee:** NoMIRACL-es `test`, todos los casos utilizables. Las notas se calcularon en N1 y nadie las ha mirado. Ese conjunto ya se leyó seis veces con otras señales; con este modelo es la primera vez. El examen de MIRACL-es `train` sigue cerrado.

**Listón:** el congelado en `fit.json` (0,408, NoMIRACL-es `dev`, commit `cbdbeef`). No se cambia nada del modelo.

**Puertas, las mismas que tenía el examen:**

1. Misma falsa alarma que el corte: +5 puntos de trampas avisadas o más, McNemar p < 0,05.
2. Listón congelado: +5 puntos de trampas o más (p < 0,05) y falsas alarmas +2 puntos como mucho.
3. MLQA-es (`sel` y `trap`), con el listón congelado: falsas alarmas +2 puntos como mucho.

**Después:**

- **Si pasa:** queda confirmado que el modelo avisa mejor en trampas como las de NoMIRACL. No cambia el fallo en las del ciclo E. Llevarlo a producción sigue pidiendo la decisión de Tymur, el paso de inglés, el cambio de contrato, Z01, el panel y la puerta de B7.
- **Si falla:** la línea del modelo propio se cierra y se propone borrar el modelo de Skynet. Se puede reproducir: la semilla y la receta están fijadas.

Comando: `python -m eval.phase1.answerable confirm`, que escribe `confirm.json`.

### Resultado de la confirmación (2026-12-21, lectura única): pasa las tres puertas, pero en MLQA avisa peor

`confirm.json`. 311 trampas y 1.490 buenas.

| Puerta | Corte de hoy | Modelo nuevo | A favor / en contra | p | Pasa |
|---|---:|---:|---|---:|---|
| Misma falsa alarma (6,9 %): trampas avisadas | 54,0 % | 62,7 % | 50 / 23 | 0,002 | Sí |
| Listón congelado: trampas avisadas | 54,0 % | 59,8 % | 44 / 26 | 0,04 | Sí |
| Listón congelado: falsas alarmas | 6,9 % | 6,1 % | | | Sí |
| MLQA-es, listón congelado: falsas alarmas | 21,9 % | 15,7 % | | | Sí |

**Sin puerta, calculado después de leer:**

| MLQA-es | Corte de hoy | Modelo nuevo | A favor / en contra | p |
|---|---:|---:|---|---:|
| Listón congelado: trampas avisadas | 74,6 % | 59,7 % | 18 / 122 | < 0,001 en contra |
| Misma falsa alarma (21,9 %): trampas avisadas | 74,6 % | 69,6 % | 38 / 73 | 0,001 en contra |

**Lectura:**

1. Se confirma la pista: en trampas como las de NoMIRACL, el modelo avisa de 9 puntos más con la misma falsa alarma.
2. La puerta de MLQA solo miraba las falsas alarmas. Debía mirar también las trampas, y ese hueco es un fallo del plan. En MLQA, el modelo avisa de menos trampas incluso con la misma falsa alarma.
3. Patrón observado, por cómo se construye cada trampa. Gana donde la trampa no tiene ningún pasaje relevante entre los juzgados (NoMIRACL `dev` y `test`). No gana, o pierde, donde la trampa se hizo quitando el pasaje que contesta (validación del ciclo E y MLQA). No es la familia de datos: la validación del ciclo E sale de MIRACL-es `train`, como el entrenamiento, y allí tampoco gana. La causa es una hipótesis sin probar.

**Recomendación, no decisión:** no llevarlo a producción. Con la misma falsa alarma avisa de 5 puntos menos de trampas en MLQA-es (38 a favor, 73 en contra, p = 0,001); esa cifra se calculó después de leer. Argumento, no medida: MLQA, artículos largos cortados en trozos, puede parecerse más a los documentos de un usuario que los pasajes sueltos de NoMIRACL. Según la regla de `8fa00da`, decide Tymur; además, un modelo nuevo en un servicio pide su acuerdo (reglas 9 y 10). El modelo se queda en Skynet hasta que conteste. El corte de 0,75 sigue siendo el aviso.

**Decisión de Tymur (2026-12-21):** no va a producción; Ragmur es un RAG para él y aún no sabe para qué lo usará. El modelo se borró.
