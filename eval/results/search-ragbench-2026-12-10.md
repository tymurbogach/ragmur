# Examen de búsqueda Open RAGBench (2026-12-10)

Examen completo: las 3.045 preguntas sobre los 1.000 artículos enteros (sin recorte: cabe en el presupuesto de MLDR-es).

El examen pregunta al buscador en inglés sobre artículos de arXiv y
comprueba si el ARTÍCULO correcto y la SECCIÓN de la que salió la
pregunta aparecen entre los primeros resultados. Mide búsqueda de
TEXTO en inglés: no usa los PDF, sino el texto que los autores del
conjunto ya extrajeron. Cada artículo entra entero por el pipeline real
(troceador de 800/120, bge-m3, BM25 y Qdrant) con una parte por
sección: ningún fragmento mezcla dos secciones. El localizador tiene la
forma del extractor Markdown real, pero los cortes son las secciones
del conjunto (el extractor real corta en cada título). Cada etapa ordena
fragmentos; el puesto de un artículo o de una sección es el de su MEJOR
fragmento.

Origen de las preguntas: no son humanas. Un LLM (`gpt-4o-mini`) generó
cada pregunta a partir de una sección y otro paso con LLM filtró las
malas. La respuesta correcta (artículo y sección) sale de esa
construcción, no de un juicio del LLM, así que cumple la regla 2. Son
preguntas «de plata»: suelen repetir palabras de su sección, lo que
puede favorecer a BM25 frente a preguntas humanas.

Términos: `hit@k` es la parte de preguntas con su artículo (o su
sección) entre los k primeros; con un solo positivo por pregunta
equivale al recall@k. `MRR@10` premia que el acierto salga arriba
(media de 1/posición hasta el puesto 10). `nDCG@10` pesa además la
posición (1 es perfecto). El intervalo de Wilson (95 %) dice entre qué
valores puede estar el acierto real con las preguntas medidas. Cada
pregunta cae en selección o en confirmación por el hash de su id: un
ajuste se elige en selección y se confirma en confirmación. Datos en
inglés: las cifras van aparte de las de español.

## Alcance

Conjunto: Open RAGBench (`vectara/open_ragbench`, partición `pdf/arxiv`,
licencia CC BY-NC 4.0: solo evaluación). Idioma: inglés.
Preguntas: 3045 (1582 de selección y 1463 de confirmación); corpus: 1000 artículos (604 sin ninguna pregunta).
Huella del corpus: `c48017453b156b66b25d76acb0f5c88dcde841e325aeda558086ce615dccb5f6`.
Señuelos: 200 artículos con pregunta copiados (solo sus
secciones de oro, como las páginas de evidencia de UniDoc) con un marcador
en otro tenant y en otro dueño.
Dispositivo: cuda (NVIDIA GeForce RTX 5080); commit 36ac845f4bb4f353dbb9cfab567506c110b5261f.
Modelos: {'dense': ['BAAI/bge-m3', '5617a9f61b028005a4858fdac845db406aefb181'], 'sparse': ['Qdrant/bm25', '22b8d2af71a76161e18dd432d2cee0eefa66e412'], 'reranker': ['BAAI/bge-reranker-v2-m3', '953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e']}.

Texto de cada artículo: título delante de la sección 0; cada tabla
Markdown en el sitio de su marcador; los marcadores de imagen se quitan
(un buscador de texto no ve imágenes); dos saltos de línea entre
secciones. Tres artículos de ruido no traen secciones: entra su resumen.

## Métricas a nivel de documento (artículo)

