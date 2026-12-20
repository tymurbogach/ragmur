# Ciclo D: aviso de trampas que no dependa del redactor (2026-12-20)

## Por qué

El ciclo B (§3.89) dejó claro que el techo está en el aviso de trampas, no en el redactor. `gemma3:12b` acierta más, pero contesta más trampas, y el corte del reordenador no las caza. Un aviso que se calcule antes de redactar sirve igual para cualquier modelo (§3.88).

## Qué se mide

Una nota de «esto no tiene respuesta» hecha solo con lo que `answer` ya recibe de `/v1/search`: las notas del reordenador de los 5 fragmentos y sus textos. No usa ningún LLM, no añade dependencias (regla 9) y no cambia el contrato de `core` (regla 10).

**Rasgos, fijados antes de medir** (no se añaden ni se quitan después):

1. Mejor nota del reordenador.
2. Distancia entre la primera y la segunda nota.
3. Nota media de los fragmentos.
4. Parte de las palabras de la pregunta que aparecen en el primer fragmento.
5. Lo mismo en el fragmento que más palabras comparta.

Palabra de la pregunta: en minúsculas y sin tildes, de 4 letras o más, o un número. Los rasgos se combinan con una regresión logística (una suma con pesos que da una probabilidad), una por idioma, escrita con `numpy`.

**Prohibido como rasgo:** la etiqueta humana de NoMIRACL (`label`) y la respuesta escrita. Solo definen quién es trampa y quién es buena respuesta.

## Ajuste y examen, separados por familia de datos

- **Ajuste:** MLQA (trampas por construcción y preguntas con el párrafo bueno delante): `es:trap`, `es:sel`, `en:trap`, `en:sel`.
- **Listón:** en la familia de ajuste, el que da la misma falsa alarma que el corte de hoy (0,75 en español, 1,75 en inglés). Se congela antes de abrir el examen.
- **Examen:** NoMIRACL, otro corpus con trampas juzgadas por personas. `test` en los dos idiomas (ya mirado en §3.76, §3.82 y B7: es una lectura repetida) y `dev` en inglés.

Así se mide lo que falló en §3.75: si un listón pasa de un corpus a otro.

## Tareas

| Id | Tarea | Puerta | Dónde |
|---|---|---|---|
| D1 | Nota sin redactor: ajustar en MLQA, examinar en NoMIRACL | Abajo | Portátil, minutos |
| D2 | Releer las respuestas guardadas de los 4 redactores con el aviso nuevo | Abajo | Portátil |
| D3 | Repetir la puerta 3 de B7 (`gemma3:12b` frente a `qwen3.5:4b`) con el aviso nuevo | La de B7 | Portátil |
| D4 | Llevar el aviso a `answer`, con pesos en configuración atados a la revisión del reordenador | Tests, `mypy`, humo en Skynet | Skynet |
| D5 | Si D3 pasa: medir la memoria (puerta 5 de B7) y cambiar de redactor | Puerta 5 de B7 | Skynet |
| D6a | Si D1 falla: medir fuera de los servicios un modelo entrenado para decir si un fragmento contesta | Las de D1 | Portátil o Skynet |
| D6b | Si D6a pasa: llevarlo a un servicio | Lo decide Tymur | No se empieza |

D6b añadiría un modelo nuevo a un servicio. Eso pide acuerdo previo (reglas 9 y 10): se propone, no se construye. D6a solo mide en `eval/` y no adopta nada.

## Puertas

**D1, por idioma, en NoMIRACL `test` y con el listón congelado:**

1. Trampas avisadas: +5 puntos o más sobre el corte de hoy, McNemar p < 0,05.
2. Falsas alarmas (buenas respuestas avisadas): como mucho +2 puntos.

Se informa también la curva: trampas avisadas a la misma falsa alarma que el corte, en el propio examen. Un idioma puede pasar solo. Si ninguno pasa, se anota y se para: no se prueban más rasgos sobre estos datos.

**D2, con las respuestas ya guardadas:**

1. Ningún redactor tiene más trampas sin aviso (p < 0,05 en contra).
2. En inglés, `qwen3.5:4b` con su revisión: «aviso nuevo + revisión» frente a «corte + revisión». Las trampas sin aviso no suben y las falsas alarmas suben 2 puntos como mucho.

Si D1 y D2 pasan en un idioma, el aviso nuevo sustituye al corte en ese idioma (D4).

## Resultado de D1 (2026-12-20): no pasa en ningún idioma

`exam.json`, pesos en `model-{es,en}.json`. Ajuste en MLQA: 700 trampas y 1.402 buenas en español, 692 y 1.480 en inglés.

| Examen | Listón congelado: trampas avisadas | Falsas alarmas | A igual falsa alarma: trampas avisadas |
|---|---|---|---|
| NoMIRACL-es `test` (311 / 400) | 54,0 a 58,8 (p = 0,03) | 9,0 a **16,2** | 54,0 a **43,4** (p < 0,001) |
| NoMIRACL-en `test` (342 / 400) | 52,9 a 62,9 (p < 0,001) | 9,2 a **23,2** | 52,9 a **41,5** (p < 0,001) |
| NoMIRACL-en `dev` (270 / 778) | 54,8 a 65,9 (p < 0,001) | 10,2 a **24,9** | 54,8 a **41,9** (p < 0,001) |

