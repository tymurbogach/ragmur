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

- El punto de control base declara `float16` y `transformers` 5.22 lo cargaba así, también en el servicio. Desde Q02 (2026-12-12) la precisión la fija `NLI_DTYPE` (`float32` por defecto), no el `config.json`. El entrenamiento fuerza `float32`. En P4 el modelo nuevo se mide por el mismo camino de carga que usa `/verify`, y se anota el tipo de dato con que corre cada modelo.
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


## Ciclo X: datos no comerciales (preinscrito el 2026-12-08, antes de entrenar)

Orden del usuario del 2026-12-08: el proyecto es personal y no comercial; usar SEAHORSE, MEMERAG y los demás para mejorar el verificador en español, en modo automático (`DECISIONS.md` §3.57).

### Datos y su papel

| Dato | Qué es | Papel |
|---|---|---|
| SEAHORSE-es `train` | Resúmenes puntuados por personas: «¿sale del artículo?» | Entrena |
| InferES, mitad `selection` | Frases sueltas (1.571 pares) | Entrena |
| Titulares contradictorios (EFE), `consolidated` train | Titular contra noticia | Entrena en dos de los cuatro brazos |
| SEAHORSE-es `validation` | Igual que arriba | Práctica: elige época, brazo y umbral. Su README lo permite |
| InferES, mitad `confirmation` | 1.553 pares | Práctica: lo mismo |
| MEMERAG-es (`data/memerag/es.jsonl`) | Frases de respuestas de una IA, juzgadas por expertos contra los fragmentos | **Examen**. Nunca entrena (sus autores lo piden) |
| EU dev | 233 afirmaciones | Veto de no regresión. Es la tercera mirada: pesa menos |

Fuera: RAGTruth-es (una IA recolocó las etiquetas, y ningún LLM crea etiquetas aquí); ESNLIR, Mu-SHROOM y ESPANLI (forma o tamaño inadecuados). Los temas 6 y 10 de InferES `train.csv` **siguen sellados**: «permiso para todo» no es una orden expresa de abrir ese examen. `eu_nli_test.yaml` no se lee.

El repositorio es público: ningún texto ni peso derivado de estos datos entra en Git.

### Preparación (reglas fijas)

- Cada artículo de SEAHORSE se une por `gem_id` y la unión se comprueba con las filas `model == reference`: su resumen debe ser el resumen de referencia de ese artículo. Una fuente que no pase la comprobación (menos del 98 % de coincidencias) queda fuera entera.
- Se descartan las respuestas vacías y `Unsure`. La carpeta `duplicates/` no se usa.
- Recorte desigual: si el artículo no cabe en 512 *tokens* (trozos de texto que lee el modelo), los «Sí» se descartan (la prueba puede quedar fuera del recorte) y los «No» se conservan (lo que el artículo entero no dice, tampoco lo dice un trozo).
- Como mucho dos «No» por cada «Sí» de SEAHORSE, elegidos por hash.
- Un «No» de SEAHORSE no distingue neutral de contradicción: la *pérdida* (la penalización que guía el entrenamiento) solo castiga que el modelo diga «apoyada».
- Titulares EFE: solo `compatible` y `contradiction`. Los `unrelated` son demasiado fáciles.

### Cuatro brazos (un *brazo* es una receta de entrenamiento)

| Brazo | Datos | Freno |
|---|---|---|
| X1 | SEAHORSE + InferES | Ninguno |
| X2 | SEAHORSE + InferES | Destilación |
| X3 | SEAHORSE + InferES + titulares | Ninguno |
| X4 | SEAHORSE + InferES + titulares | Destilación |

*Destilación*: además de aprender los datos nuevos, el modelo paga por alejarse de lo que contestaba el modelo original. Ataca el fallo de P3 y P3b: volverse permisivo. Peso fijo 1,0.

Común a los cuatro: 3 épocas, tasa 1e-5, lote 16, longitud 512, semilla 13, pesos guardados en `float16` como el modelo actual. No hay más brazos ni barrido de valores.

