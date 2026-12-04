# Examen de búsqueda MLDR-es (2026-12-04)

SUBCONJUNTO FIJADO (no es el corpus entero): 3.000 de los 9.551 documentos de MLDR-es: los relevantes de las 400 consultas (200 `dev` y 200 `test`) más 2.600 de relleno elegidos con la semilla 20261204. Se recortó porque el disco libre de Skynet bajó a 3 GB y el examen con los 9.551 documentos se canceló para no llenarlo (R04). Las cifras son válidas para este tamaño de corpus; con el corpus entero habría más distractores y las cifras podrían bajar algo.

El examen pregunta al buscador con preguntas reales en español y comprueba
si el documento largo que las responde (juzgado por personas) sale entre
los primeros resultados. Cada documento entra ENTERO por el pipeline real
y sale troceado en unos 25 fragmentos; cada etapa ordena fragmentos y el
puesto del documento es el de su MEJOR fragmento (agrupación por
documento). Ningún LLM crea etiquetas ni decide nada: la respuesta
correcta sale de los juicios del conjunto y la nota la calcula un programa.

Términos: `hit@k` es la parte de preguntas con su documento entre los k
primeros (con un solo positivo por pregunta equivale al recall@k);
`MRR@10` premia que el acierto salga arriba (media de 1/posición hasta el
puesto 10); `nDCG@10` pesa además la nota de relevancia y la posición (1
es perfecto). El intervalo de Wilson (95 %) dice entre qué valores puede
estar el acierto real con las preguntas medidas. Cada consulta cae en
selección o en confirmación por el hash de su id. `dev` sirve para mirar
por mitades y `test` es la medida oficial: va aparte, sin barridos ni
ajustes sobre ella.

## Alcance

Conjunto: MLDR-es, particiones `dev` (200) y `test` (200); solo esas dos,
porque bge-m3 ya vio el `train` al entrenarse. Idioma: español.
Consultas: 200 dev + 200 test; corpus: 3000 documentos enteros.
Señuelos: 200 copias marcadas en otro tenant y otro dueño.
Dispositivo: cuda (NVIDIA GeForce RTX 5080); commit 62f9efa7ca15e8874891ddc38e0c17ca65ce9f6d.
Modelos: {'dense': ['BAAI/bge-m3', '5617a9f61b028005a4858fdac845db406aefb181'], 'sparse': ['Qdrant/bm25', '22b8d2af71a76161e18dd432d2cee0eefa66e412'], 'reranker': ['BAAI/bge-reranker-v2-m3', '953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e']}.

## Métricas por partición, etapa y mitad

