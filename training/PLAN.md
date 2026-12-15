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
   Aclaración (2026-12-12, ciclo Q): este punto habla de mDeBERTa, la base del primer plan. `bge-m3-zeroshot-v2.0`, la base de B1, no vio XNLI ni esXNLI.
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

## Ciclo Q: exámenes nuevos en español (preinscrito el 2026-12-12, antes de puntuar)

Este apartado fija todas las reglas del ciclo Q antes de que ningún modelo puntúe nada. El programa `training/select_q.py` aplica estas reglas y calcula cada decisión. Ninguna persona ni ningún LLM decide. Plan completo: `TASKS.md`, «Ciclo Q».

Términos:

- **FS (falso apoyo)**: parte de las frases no apoyadas que el modelo marca como apoyadas.
- **Recall**: parte de las frases apoyadas que el modelo marca como apoyadas.
- **PE (precisión equilibrada)**: la media de recall y (1 − FS).
- **Grupo**: las filas que comparten origen. Un artículo de mFACE, un `promptID` de esXNLI, un artículo de Wikipedia o una respuesta de RAGQuAS.

### Lo desplegado es la referencia

- B1 en `float32`, con apoyo 0,80116 y `weak` 0,52055 (§3.64). Son los pesos `es-b1-epoch1`, con SHA-256 `c367452f…599a`.
- El veredicto usa la regla de `/verify` (`apply_verdict`): contradicción 0,75 y margen 0,15. «Apoyada» significa veredicto `supported`.

### Entradas fijadas (SHA-256)

| Fichero | SHA-256 |
|---|---|
| `q/constructed/train_quantities.jsonl` | `dea38dca520a04b6af7c75eadbc8d47bfb638e144c03a282961bdfa53bdb75d5` |
| `q/constructed/practice.jsonl` | `d513bf715eec6e11b6bb559c9813c2318158d2653c265e83c59b5697c4046f0f` |
| `q/constructed/exam.jsonl` | `3e60f1647caf9a085d2d4c7c520803d9709b37d33621887ac6a96f0b0d9cd5c2` |
| `q/constructed/ragquas_exam.jsonl` | `a1f697e3a2d2fbba5224483502cc75860f706f268343a557c584a0187229fe41` |
| `mface/mface_annotated_data.csv` | `23d84ead1d1d651c858413ee9248e79e52d3b9b39e1ad975f0c18f7877b4d715` |
| `esxnli/esxnli.tsv` | `e5a4ac15738511c8d021f66046234482bf57013b861ae536a86d08bef4ac3ffd` |
| `training/.data/m/dev_seahorse.jsonl` | `e9e157f79c949f1a2ab384ee6dab3c31dbb4358514eb455e67785a358c10fefc` |
| `training/.data/m/dev_inferes.jsonl` | `df0e353a7bed7ed5421c67ac5eec1cb2661770ace1ecd70d972343b41d57f254` |
| `training/.data/m/exam_memerag_es.jsonl` | `e255aba36aad04b08dd62265c0666004702bd9ad02c4d641ba14c46069aa2f53` |

Los ficheros de `q/` y de `mface/`, `esxnli/` están bajo `~/.local/share/ragmur/` (fuera de Git). `select_q.INPUT_SHA256` guarda los mismos valores.

### Conjuntos

- **Práctica (decide)**: SEAHORSE `validation` (`dev_seahorse`), InferES `confirmation` (`dev_inferes`), MEMERAG-es (`exam_memerag_es`, ya leído: solo veta) y construidos de práctica (`practice_constructed`, cantidades y fechas).
- **Examen (una lectura, Q06)**: mFACE-es (`exam_mface`, 626 pares), esXNLI mitad A (`exam_esxnli_a`, 1.208 pares), construidos de examen (`exam_constructed`, 4.000) y RAGQuAS (`exam_ragquas`, 36, informativo).
- **Protocolo (igual que M06)**: en mFACE, el artículo entero es la premisa, en ventanas de 512 con solape 50, y vale el máximo. El resumen entero es una sola frase. Cada fila lleva 4 rellenos de otros artículos de mFACE. En esXNLI, la premisa más 4 rellenos de otras premisas. Se cuentan las frases rechazadas por longitud.
- La preparación de Q04 escribe junto a cada conjunto un fichero `<conjunto>.meta.json` (id → tipo, clase, sistema, género…), sin texto.

### Umbrales de un candidato