### Cómo se elige (solo con la práctica)

- Se puntúa por el mismo camino que `/verify`: ventanas, máximos y regla D7.
- Nota de un modelo en un conjunto: *recall* (verdades reconocidas) con el umbral más bajo que deja el falso apoyo en 5 % o menos.
- Nota del modelo: media de SEAHORSE `validation` e InferES `confirmation`. La época y el brazo salen de esa media.
- Para pasar al examen: la media mejora al menos 5 puntos sobre el modelo actual y ningún conjunto baja más de 2.
- Umbral del finalista: en cada conjunto de práctica, el que iguala el falso apoyo del modelo actual a 0,90; se toma el más estricto de los dos.

### Examen (una lectura, un finalista)

- MEMERAG-es: 555 frases (370 apoyadas, 185 no apoyadas; fuera las 8 «difícil de decidir»). Cada fragmento del contexto es una cita; se quitan los marcadores `[n]` como hace `answer`.
- El modelo actual (umbral 0,90) se mide primero, antes de entrenar. Esa cifra no cambia ninguna receta.
- Se adopta solo si: prueba de McNemar (compara acierto a acierto los dos modelos) sobre las frases apoyadas con p < 0,05 a favor; falso apoyo del finalista menor o igual que el del actual; y en EU dev falso apoyo <= máximo(5 %, el del actual).
- Si pasa: `NLI_MODEL` fijado, celdas de `verify_e2e` recalibradas con decisión escrita y Z01 completo antes de desplegar. Si no, se publica el resultado y se queda el modelo actual.
- Como referencia, no para decidir: MEMERAG-en con el verificador en inglés (MiniCheck), mismo protocolo.

### Resultado del ciclo X (2026-12-08): no se adopta

Finalista X1 época 2. En MEMERAG-es el falso apoyo baja de 39,5 % a 30,3 %, pero el recall no sube (53,2 % → 51,6 %, McNemar p = 0,77). Además marca más frases ciertas como contradichas. Informe en `eval/results/x-2026-12-08/x04-exam.md`. MEMERAG-es `data/memerag/es.jsonl` queda gastado como examen.

## Ciclo Y: corregir las contradicciones y añadir datos de RAG (preinscrito el 2026-12-08, antes de entrenar)

Orden del usuario del 2026-12-08: segunda ronda y mejorar todos los resultados del ciclo X (falso apoyo, recall y frases ciertas marcadas como contradichas).

### Qué falló en X y qué se cambia

| Fallo | Cambio |
|---|---|
| Con un «No» de SEAHORSE el modelo podía mover la probabilidad a «contradice» | La pérdida ata el reparto neutral/contradice al del modelo original |
| La práctica tenía un solo fragmento y no vio el fallo | Práctica y examen con cinco fragmentos |
| El modelo nunca vio «este fragmento no tiene que ver» | Pares de relleno etiquetados `neutral` por construcción |
| Ningún dato con forma de respuesta de RAG ni con contradicciones separadas | RAGTruth `train` |

### Datos

| Dato | Papel |
|---|---|
| SEAHORSE-es `train`, InferES `selection` | Entrenan, con las reglas de X |
| RAGTruth `train` (inglés; personas marcan los errores de respuestas de IA; MIT) | Entrena el brazo Y2 |
| SEAHORSE-es `validation` e InferES `confirmation`, con cinco fragmentos | Práctica |
| 15 % de las fuentes de RAGTruth `train`, apartadas por hash | Práctica |
| SEAHORSE-es `test` (nunca puntuado), con cinco fragmentos | **Examen** |
| MEMERAG-es | Veto. Es la segunda mirada y motivó este diseño: prueba más débil |
| EU dev | Veto |
| RAGTruth `test` | Informativo, en inglés |