| etapa | mitad | n | hit@1 @5 @10 @30 [Wilson 95 %] | MRR@10 | nDCG@10 |
|---|---|---|---|---|---|
| dense | all | n=3045 | @1 0.9199 [0.9097, 0.9290] @5 0.9813 [0.9758, 0.9855] @10 0.9888 [0.9844, 0.9920] @30 0.9947 [0.9915, 0.9968] | 0.9469 | 0.9573 |
| dense | selection | n=1582 | @1 0.9229 [0.9087, 0.9350] @5 0.9829 [0.9753, 0.9882] @10 0.9924 [0.9868, 0.9957] @30 0.9962 [0.9917, 0.9983] | 0.9493 | 0.9600 |
| dense | confirmation | n=1463 | @1 0.9166 [0.9013, 0.9297] @5 0.9795 [0.9709, 0.9856] @10 0.9850 [0.9773, 0.9900] @30 0.9932 [0.9875, 0.9963] | 0.9442 | 0.9544 |
| bm25 | all | n=3045 | @1 0.8913 [0.8797, 0.9019] @5 0.9655 [0.9584, 0.9714] @10 0.9780 [0.9722, 0.9826] @30 0.9898 [0.9856, 0.9928] | 0.9238 | 0.9371 |
| bm25 | selection | n=1582 | @1 0.8944 [0.8783, 0.9086] @5 0.9671 [0.9572, 0.9748] @10 0.9779 [0.9694, 0.9840] @30 0.9905 [0.9844, 0.9942] | 0.9254 | 0.9384 |
| bm25 | confirmation | n=1463 | @1 0.8879 [0.8707, 0.9031] @5 0.9638 [0.9529, 0.9722] @10 0.9781 [0.9693, 0.9845] @30 0.9891 [0.9823, 0.9933] | 0.9220 | 0.9358 |
| fusion | all | n=3045 | @1 0.9340 [0.9246, 0.9423] @5 0.9865 [0.9818, 0.9901] @10 0.9941 [0.9907, 0.9963] @30 0.9980 [0.9957, 0.9991] | 0.9589 | 0.9677 |
| fusion | selection | n=1582 | @1 0.9330 [0.9196, 0.9443] @5 0.9867 [0.9798, 0.9913] @10 0.9924 [0.9868, 0.9957] @30 0.9987 [0.9954, 0.9997] | 0.9582 | 0.9668 |
| fusion | confirmation | n=1463 | @1 0.9351 [0.9213, 0.9466] @5 0.9863 [0.9790, 0.9911] @10 0.9959 [0.9911, 0.9981] @30 0.9973 [0.9930, 0.9989] | 0.9596 | 0.9687 |
| rerank | all | n=3045 | @1 0.9596 [0.9520, 0.9660] @5 0.9941 [0.9907, 0.9963] @10 0.9954 [0.9923, 0.9973] @30 0.9954 [0.9923, 0.9973] | 0.9752 | 0.9804 |
| rerank | selection | n=1582 | @1 0.9576 [0.9466, 0.9665] @5 0.9956 [0.9909, 0.9979] @10 0.9962 [0.9917, 0.9983] @30 0.9962 [0.9917, 0.9983] | 0.9747 | 0.9802 |
| rerank | confirmation | n=1463 | @1 0.9617 [0.9506, 0.9704] @5 0.9925 [0.9866, 0.9958] @10 0.9945 [0.9892, 0.9972] @30 0.9945 [0.9892, 0.9972] | 0.9758 | 0.9806 |

## Métricas a nivel de sección

| etapa | mitad | n | hit@1 @5 @10 @30 [Wilson 95 %] | MRR@10 | nDCG@10 |
|---|---|---|---|---|---|
| dense | all | n=3045 | @1 0.6230 [0.6056, 0.6400] @5 0.8920 [0.8804, 0.9025] @10 0.9323 [0.9229, 0.9407] @30 0.9521 [0.9439, 0.9591] | 0.7368 | 0.7850 |
| dense | selection | n=1582 | @1 0.6384 [0.6144, 0.6617] @5 0.8982 [0.8824, 0.9122] @10 0.9418 [0.9292, 0.9523] @30 0.9576 [0.9466, 0.9665] | 0.7498 | 0.7970 |
| dense | confirmation | n=1463 | @1 0.6063 [0.5810, 0.6310] @5 0.8852 [0.8678, 0.9005] @10 0.9221 [0.9072, 0.9347] @30 0.9460 [0.9332, 0.9565] | 0.7228 | 0.7720 |
| bm25 | all | n=3045 | @1 0.6062 [0.5888, 0.6234] @5 0.8598 [0.8470, 0.8717] @10 0.9061 [0.8952, 0.9159] @30 0.9369 [0.9277, 0.9450] | 0.7141 | 0.7612 |
| bm25 | selection | n=1582 | @1 0.6138 [0.5895, 0.6375] @5 0.8616 [0.8437, 0.8777] @10 0.9046 [0.8891, 0.9181] @30 0.9387 [0.9258, 0.9495] | 0.7196 | 0.7650 |
| bm25 | confirmation | n=1463 | @1 0.5981 [0.5727, 0.6229] @5 0.8578 [0.8390, 0.8748] @10 0.9077 [0.8918, 0.9215] @30 0.9351 [0.9213, 0.9466] | 0.7081 | 0.7570 |
| fusion | all | n=3045 | @1 0.6624 [0.6454, 0.6790] @5 0.9110 [0.9004, 0.9206] @10 0.9481 [0.9397, 0.9554] @30 0.9685 [0.9617, 0.9741] | 0.7691 | 0.8133 |
| fusion | selection | n=1582 | @1 0.6789 [0.6555, 0.7014] @5 0.9159 [0.9012, 0.9286] @10 0.9532 [0.9417, 0.9626] @30 0.9709 [0.9614, 0.9781] | 0.7808 | 0.8233 |
| fusion | confirmation | n=1463 | @1 0.6446 [0.6197, 0.6687] @5 0.9057 [0.8896, 0.9196] @10 0.9426 [0.9295, 0.9534] @30 0.9658 [0.9552, 0.9740] | 0.7564 | 0.8024 |
| rerank | all | n=3045 | @1 0.7241 [0.7080, 0.7397] @5 0.9383 [0.9291, 0.9463] @10 0.9524 [0.9442, 0.9594] @30 0.9524 [0.9442, 0.9594] | 0.8145 | 0.8490 |
| rerank | selection | n=1582 | @1 0.7307 [0.7083, 0.7520] @5 0.9412 [0.9285, 0.9518] @10 0.9551 [0.9438, 0.9643] @30 0.9551 [0.9438, 0.9643] | 0.8196 | 0.8535 |
| rerank | confirmation | n=1463 | @1 0.7170 [0.6934, 0.7395] @5 0.9351 [0.9213, 0.9466] @10 0.9494 [0.9370, 0.9595] @30 0.9494 [0.9370, 0.9595] | 0.8089 | 0.8441 |