- **Apoyo**: el umbral más bajo con FS ≤ 10 % en SEAHORSE `validation` y FS ≤ 5 % en InferES `confirmation` (regla «Umbral y elección» del ciclo M).
- **`weak`**: el más bajo con FS ≤ 25 % en esos dos conjuntos, contando `weak` o más como aceptada (regla de §3.64). Nunca pasa del umbral de apoyo.
- Los dos se redondean hacia arriba a 5 decimales, como en §3.64. Así el redondeo nunca sube el FS.
- MEMERAG-es y los construidos no fijan umbrales: solo vetan.

### Candidatos (lista cerrada)

1. B1 `float32` (desplegado).
2. B1 `float16`.
3. Q1, solo si se entrena y pasa su puerta.
4. mDeBERTa `b5113eb` con 0,90 y regla D7, en `float32`, solo en Q06 y solo como contexto.

### `float16`

Se adopta solo si cumple las cuatro condiciones en **cada** conjunto de práctica. Los construidos cuentan como dos conjuntos, cantidades y fechas:

1. Los veredictos (`supported`, `weak`, `unsupported`, `contradicted`) coinciden en al menos el 99,5 % de las filas.
2. El número de falsos apoyos no sube, con 0,80116 y 0,52055. Un solo cambio neto hacia «apoyada» basta para rechazar.
3. El percentil 99 de |Δ apoyo| es ≤ 0,01.
4. El p95 de latencia baja al menos un 20 %. Se mide en pares alternos (`float32`, `float16`, `float32`…) tras un calentamiento. El runner de Q04 lo escribe en `training/.out/q/latency_ab.json`.

### Inutilidad (antes de entrenar)

Q1 solo se entrena si el FS de B1 desplegado en los construidos de práctica es ≥ 15 % en fechas **y** ≥ 10 % en cantidades. Si no, Q05 se cierra sin entrenar.

### Receta de Q1

- Punto de partida: los pesos desplegados de B1 (`es-b1-epoch1`).
- `training.finetune_m`: tasa 1e-5, lote 16, longitud 512, semilla 13, 2 épocas. Se guarda un punto tras cada época (`q1-e1`, `q1-e2`).
- Datos: el brazo de B1 entero (7.607 pares, ya con sus copias de relleno) más los construidos de entrenamiento **solo de cantidades** (un fragmento por fila, con sus copias neutras), hasta 7.607 pares contadas las copias.
- Las fechas no entrenan: son el tipo reservado para medir si lo aprendido se transfiere.

### Puerta de Q1 (práctica, cada época con su propio umbral, contra B1 desplegado)

- El recall no baja más de 5 puntos en SEAHORSE `validation`, InferES `confirmation`, MEMERAG-es y positivos difíciles de práctica.
- El FS de MEMERAG-es no sube más de 5 puntos.
- El FS en fechas de práctica baja al menos 5 puntos.
- El FS en fechas con valor intercambiado también baja (baja estricta).
- Época: entre las que pasan la puerta, la de mayor PE media en SEAHORSE `validation` e InferES `confirmation`. En empate, la época 1.

### Viabilidad (práctica)

- d es la parte de filas en que Q1 y B1 difieren en «apoyada». Se mide en negativos (para FS) y en positivos (para recall).
- Semianchura esperada: 1,96 · √(d / n) · √(1 + (m − 1) · ρ). ρ es la correlación intraclase ICC(1) de esas diferencias dentro de cada grupo, recortada a [0, 1].
- mFACE: d y ρ de SEAHORSE `validation`, m = 7, n = 337 negativos y 289 positivos. Límite: 3 puntos.
- esXNLI A: d y ρ de InferES `confirmation`, m = 3 (tres hipótesis por premisa), n = 805 negativos y 403 positivos. Límite: 2 puntos.
- Si FS o recall pasa de su límite en algún examen, Q1 no se examina.

### Adopción de Q1 (examen, todas las condiciones)

- **(a)** En fechas construidas de examen, el FS de Q1 baja frente a B1. Se usa McNemar exacto de una cola, p < 0,05, con un caso por artículo. Además, el FS en fechas con valor intercambiado también baja.
- **(b)** El FS no sube: la cota superior del intervalo al 95 % de la diferencia (Q1 − B1) es ≤ +3 puntos en esXNLI A y ≤ +4 puntos en mFACE-es.
- **(c)** El recall no baja: la cota inferior de la diferencia es ≥ −5 puntos en esXNLI A, mFACE-es y positivos difíciles construidos.
- **(d)** El FS de Q1 en mFACE-es y esXNLI A juntos no supera el de B1 (estimación puntual).

### Estadística