RAGTruth entra y RAGTruth-es no, porque en el original las etiquetas las puso una persona y en el español las recolocó una IA. Siguen sellados los temas 6 y 10 de InferES `train.csv`; `eu_nli_test.yaml` no se lee.

### Reglas de preparación

- RAGTruth: solo `split == train`, `quality == good`, tareas `QA` y `Summary`. Fuera las 9 fuentes que comparten texto con RAGTruth `test`.
- Frases con el divisor del servicio (`verification.splitter`). Se descartan las de menos de 5 palabras y las que acaban en `:`.
- Etiqueta: la frase que toca un error de tipo *Conflict* es `contradicted`; la que solo toca *Baseless Info* es `neutral`; la que no toca ninguno es `supported`.
- Texto de apoyo: en `QA`, los tres pasajes (juntos al entrenar, separados al puntuar); en `Summary`, la noticia.
- Si no cabe en 512 *tokens*: `supported` y `contradicted` se descartan (la prueba puede quedar fuera); `neutral` se recorta.
- Tope de entrenamiento, elegido por hash: 8.000 `supported`, 4.000 `neutral` y 4.000 `contradicted`. Práctica: 2.000 frases.
- Relleno al entrenar: a la mitad de las filas (por hash) se les añade una copia con un fragmento de otro tema y etiqueta `neutral`. El fragmento son las primeras 200 palabras de otro texto de la misma fuente.
- Cinco fragmentos en práctica y examen: el verdadero más cuatro de relleno de otras filas del mismo conjunto, elegidos por hash. En RAGTruth `QA` se usan sus tres pasajes, sin relleno.
- Fuga: ningún texto de práctica, examen o veto aparece en el entrenamiento.

### Dos brazos y una regla

| Brazo | Qué es |
|---|---|
| Y1 | SEAHORSE + InferES + relleno, con la pérdida corregida |
| Y2 | Y1 + RAGTruth |

Común: 3 épocas, tasa 1e-5, lote 16, longitud 512, semilla 13, `float16`. Sin más brazos ni barridos.

*Pérdida corregida*: para un «No», se castiga decir «apoyada» (como en X) y además alejarse del reparto que el modelo original hacía entre «neutral» y «contradice». Ese reparto se calcula una vez, antes de entrenar.

*Regla R1* (solo informativa): «si un fragmento apoya por encima del umbral, gana el apoyo aunque otro contradiga». Se mide con las mismas puntuaciones. **No se adopta sola**: cambia lo que `/verify` dice cuando las fuentes se contradicen (`DECISIONS.md` §3.36) y esa decisión es del usuario.

### Cómo se elige (solo con la práctica)

- Nota: media del recall con falso apoyo <= 5 % en los tres conjuntos de práctica.
- Umbral de cada punto: el más estricto de los que igualan, en cada conjunto, el falso apoyo del modelo actual a 0,90.
- Pasa al examen si: la media mejora al menos 5 puntos, ningún conjunto baja más de 2, y la suma de frases ciertas marcadas `contradicted` no supera la del modelo actual.
- Entre los que pasan, el de mayor nota.

### Examen (una lectura, un finalista)

Se adopta solo si se cumple todo:

1. SEAHORSE-es `test`: McNemar sobre las frases apoyadas con p < 0,05 a favor.
2. SEAHORSE-es `test`: falso apoyo menor o igual que el actual.
3. SEAHORSE-es `test`: frases ciertas marcadas `contradicted`, igual o menos que el actual.
4. MEMERAG-es: falso apoyo y contradichas ciertas no suben, y el recall no baja más de 2 puntos.
5. EU dev: falso apoyo <= máximo(5 %, el actual).

**Límite que se declara de antemano:** el examen son resúmenes, no respuestas de RAG. Aprobarlo no demuestra por sí solo que el 39,5 % de falso apoyo en respuestas de IA quede resuelto; para eso se publica MEMERAG-es al lado.