Etapas: `dense` es solo vectores (bge-m3); `bm25` solo palabras (BM25);
`fusion` mezcla ambas con RRF y da 30 candidatos; `rerank` reordena esos
30 con el reordenador y se queda con 10. Por eso en `rerank` el @30 es
igual al @10, y `fusion@30` es el techo: lo que la fusión no trae entre
sus 30, el reordenador ya no lo puede subir.

## Desglose por origen y por tipo de pregunta

Origen (`source`): de qué se generó la pregunta (`text`, `text-image`,
`text-table` o `text-table-image`). Tipo (`query_type`): `extractive`
pide un dato literal; `abstractive` pide resumir o reformular. Solo
fusión (@1, @5, @10 y su techo @30) y reordenador (@1, @5, @10), con
todas las preguntas del grupo; las mitades están en el JSON.

### Nivel de sección, por `source`

| valor | n | fusion @1 @5 @10 @30 [Wilson] | rerank @1 @5 @10 [Wilson] |
|---|---|---|---|
| text | n=1914 | @1 0.7372 [0.7170, 0.7564] @5 0.9551 [0.9448, 0.9635] @10 0.9734 [0.9651, 0.9797] @30 0.9859 [0.9796, 0.9903] | @1 0.8046 [0.7862, 0.8217] @5 0.9676 [0.9587, 0.9746] @10 0.9754 [0.9675, 0.9815] |
| text-image | n=763 | @1 0.5203 [0.4849, 0.5556] @5 0.8139 [0.7847, 0.8399] @10 0.8899 [0.8657, 0.9102] @30 0.9292 [0.9088, 0.9454] | @1 0.5701 [0.5347, 0.6048] @5 0.8729 [0.8474, 0.8947] @10 0.9017 [0.8785, 0.9209] |
| text-table | n=148 | @1 0.5541 [0.4736, 0.6318] @5 0.8986 [0.8395, 0.9376] @10 0.9392 [0.8885, 0.9677] @30 0.9595 [0.9144, 0.9813] | @1 0.6757 [0.5966, 0.7458] @5 0.9392 [0.8885, 0.9677] @10 0.9459 [0.8970, 0.9724] |
| text-table-image | n=220 | @1 0.5773 [0.5112, 0.6407] @5 0.8727 [0.8222, 0.9105] @10 0.9364 [0.8960, 0.9617] @30 0.9591 [0.9241, 0.9783] | @1 0.5909 [0.5249, 0.6538] @5 0.9091 [0.8638, 0.9404] @10 0.9318 [0.8906, 0.9582] |

### Nivel de sección, por `query_type`