Con el listón congelado caza más trampas, pero solo porque avisa mucho más: la puerta 2 falla por 7 a 15 puntos. A la misma falsa alarma, la combinación es **peor** que la mejor nota sola.

**Por qué:** la regresión pesa casi solo las notas del reordenador; las palabras compartidas no aportan. Una nota media alta empuja hacia «trampa». En MLQA eso es cierto, porque las trampas se fabrican quitando el párrafo bueno y quedan varios fragmentos parecidos del mismo artículo. En NoMIRACL no pasa: el ajuste aprendió cómo se construyeron las trampas, no qué es una trampa. Es el mismo fallo de §3.75, ahora con cinco rasgos.

**Decidido:** no se adopta. D2, D3, D4 y D5 no se hacen. Según el plan, no se prueban más rasgos de este tipo sobre estos datos.

## D6a, fijado antes de medir (2026-12-20)

Tras el fallo de D1 se parte D6 en dos: D6a mide en `eval/`, D6b espera a Tymur.

**Modelo, uno solo:** `deepset/xlm-roberta-large-squad2`, revisión `dafe59921a75cdffc06ed3ad6e45c581b22b85cc`, licencia CC-BY-4.0. Es un lector de preguntas (marca dónde está la respuesta dentro de un párrafo) entrenado con SQuAD 2.0, que incluye preguntas sin respuesta: aprende a decir «aquí no está». La base es multilingüe. No vio MLQA ni NoMIRACL al entrenar. Los pesos quedan en la caché de Hugging Face, fuera del repositorio.

**Nota por caso, fija:**

1. Cada fragmento se lee con la pregunta en ventanas de 384 piezas de texto, con solape de 128.
2. Nota del fragmento: la mejor respuesta posible (inicio + fin, de 30 piezas como mucho) menos la nota de «sin respuesta». Si hay varias ventanas, manda la mejor.
3. Nota del caso: la del fragmento que más contesta, de entre los 5.

**Brazo, uno solo:** la nota sustituye al corte del reordenador. Avisa si la nota del caso queda bajo el listón.

**Listón y examen:** como en D1. Listón congelado en MLQA a la misma falsa alarma que el corte de hoy; examen en NoMIRACL `test` (los dos idiomas) y `dev` inglés; mismas puertas y misma curva a igual falsa alarma.

**Orden:** (1) calcular y guardar las notas por fragmento en `eval/.datasets/final/answerability/`; (2) congelar el listón; (3) leer el examen una vez. No se prueba otro modelo sobre NoMIRACL `test`: ya lo han leído §3.76, §3.82, B7 y D1.

**Al terminar, pase o no, se para.** Si pasa, Tymur decide cómo llevarlo a producción: un modelo dentro de `answer` (dependencia de ejecución nueva) o una nota nueva en `/v1/search` de `core` (cambio de contrato, repetir Z01). Si falla, el ciclo D se cierra.

## Resultado de D6a (2026-12-20, lectura única): el lector no pasa

`reader-exam.json`, listón congelado en `reader-fit.json` antes de leer el examen (commit `acab19a`). Notas calculadas en la RTX 5080 de Skynet en `float32` (224 s para 6.775 casos); un caso repetido en el portátil da las mismas cifras.

| Examen | Listón congelado: trampas avisadas | Falsas alarmas | A igual falsa alarma: trampas avisadas |
|---|---|---|---|
| NoMIRACL-es `test` (311 / 400) | 54,0 a 64,6 (p = 0,001) | 9,0 a **22,8** | 54,0 a 47,9 (+40 / −59, p = 0,07) |
| NoMIRACL-en `test` (342 / 400) | 52,9 a 79,2 (p < 0,001) | 9,2 a **35,8** | 52,9 a **40,9** (p < 0,001) |
| NoMIRACL-en `dev` (270 / 778) | 54,8 a 79,3 (p < 0,001) | 10,2 a **41,4** | 54,8 a 48,9 (p = 0,08) |

La puerta 2 falla por 14 a 31 puntos. A la misma falsa alarma, el lector caza menos trampas que la mejor nota del reordenador.

**Dos lecturas:**

1. El listón no viaja entre corpus con ninguna señal. En MLQA el corte de hoy ya avisa en el 22 % (es) y el 40 % (en) de las buenas; en NoMIRACL, en el 9 %. Igualar la falsa alarma en MLQA lleva a un listón demasiado alto en NoMIRACL. Le pasó a D1 y le pasa al lector.
2. El lector y el reordenador fallan en trampas distintas (40 y 59 desacuerdos en español). Combinarlos podría sumar, pero no se puede elegir esa combinación mirando otra vez NoMIRACL `test`. Haría falta un examen nuevo.

**Decidido:** no se adopta. D6b no se plantea. El ciclo D se cierra: la mejor nota del reordenador sigue siendo el aviso de trampas.

**Búsqueda de otro examen de trampas (2026-12-20):** en los conjuntos descargados no hay ninguno con preguntas sin respuesta juzgadas por personas que nadie haya leído. `miracl_hardneg` es de la misma familia que NoMIRACL y `ir_relevance_annot` tiene 100 casos. No se abre un ciclo E.
