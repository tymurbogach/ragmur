# Examen de búsqueda MLDR-es (2026-12-04)

Examen completo: 200 consultas de `dev` y 200 de `test` sobre los 9.551 documentos enteros.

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
Consultas: 200 dev + 200 test; corpus: 9551 documentos enteros.
Señuelos: 200 copias marcadas en otro tenant y otro dueño.
Dispositivo: cuda (NVIDIA GeForce RTX 5080); commit 472e943d16ae4b8b7bdb75109dd1375235d1ca8f.
Modelos: {'dense': ['BAAI/bge-m3', '5617a9f61b028005a4858fdac845db406aefb181'], 'sparse': ['Qdrant/bm25', '22b8d2af71a76161e18dd432d2cee0eefa66e412'], 'reranker': ['BAAI/bge-reranker-v2-m3', '953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e']}.

## Métricas por partición, etapa y mitad

| part. | etapa | mitad | n | hit@1 @5 @10 @30 [Wilson 95 %] | MRR@10 | nDCG@10 |
|---|---|---|---|---|---|---|
| dev | dense | all | n=200 | @1 0.8450 [0.7884, 0.8886] @5 0.9500 [0.9104, 0.9726] @10 0.9550 [0.9167, 0.9761] @30 0.9750 [0.9428, 0.9893] | 0.8848 | 0.9022 |
| dev | dense | selection | n=103 | @1 0.7961 [0.7083, 0.8626] @5 0.9223 [0.8542, 0.9601] @10 0.9320 [0.8663, 0.9667] @30 0.9515 [0.8914, 0.9791] | 0.8426 | 0.8646 |
| dev | dense | confirmation | n=97 | @1 0.8969 [0.8205, 0.9430] @5 0.9794 [0.9279, 0.9943] @10 0.9794 [0.9279, 0.9943] @30 1.0000 [0.9619, 1.0000] | 0.9296 | 0.9421 |
| dev | bm25 | all | n=200 | @1 0.8450 [0.7884, 0.8886] @5 0.9350 [0.8920, 0.9616] @10 0.9600 [0.9231, 0.9796] @30 0.9750 [0.9428, 0.9893] | 0.8862 | 0.9042 |
| dev | bm25 | selection | n=103 | @1 0.8350 [0.7515, 0.8943] @5 0.9029 [0.8304, 0.9464] @10 0.9417 [0.8787, 0.9730] @30 0.9612 [0.9044, 0.9848] | 0.8687 | 0.8862 |
| dev | bm25 | confirmation | n=97 | @1 0.8557 [0.7722, 0.9120] @5 0.9691 [0.9130, 0.9894] @10 0.9794 [0.9279, 0.9943] @30 0.9897 [0.9439, 0.9982] | 0.9046 | 0.9233 |
| dev | fusion | all | n=200 | @1 0.9000 [0.8506, 0.9343] @5 0.9550 [0.9167, 0.9761] @10 0.9700 [0.9361, 0.9862] @30 0.9800 [0.9497, 0.9922] | 0.9262 | 0.9369 |
| dev | fusion | selection | n=103 | @1 0.8835 [0.8073, 0.9321] @5 0.9223 [0.8542, 0.9601] @10 0.9515 [0.8914, 0.9791] @30 0.9709 [0.9178, 0.9900] | 0.9034 | 0.9147 |
| dev | fusion | confirmation | n=97 | @1 0.9175 [0.8456, 0.9576] @5 0.9897 [0.9439, 0.9982] @10 0.9897 [0.9439, 0.9982] @30 0.9897 [0.9439, 0.9982] | 0.9505 | 0.9605 |
| dev | rerank | all | n=200 | @1 0.9250 [0.8800, 0.9540] @5 0.9700 [0.9361, 0.9862] @10 0.9800 [0.9497, 0.9922] @30 0.9800 [0.9497, 0.9922] | 0.9476 | 0.9556 |
| dev | rerank | selection | n=103 | @1 0.8932 [0.8188, 0.9393] @5 0.9515 [0.8914, 0.9791] @10 0.9709 [0.9178, 0.9900] @30 0.9709 [0.9178, 0.9900] | 0.9225 | 0.9343 |
| dev | rerank | confirmation | n=97 | @1 0.9588 [0.8987, 0.9838] @5 0.9897 [0.9439, 0.9982] @10 0.9897 [0.9439, 0.9982] @30 0.9897 [0.9439, 0.9982] | 0.9742 | 0.9783 |
| test | dense | all | n=200 | @1 0.8250 [0.7664, 0.8714] @5 0.9400 [0.8981, 0.9653] @10 0.9550 [0.9167, 0.9761] @30 0.9800 [0.9497, 0.9922] | 0.8760 | 0.8956 |
| test | dense | selection | n=89 | @1 0.8427 [0.7531, 0.9039] @5 0.9326 [0.8606, 0.9687] @10 0.9551 [0.8901, 0.9824] @30 0.9775 [0.9217, 0.9938] | 0.8854 | 0.9024 |
| test | dense | confirmation | n=111 | @1 0.8108 [0.7280, 0.8728] @5 0.9459 [0.8871, 0.9750] @10 0.9550 [0.8989, 0.9806] @30 0.9820 [0.9367, 0.9950] | 0.8684 | 0.8902 |
| test | bm25 | all | n=200 | @1 0.8700 [0.8163, 0.9097] @5 0.9450 [0.9042, 0.9690] @10 0.9550 [0.9167, 0.9761] @30 0.9650 [0.9295, 0.9829] | 0.9048 | 0.9173 |
| test | bm25 | selection | n=89 | @1 0.8989 [0.8189, 0.9459] @5 0.9551 [0.8901, 0.9824] @10 0.9551 [0.8901, 0.9824] @30 0.9551 [0.8901, 0.9824] | 0.9223 | 0.9306 |
| test | bm25 | confirmation | n=111 | @1 0.8468 [0.7684, 0.9021] @5 0.9369 [0.8755, 0.9691] @10 0.9550 [0.8989, 0.9806] @30 0.9730 [0.9235, 0.9908] | 0.8907 | 0.9067 |
| test | fusion | all | n=200 | @1 0.8900 [0.8391, 0.9262] @5 0.9700 [0.9361, 0.9862] @10 0.9700 [0.9361, 0.9862] @30 0.9800 [0.9497, 0.9922] | 0.9233 | 0.9351 |
| test | fusion | selection | n=89 | @1 0.8989 [0.8189, 0.9459] @5 0.9551 [0.8901, 0.9824] @10 0.9551 [0.8901, 0.9824] @30 0.9663 [0.9055, 0.9885] | 0.9236 | 0.9316 |
| test | fusion | confirmation | n=111 | @1 0.8829 [0.8099, 0.9303] @5 0.9820 [0.9367, 0.9950] @10 0.9820 [0.9367, 0.9950] @30 0.9910 [0.9507, 0.9984] | 0.9230 | 0.9379 |
| test | rerank | all | n=200 | @1 0.9350 [0.8920, 0.9616] @5 0.9700 [0.9361, 0.9862] @10 0.9700 [0.9361, 0.9862] @30 0.9700 [0.9361, 0.9862] | 0.9517 | 0.9564 |
| test | rerank | selection | n=89 | @1 0.9438 [0.8751, 0.9758] @5 0.9551 [0.8901, 0.9824] @10 0.9551 [0.8901, 0.9824] @30 0.9551 [0.8901, 0.9824] | 0.9494 | 0.9509 |
| test | rerank | confirmation | n=111 | @1 0.9279 [0.8642, 0.9630] @5 0.9820 [0.9367, 0.9950] @10 0.9820 [0.9367, 0.9950] @30 0.9820 [0.9367, 0.9950] | 0.9535 | 0.9609 |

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

Ingesta: 3772.6 s; búsqueda: 114.6 s; latencia dev por consulta p50 262.1 ms y p95 288.5 ms sobre este tamaño de índice; índice en disco: 4767871749 bytes (Qdrant desechable, borrado al terminar).