- Intervalo de Wilson al 95 % para cada proporción.
- Diferencias: remuestreo emparejado por grupo, con 10.000 réplicas y semilla 20261212. Cada réplica sortea grupos y calcula los dos modelos sobre la misma muestra. El intervalo va del percentil 2,5 al 97,5.

### Informe

- mFACE: FS y recall por grupo de sistema (humano, mT5 `best_rouge`, mT5 `best_nli`, `controlled`) y también solo con etiquetas unánimes.
- esXNLI A: FS de `neutral` y de `contradiction` por separado, y cifras por género.
- Construidos: tabla aparte marcada «sintético», por tipo, clase y subtipo (años o día con mes; ausente o intercambiado).
- Límite anotado: los rellenos de mFACE son de BBC Mundo y pueden apoyar por azar.
- Las cifras de B1 se publican siempre, se adopte algo o no.

### Una sola lectura del examen

- El runner de Q06 crea `training/.out/q/exam/lock.json` antes de puntuar. Guarda `runs` y el SHA-256 de cada fichero de puntuación que escribe.
- El runner se niega a puntuar si el candado ya existe. Solo se repite si falló antes de escribir ninguna puntuación.
- `select_q exam` se niega si falta el candado, si `runs` no es 1 o si un fichero cambió.

### Decisiones fijadas al escribir este apartado

Estos detalles no estaban fijados en `TASKS.md`. En cada caso se eligió la opción más prudente:

- Redondeo hacia arriba a 5 decimales de los dos umbrales.
- En `float16`, los construidos cuentan como dos conjuntos (cantidades y fechas). Así la regla es más estricta.
- En la viabilidad de esXNLI, m = 3 y ρ medida en InferES `confirmation`. ρ nunca baja de 0.
- En empate de PE entre épocas gana la primera: menos entrenamiento.
- Q1 parte de los pesos desplegados (`es-b1-epoch1`), no de otra época de M05.

## Ciclo L: doble llave contra las frases neutrales (preinscrito el 2026-12-13, antes de mirar L01)

L01 ya puntuó en Skynet la práctica de Q04 con mDeBERTa, pero sus resultados no se miran hasta que este apartado está en un commit. Las reglas son código en `training/select_l.py`; aquí van en palabras.

### Qué se mide

- **Regla:** una frase es «apoyada» si B1 `float16` la apoya con 0,80116 y `weak` 0,52055, **y** la probabilidad de implicación de mDeBERTa `float16` (`b5113eb`) llega a `v`. Esa probabilidad es el máximo entre fragmentos, como la da `score_m`.
- **Rejilla de `v`:** 0,001; 0,002; 0,005; 0,01; 0,02; 0,05; 0,1; 0,2; 0,3; 0,5.
- **Comparación:** siempre contra B1 `float16` solo, lo desplegado.
- Con una llave más, el FS no puede subir y el recall no puede subir: la pregunta es cuánto recall cuesta bajar el FS de neutrales.

### Práctica (L03)

- **Puntuaciones:** B1 `float16` de Q04 (`training/.out/q/b1-fp16`) y de Q06 (`training/.out/q/exam/b1-fp16`); mDeBERTa `float16` de L01 (`training/.out/l/mdeberta-fp16`).
- **Guardas de recall:** `dev_seahorse`, `dev_inferes`, `practice_constructed` (Q04) y `exam_esxnli_a`, `exam_mface`, `exam_constructed` (Q06, ya leídos: en L son práctica). En cada guarda, el recall baja como mucho 3 puntos frente a B1 solo.
- **Objetivo:** el FS de las frases `neutral` de esXNLI A (13,4 % con B1 en Q06).
- **Elección:** entre los `v` que cumplen todas las guardas, el de menor FS neutral en esXNLI A; a igualdad, el menor `v`.
- **Inutilidad:** si ningún `v` cumple, o si la bajada del FS neutral en esXNLI A no llega a 3 puntos, el ciclo para y el examen no se lee.
- MEMERAG-es solo informa.

### Examen (L04, una lectura)

- **Conjunto:** la mitad B de esXNLI (1.281 pares: 427 de cada clase, 427 `promptID`), sellada desde Q00.
- **Anti-fuga antes de puntuar:** contra lo que vio B1 (`leak_check.Q_HAYSTACKS`, como Q00) y contra XNLI-es entero (`train`, `validation` y `test`), porque mDeBERTa vio XNLI. Las filas que coinciden por tejas o por hash salen del examen y se cuentan en `eval/results/l-2026-12-13/l04-fuentes.json`.
- **Protocolo de Q06:** la premisa y 4 rellenos de otros grupos (`prepare_y.with_fillers`).
- **Candado de una lectura:** `training/.out/l/exam/lock.json`, como Q06, con B1 `float16` y mDeBERTa `float16`.
- **Adopción**, las dos condiciones:
  - **(a)** El FS de neutrales baja al menos 2 puntos, y McNemar exacto de una cola sobre las neutrales da p < 0,05.
  - **(b)** El recall baja como mucho 3 puntos.