| part. | etapa | mitad | n | hit@1 @5 @10 @30 [Wilson 95 %] | MRR@10 | nDCG@10 |
|---|---|---|---|---|---|---|
| dev | dense | all | n=200 | @1 0.9000 [0.8506, 0.9343] @5 0.9650 [0.9295, 0.9829] @10 0.9850 [0.9568, 0.9949] @30 0.9900 [0.9643, 0.9973] | 0.9300 | 0.9434 |
| dev | dense | selection | n=103 | @1 0.8544 [0.7735, 0.9097] @5 0.9417 [0.8787, 0.9730] @10 0.9709 [0.9178, 0.9900] @30 0.9806 [0.9319, 0.9947] | 0.8944 | 0.9129 |
| dev | dense | confirmation | n=97 | @1 0.9485 [0.8850, 0.9778] @5 0.9897 [0.9439, 0.9982] @10 1.0000 [0.9619, 1.0000] @30 1.0000 [0.9619, 1.0000] | 0.9678 | 0.9757 |
| dev | bm25 | all | n=200 | @1 0.9100 [0.8622, 0.9423] @5 0.9650 [0.9295, 0.9829] @10 0.9750 [0.9428, 0.9893] @30 0.9800 [0.9497, 0.9922] | 0.9330 | 0.9433 |
| dev | bm25 | selection | n=103 | @1 0.8835 [0.8073, 0.9321] @5 0.9515 [0.8914, 0.9791] @10 0.9612 [0.9044, 0.9848] @30 0.9709 [0.9178, 0.9900] | 0.9074 | 0.9204 |
| dev | bm25 | confirmation | n=97 | @1 0.9381 [0.8716, 0.9713] @5 0.9794 [0.9279, 0.9943] @10 0.9897 [0.9439, 0.9982] @30 0.9897 [0.9439, 0.9982] | 0.9602 | 0.9676 |
| dev | fusion | all | n=200 | @1 0.9250 [0.8800, 0.9540] @5 0.9800 [0.9497, 0.9922] @10 0.9850 [0.9568, 0.9949] @30 0.9950 [0.9722, 0.9991] | 0.9500 | 0.9588 |
| dev | fusion | selection | n=103 | @1 0.8835 [0.8073, 0.9321] @5 0.9709 [0.9178, 0.9900] @10 0.9806 [0.9319, 0.9947] @30 0.9903 [0.9470, 0.9983] | 0.9224 | 0.9369 |
| dev | fusion | confirmation | n=97 | @1 0.9691 [0.9130, 0.9894] @5 0.9897 [0.9439, 0.9982] @10 0.9897 [0.9439, 0.9982] @30 1.0000 [0.9619, 1.0000] | 0.9794 | 0.9821 |
| dev | rerank | all | n=200 | @1 0.9550 [0.9167, 0.9761] @5 0.9900 [0.9643, 0.9973] @10 0.9900 [0.9643, 0.9973] @30 0.9900 [0.9643, 0.9973] | 0.9702 | 0.9752 |
| dev | rerank | selection | n=103 | @1 0.9223 [0.8542, 0.9601] @5 0.9806 [0.9319, 0.9947] @10 0.9806 [0.9319, 0.9947] @30 0.9806 [0.9319, 0.9947] | 0.9469 | 0.9554 |
| dev | rerank | confirmation | n=97 | @1 0.9897 [0.9439, 0.9982] @5 1.0000 [0.9619, 1.0000] @10 1.0000 [0.9619, 1.0000] @30 1.0000 [0.9619, 1.0000] | 0.9948 | 0.9962 |
| test | dense | all | n=200 | @1 0.8800 [0.8277, 0.9180] @5 0.9700 [0.9361, 0.9862] @10 0.9800 [0.9497, 0.9922] @30 0.9900 [0.9643, 0.9973] | 0.9189 | 0.9342 |
| test | dense | selection | n=89 | @1 0.8764 [0.7921, 0.9296] @5 0.9551 [0.8901, 0.9824] @10 0.9775 [0.9217, 0.9938] @30 0.9888 [0.9391, 0.9980] | 0.9139 | 0.9295 |
| test | dense | confirmation | n=111 | @1 0.8829 [0.8099, 0.9303] @5 0.9820 [0.9367, 0.9950] @10 0.9820 [0.9367, 0.9950] @30 0.9910 [0.9507, 0.9984] | 0.9230 | 0.9379 |
| test | bm25 | all | n=200 | @1 0.8900 [0.8391, 0.9262] @5 0.9600 [0.9231, 0.9796] @10 0.9650 [0.9295, 0.9829] @30 0.9750 [0.9428, 0.9893] | 0.9205 | 0.9316 |
| test | bm25 | selection | n=89 | @1 0.9101 [0.8325, 0.9537] @5 0.9551 [0.8901, 0.9824] @10 0.9551 [0.8901, 0.9824] @30 0.9551 [0.8901, 0.9824] | 0.9307 | 0.9370 |
| test | bm25 | confirmation | n=111 | @1 0.8739 [0.7994, 0.9234] @5 0.9640 [0.9110, 0.9859] @10 0.9730 [0.9235, 0.9908] @30 0.9910 [0.9507, 0.9984] | 0.9123 | 0.9274 |
| test | fusion | all | n=200 | @1 0.9150 [0.8681, 0.9463] @5 0.9700 [0.9361, 0.9862] @10 0.9750 [0.9428, 0.9893] @30 0.9950 [0.9722, 0.9991] | 0.9408 | 0.9495 |
| test | fusion | selection | n=89 | @1 0.9213 [0.8464, 0.9614] @5 0.9551 [0.8901, 0.9824] @10 0.9551 [0.8901, 0.9824] @30 0.9888 [0.9391, 0.9980] | 0.9382 | 0.9426 |
| test | fusion | confirmation | n=111 | @1 0.9099 [0.8421, 0.9503] @5 0.9820 [0.9367, 0.9950] @10 0.9910 [0.9507, 0.9984] @30 1.0000 [0.9665, 1.0000] | 0.9429 | 0.9551 |
| test | rerank | all | n=200 | @1 0.9650 [0.9295, 0.9829] @5 0.9850 [0.9568, 0.9949] @10 0.9900 [0.9643, 0.9973] @30 0.9900 [0.9643, 0.9973] | 0.9746 | 0.9784 |
| test | rerank | selection | n=89 | @1 0.9663 [0.9055, 0.9885] @5 0.9775 [0.9217, 0.9938] @10 0.9888 [0.9391, 0.9980] @30 0.9888 [0.9391, 0.9980] | 0.9710 | 0.9751 |
| test | rerank | confirmation | n=111 | @1 0.9640 [0.9110, 0.9859] @5 0.9910 [0.9507, 0.9984] @10 0.9910 [0.9507, 0.9984] @30 0.9910 [0.9507, 0.9984] | 0.9775 | 0.9810 |

Etapas: `dense` es solo vectores (bge-m3); `bm25` solo palabras (BM25);
`fusion` mezcla ambas con RRF; `rerank` reordena las 30 de la fusión con
el reordenador y se queda con 10. Cada lista de la etapa ordena
fragmentos y se agrupa por documento antes de medir.

## Aislamiento

El examen vive en el tenant A con el dueño o1; las copias marcadas viven
en el tenant B y en el tenant A con el dueño o2. Todas las consultas
corren como A/o1 y ningún resultado puede traer puntos ajenos
(0 fugas, comprobado por tenant, dueño y marcador). Además se repiten 50 consultas como B: B ve 1500 señuelos y 0 documentos de A (fugas de B: 0).

## Contaminación

Aviso: bge-m3 vio el `train` de MLDR al entrenarse (está en sus datos de
ajuste) y del reordenador se asume lo mismo (parte de bge-m3 sin mezcla
publicada). Por eso el examen usa solo `dev` y `test`, nunca `train`; la
cifra puede estar hinchada por memoria del modelo, no solo por búsqueda.

## Coste

Ingesta: 1287.1 s; búsqueda: 107.2 s; latencia dev por consulta p50 246.8 ms y p95 273.5 ms sobre este tamaño de índice; índice en disco: 1900607654 bytes (Qdrant desechable, borrado al terminar).