Si pasa: el mismo camino que en X (`NLI_MODEL` fijado, celdas de `verify_e2e` recalibradas con decisión escrita y Z01 completo antes de desplegar).

### Incidencia en Y2 (2026-12-08)

El primer entrenamiento de Y2 se cortó a las 2 horas sin acabar la primera época: llenaba la memoria de la GPU (15,9 de 16 GB) y Windows desbordaba a la RAM. Se repite con la misma receta, calculando cada lote de 16 en dos mitades de 8. Y1 se entrenó con el lote de una vez; la diferencia es solo de memoria. Ninguna regla de datos, selección o examen cambia, y no se había mirado ningún resultado de práctica.

### Resultado del ciclo Y (2026-12-08): sin adoptar y examen sin leer

Finalista Y2 época 2. **Desviación:** no se leyó SEAHORSE-es `test`. La práctica predice que la condición 1 falla (con el umbral 0,922: 65 frases solo del finalista contra 240 solo del actual), porque la regla del umbral y la del examen eran incompatibles. MEMERAG-es, EU dev y RAGTruth `test` se puntuaron con el finalista solo como información. Informe en `eval/results/y-2026-12-08/y03-report.md`.

## Ciclo M: cribado de verificadores en español e inglés (preinscrito el 2026-12-10, antes de puntuar)

Plan general en `TASKS.md`, sección «Ciclo M». Aquí van las reglas fijas de M02, escritas antes de puntuar ningún candidato.

### Práctica (decide), por idioma

| Idioma | Conjuntos | Meta de falso apoyo (FS) por conjunto |
|---|---|---|
| es | SEAHORSE `validation` (resúmenes) e InferES `confirmation` (frases), con cinco fragmentos | Resúmenes <= 10 %; frases <= 5 % |
| en | `dev_ragtruth` (respuestas de IA) y 3.000 filas de LLM-AggreFact `dev` sin RAGTruth | <= 10 % en los dos |

Ficheros en `training/.data/m/`, manifiesto `training/data/manifest_m.json`. Sin textos compartidos entre práctica, examen y entrenamiento.

### Exámenes (una lectura, en M06)

| Idioma | Conjuntos | Meta de FS |
|---|---|---|
| es | SEAHORSE-es `test` (2.627, cinco fragmentos) y temas 6 y 10 de InferES `train.csv` con cinco fragmentos (orden expresa del 2026-12-10, D2) | 10 % y 5 % |
| en | MEMERAG-en (387) y RAGTruth `test` sin los ids de `info_ragtruth` (3.981) | 10 % y 10 % |

Vetos en español: MEMERAG-es (FS no sube respecto al actual) y EU dev (FS <= máximo(5 %, el actual)).

### Lista cerrada de candidatos

| Nombre | Modelo y revisión | Modo |
|---|---|---|
| es-mdeberta | mDeBERTa actual `b5113eb` | Ventanas de 512 |
| es-y1, es-y2 | Pesos Y1 e Y2 época 2 (SHA-256 en `eval/results/y-2026-12-08/y03-report.md`) | Ventanas de 512 |
| es-xlmr | `joeddav/xlm-roberta-large-xnli` `b227ee8` (MIT) | Ventanas de 512 |
| es-bgem3 | `MoritzLaurer/bge-m3-zeroshot-v2.0` `9abf1c8` (MIT; dos clases) | Ventanas de 512 |
| es-bgem3-join | El mismo | Fragmentos unidos, ventanas de 2.048 |
| en-minicheck | MiniCheck-RoBERTa-Large actual `74c8919` | Receta del servicio |
| en-minicheck-join | El mismo | Fragmentos unidos |
| en-minicheck-deberta | `lytang/MiniCheck-DeBERTa-v3-Large` `2f2d01a` (MIT) | Receta del servicio |
| en-y2 | Pesos Y2 época 2 | Ventanas de 512 |
| en-bgem3, en-bgem3-join | `bge-m3-zeroshot-v2.0` | Como en español |