- **Viabilidad:** 427 neutrales, una por grupo. Con FS cercano al 13 %, el intervalo de Wilson mide unos ±3,2 puntos; la comparación es emparejada (mismas filas), así que McNemar detecta la bajada.
- Se publican siempre el FS global, el de `contradiction`, el recall y la latencia p95 de mDeBERTa.

### Integración (L05), solo con adopción y visto bueno

- En el servicio, una frase vetada pasa de `supported` a `weak`, no a `unsupported`: mDeBERTa solo duda, no contradice. Sigue sin emitirse `contradicted` (D3, §3.61).
- Z01 completo y despliegue con vuelta atrás, como Q07.

### Decisiones fijadas al escribir este apartado

- Los exámenes de Q06 entran como práctica y guardas: ya se leyeron una vez y su decisión está cerrada.
- La rejilla empieza en 0,001 porque mDeBERTa da probabilidades muy bajas a casi todo lo que no implica.
- El límite de recall de 3 puntos es el mismo en práctica y en examen.

## Ciclo H: verificador LLM en `answer`

Las reglas de práctica, adopción e inutilidad se fijan en H02, antes de la primera llamada a un LLM sobre datos. Este apartado fija ya los datos (H00, 2026-12-15). Plan: `TASKS.md`, «Ciclo H».

- **Filas:** `training/.data/m/exam_memerag_es.jsonl`, las que ya puntuó B1 (`e255aba36aad04b0…`): 555 frases, 250 preguntas.
- **Reparto:** por pregunta, estratificado por frases sin respaldo, semilla `20261215` (`eval/external/memerag.py`).

| Mitad | Uso | Preguntas | Frases | Sin respaldo | SHA-256 |
|---|---|---:|---:|---:|---|
| A | Práctica | 125 | 291 | 93 | `25f636ee2cb41b8458c3ae70c1212a01d7ca8bd16712b6ce12c5cd236233d89b` |
| B | Examen, una lectura | 125 | 264 | 92 | `99b15f3af45cea3e69adac38a7af0a5061b7a3879ca9dc464dd252e0ef650a9e` |

- **Referencias en inglés, no deciden:** `exam_memerag_en.jsonl` (387 frases, `1dca0bc228c3e570…`) y `exam_ragtruth.jsonl` (3.981, `17060a347056d84e…`).

### H02. Preinscripción (2026-12-15, antes de la primera llamada a un LLM sobre datos)

Revisada dos veces por Codex (`gpt-6-luna`) antes de medir nada. Código de la regla, fijado en el mismo commit: `training/select_h.py` (ejecución) y `training/stats_h.py` (estadística).

**Qué se decide.** Si un LLM juzga mejor que B1 las frases de respuestas de IA en español. «Mejor» significa menos falso apoyo (FS: frases sin respaldo que el verificador da por apoyadas) sin perder más de 5 puntos de recall (frases respaldadas que reconoce).

**D7, decidida bajo delegación del usuario (2026-12-15, se puede cambiar).** Ningún verificador remoto entra en producción: los fragmentos de los documentos no salen de las máquinas del usuario. Los modelos remotos son solo referencia.

**Referencia B1.** `float16`, umbral de `entailment` 0,80116. En la mitad A: FS 31,2 % (29 de 93), recall 70,2 % (139 de 198). La mitad B no se calcula antes del examen.

**Candidatos elegibles.** Locales, Ollama 0.40.14 en Skynet, `OLLAMA_CONTEXT_LENGTH=8192`, una petición a la vez, `think=false`, `max_tokens` 1024, temperatura 0, sin semilla, prompt congelado (`PROMPT_SHA256` de `verification/judge.py`):

| Id | Verificador | Coste en el despliegue |
|---|---|---|
| L1 | `qwen3.5:4b` | Ninguno: es el redactor |
| L2 | `qwen3.5:9b` | Sustituiría al redactor en los dos papeles (como redactor: 80,8 % de acierto frente a 88,9 %, §3.54) |
| L3 | `gemma4:e4b` | Sustituiría al redactor en los dos papeles (como redactor: 83,8 %) |
| D1, D2, D3 | «B1 y L*n*»: apoyada solo si B1 y el LLM dicen apoyada | El del L*n*. El servicio no aplica hoy esta conjunción: si gana, se construye antes de adoptar |