| valor | n | fusion @1 @5 @10 @30 [Wilson] | rerank @1 @5 @10 [Wilson] |
|---|---|---|---|
| abstractive | n=1793 | @1 0.5828 [0.5598, 0.6054] @5 0.8868 [0.8713, 0.9006] @10 0.9353 [0.9230, 0.9458] @30 0.9621 [0.9522, 0.9700] | @1 0.6520 [0.6296, 0.6737] @5 0.9219 [0.9086, 0.9335] @10 0.9414 [0.9296, 0.9514] |
| extractive | n=1252 | @1 0.7764 [0.7525, 0.7986] @5 0.9457 [0.9317, 0.9569] @10 0.9665 [0.9550, 0.9751] @30 0.9776 [0.9679, 0.9845] | @1 0.8275 [0.8056, 0.8474] @5 0.9617 [0.9495, 0.9710] @10 0.9681 [0.9568, 0.9765] |

### Nivel de documento, por `source`

| valor | n | fusion @1 @5 @10 @30 [Wilson] | rerank @1 @5 @10 [Wilson] |
|---|---|---|---|
| text | n=1914 | @1 0.9545 [0.9443, 0.9630] @5 0.9937 [0.9891, 0.9964] @10 0.9974 [0.9939, 0.9989] @30 1.0000 [0.9980, 1.0000] | @1 0.9775 [0.9699, 0.9833] @5 0.9969 [0.9932, 0.9986] @10 0.9984 [0.9954, 0.9995] |
| text-image | n=763 | @1 0.8860 [0.8615, 0.9066] @5 0.9659 [0.9505, 0.9766] @10 0.9830 [0.9711, 0.9900] @30 0.9921 [0.9830, 0.9964] | @1 0.9201 [0.8986, 0.9373] @5 0.9856 [0.9744, 0.9919] @10 0.9869 [0.9760, 0.9929] |
| text-table | n=148 | @1 0.9189 [0.8636, 0.9530] @5 0.9932 [0.9627, 0.9988] @10 1.0000 [0.9747, 1.0000] @30 1.0000 [0.9747, 1.0000] | @1 0.9527 [0.9056, 0.9769] @5 1.0000 [0.9747, 1.0000] @10 1.0000 [0.9747, 1.0000] |
| text-table-image | n=220 | @1 0.9318 [0.8906, 0.9582] @5 0.9909 [0.9675, 0.9975] @10 1.0000 [0.9828, 1.0000] @30 1.0000 [0.9828, 1.0000] | @1 0.9455 [0.9071, 0.9685] @5 0.9955 [0.9747, 0.9992] @10 0.9955 [0.9747, 0.9992] |

### Nivel de documento, por `query_type`

| valor | n | fusion @1 @5 @10 @30 [Wilson] | rerank @1 @5 @10 [Wilson] |
|---|---|---|---|
| abstractive | n=1793 | @1 0.9219 [0.9086, 0.9335] @5 0.9827 [0.9756, 0.9878] @10 0.9911 [0.9856, 0.9945] @30 0.9967 [0.9927, 0.9985] | @1 0.9492 [0.9381, 0.9585] @5 0.9911 [0.9856, 0.9945] @10 0.9927 [0.9876, 0.9958] |
| extractive | n=1252 | @1 0.9513 [0.9379, 0.9619] @5 0.9920 [0.9854, 0.9957] @10 0.9984 [0.9942, 0.9996] @30 1.0000 [0.9969, 1.0000] | @1 0.9744 [0.9641, 0.9818] @5 0.9984 [0.9942, 0.9996] @10 0.9992 [0.9955, 0.9999] |

## Aislamiento

El examen vive en el tenant A con el dueño o1; las copias marcadas viven
en el tenant B y en el tenant A con el dueño o2. Todas las preguntas
corren como A/o1 y ningún resultado puede traer puntos ajenos
(0 fugas, comprobado por tenant, dueño y marcador). Además se repiten 50 preguntas como B: B ve 1500 señuelos y 0 documentos de A (fugas de B: 0).

## Contaminación

Aviso: los artículos son de arXiv entre enero de 2024 y marzo de 2025
(por su número); solo 31 son de enero de 2024, antes de bge-m3
(2024-02). No consta que el modelo ni el reordenador vieran el conjunto
(no está en la lista de datos de ajuste de bge-m3). Aun así la cifra
puede estar influida por memoria del modelo, no solo por búsqueda.

## Coste

Ingesta: 1762.0 s; búsqueda: 927.4 s; latencia por pregunta p50 282.8 ms y p95 369.1 ms sobre este tamaño de índice (incluye las cuatro etapas); índice en disco: 1637578475 bytes (Qdrant desechable, borrado al terminar).