Fuera: HHEM-2.1-open (pide `trust_remote_code`, ejecutar código del repositorio del modelo); MiniCheck-Flan-T5 y Bespoke-MiniCheck-7B (modelos generativos: regla 2).

Cada candidato de tres clases se mide con dos reglas de combinar fragmentos: `d7` (la actual) y `best` (decide el fragmento que más apoya, M01). En inglés no se emite `contradicted` (contrato actual): el veredicto es «apoyada» si el apoyo supera el umbral.

### Umbral y elección

- Umbral de un candidato en un idioma: el más bajo que cumple la meta de FS en **todos** los conjuntos de práctica de ese idioma. La comparación ya no es de recall a umbral distinto, así que este umbral no repite el fallo del ciclo Y.
- Nota: media de la precisión equilibrada (media del recall de apoyadas y de no apoyadas) en la práctica del idioma, con ese umbral.
- Coste: se informan memoria máxima y latencia p95 por frase. Se descarta un candidato con p95 mayor que 3 veces el del modelo actual del idioma o con más de 6 GiB de memoria.
- Finalista por idioma: el de mayor nota que en la práctica cumple las condiciones de adopción de abajo contra el modelo actual. Si ninguno, no hay examen en ese idioma.

### Adopción (examen, contra lo desplegado: mDeBERTa 0,90 con `d7` en español; MiniCheck 0,9582 en inglés)

1. En cada conjunto de examen, el FS del finalista no pasa de máximo(meta, FS del actual).
2. La media de la precisión equilibrada sube, con el intervalo al 95 % de un remuestreo por grupo (pregunta o artículo) por encima de 0.
3. Ningún conjunto de examen baja más de 2 puntos de precisión equilibrada.
4. Solo español: las verdades marcadas como contradichas no suben (suma de los conjuntos).
5. Vetos en español: MEMERAG-es y EU dev, como arriba.

Las metas de `TASKS.md` M.2 se informan aparte: adoptar significa «mejor que lo de hoy», no «meta cumplida».

### M05 (ajuste fino) solo si

El mejor candidato de un idioma no cumple las metas de FS con recall >= 40 % en la práctica. Receta del ciclo Y sobre ese modelo base, con su propia preinscripción breve antes de entrenar.

### M05: ajuste fino de bge-m3 (preinscrito el 2026-12-10, antes de entrenar)

M03 activa M05 en español: el finalista Y1 reconoce el 23 % de las verdades en resúmenes, por debajo del 40 % pedido. «El mejor modelo base» de `TASKS.md` es el mejor sin entrenar: `bge-m3-zeroshot-v2.0` (PE media 68,6 frente a 54,6 de mDeBERTa y 59,5 de XLM-R).

- Base: `MoritzLaurer/bge-m3-zeroshot-v2.0` `9abf1c8`, con su cabeza de dos clases (apoya / no apoya).
- Brazos: B1 = datos de Y1 (SEAHORSE + InferES + relleno). B2 = datos de Y2 (B1 + RAGTruth). Mismos topes y relleno que en Y.
- Pérdida: entropía cruzada de dos clases; `supported` es «apoya» y todo lo demás «no apoya». No hace falta anclar: no hay clase de contradicción.
- Común: 3 épocas, tasa 1e-5, lote 16 en trozos de 4, longitud 512, semilla 13, `float16` al guardar, *gradient checkpointing* (recalcular en vez de guardar para ahorrar memoria).
- Puntuación: como `es-bgem3` (fragmentos separados, ventanas de 512).
- Elección: cada época de cada brazo entra en la lista de M03 con las mismas reglas de M02. El finalista en español es el de mayor nota entre los elegibles, Y1 incluido.
- Inglés: los puntos B se puntúan también en la práctica inglesa solo como información. El finalista inglés quedó fijado en M03.
- Si gana un punto B, el español deja de emitir `contradicted` salvo que se mantenga mDeBERTa para eso (D3, se decide con las cifras).