`max_tokens` y `think` se fijan con los ajustes del redactor en el servicio (no hay ajustes propios del verificador). El runner anota la versión de Ollama, la huella de cada modelo y el contexto cargado.

Los D no piden llamadas nuevas: se calculan con las mismas salidas. Cambiar de redactor es decisión del usuario.

**Referencias remotas** (nunca elegibles): Groq `openai/gpt-oss-120b` y `qwen/qwen3.8-27b`; OpenCode Go `qwen3.8-flash`, `deepseek-v4.1-flash` y `glm-5.3-flash`; `gemini-3.8-flash`. `max_tokens` 4096 porque razonan. Una que no complete las filas por cuota se publica como incompleta, sin cifra de conjunto.

**Frase ilegible o error.** Una respuesta ilegible cuenta como no apoyada. Un candidato con menos del 98 % de respuestas legibles no es elegible. Una llamada con error de red o de cuota no es una respuesta: se reintenta al reanudar. Cada llamada anota sus tokens de entrada; si alguna llega a 7.900 en un modelo local, la ejecución es inválida (contexto truncado).

**Estadística.** Las frases de una misma pregunta no son independientes, así que la unidad es la pregunta.

- **FS:** pide las dos cosas.
  1. Prueba exacta de cambio de signo, de una cola, p < 0,05. Para cada pregunta, `d` = frases sin respaldo que B1 apoya menos las que apoya el candidato. La hipótesis nula es que dentro de cada pregunta los dos verificadores son intercambiables; entonces cada `d` puede tener cualquiera de los dos signos.
  2. Límite superior de una cola al 95 % de la diferencia de FS (candidato menos B1), por remuestreo de preguntas, por debajo de 0. No depende de la hipótesis de intercambio.
- **Recall:** límite inferior de una cola al 95 % de la diferencia (candidato menos B1), por remuestreo de preguntas (10.000 muestras, semilla `20261215`). Pasa si es ≥ −5 puntos.
- **Probabilidad de aprobar:** 2.000 muestras de 125 preguntas de la mitad A, con reemplazo. En cada una se aplican las tres condiciones (con 1.000 remuestras; semillas fijas en `stats_h.py`). La probabilidad es la fracción que aprueba todas. La mitad B tiene 125 preguntas y 92 frases sin respaldo, como la A (93).

**Elección (mitad A).** Es elegible quien cumple: 98 % legible, FS menor que el de B1 y recall ≥ 65,2 % (el de B1 menos 5 puntos) y probabilidad de aprobar ≥ 80 %. Gana el de menor FS; a igualdad, el de más recall y, después, el más barato (L1, L3, L2; un L antes que su D). Si nadie es elegible: inutilidad. El modo queda construido, no se adopta nada y la mitad B no se lee.

**Guardas (solo el elegido, antes del examen).** Frente a B1, el FS no sube más de 2 puntos y el recall no baja más de 5 en cada uno: EU dev (233 pares), construidos de práctica de cifras y fechas (2.400) y esXNLI A (1.208). Si falla, la mitad B no se lee. No se prueba con el siguiente candidato.

**Referencia remota descriptiva.** Antes del examen se elige en A el remoto completo, 98 % legible y con recall ≥ 65,2 %, de menor FS, y se fija con commit. Se puntúa en la misma lectura de B, marcado como descriptivo. Nunca adopta nada.

**Examen (mitad B, una lectura con candado).** El elegido pasa si cumple las tres condiciones frente a B1 en la mitad B y 98 % legible. Se publican Wilson al 95 %, el valor p, el límite del recall y el kappa frente a B1. Las premisas son las de MEMERAG; en producción el juez recibe los fragmentos que leyó el redactor.

**Latencia.** p95 de verificar una respuesta de 5 frases en Skynet con `core` en marcha: 10 s como máximo.

**Acuerdo (tarea 2.5).** Kappa de Cohen sobre dos clases, apoyada o no; `weak` cuenta como no apoyada. Intervalo al 95 % por remuestreo de preguntas. Sobre la mitad A y, en H05, sobre respuestas reales del golden set.

**Pasar no cambia el servicio.** El valor por defecto sigue en `nli`. Cambiarlo, o cambiar el redactor, pide el visto bueno del usuario.
