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
Dispositivo: cuda (NVIDIA GeForce RTX 5080); commit 7c6b86192e7dd1e29c290128b02f6a335dcbf413.
Modelos: {'dense': ['BAAI/bge-m3', '5617a9f61b028005a4858fdac845db406aefb181'], 'sparse': ['Qdrant/bm25', '22b8d2af71a76161e18dd432d2cee0eefa66e412'], 'reranker': ['BAAI/bge-reranker-v2-m3', '953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e']}.

Texto de cada artículo: título delante de la sección 0; cada tabla
Markdown en el sitio de su marcador; los marcadores de imagen se quitan
(un buscador de texto no ve imágenes); dos saltos de línea entre
secciones. Tres artículos de ruido no traen secciones: entra su resumen.

## Métricas a nivel de documento (artículo)

| etapa | mitad | n | hit@1 @5 @10 @30 [Wilson 95 %] | MRR@10 | nDCG@10 |
|---|---|---|---|---|---|
| dense | all | n=3045 | @1 0.9166 [0.9062, 0.9259] @5 0.9783 [0.9725, 0.9829] @10 0.9869 [0.9822, 0.9903] @30 0.9928 [0.9891, 0.9952] | 0.9441 | 0.9547 |
| dense | selection | n=1582 | @1 0.9166 [0.9019, 0.9292] @5 0.9772 [0.9687, 0.9835] @10 0.9886 [0.9821, 0.9928] @30 0.9930 [0.9876, 0.9961] | 0.9440 | 0.9550 |
| dense | confirmation | n=1463 | @1 0.9166 [0.9013, 0.9297] @5 0.9795 [0.9709, 0.9856] @10 0.9850 [0.9773, 0.9900] @30 0.9925 [0.9866, 0.9958] | 0.9441 | 0.9543 |
| bm25 | all | n=3045 | @1 0.8936 [0.8821, 0.9041] @5 0.9655 [0.9584, 0.9714] @10 0.9780 [0.9722, 0.9826] @30 0.9898 [0.9856, 0.9928] | 0.9249 | 0.9380 |
| bm25 | selection | n=1582 | @1 0.9001 [0.8844, 0.9139] @5 0.9671 [0.9572, 0.9748] @10 0.9779 [0.9694, 0.9840] @30 0.9905 [0.9844, 0.9942] | 0.9283 | 0.9405 |
| bm25 | confirmation | n=1463 | @1 0.8865 [0.8693, 0.9018] @5 0.9638 [0.9529, 0.9722] @10 0.9781 [0.9693, 0.9845] @30 0.9891 [0.9823, 0.9933] | 0.9213 | 0.9353 |
| fusion | all | n=3045 | @1 0.9300 [0.9204, 0.9386] @5 0.9878 [0.9833, 0.9912] @10 0.9938 [0.9903, 0.9960] @30 0.9977 [0.9953, 0.9989] | 0.9571 | 0.9663 |
| fusion | selection | n=1582 | @1 0.9330 [0.9196, 0.9443] @5 0.9874 [0.9806, 0.9918] @10 0.9918 [0.9860, 0.9952] @30 0.9975 [0.9935, 0.9990] | 0.9582 | 0.9667 |
| fusion | confirmation | n=1463 | @1 0.9269 [0.9124, 0.9391] @5 0.9884 [0.9815, 0.9927] @10 0.9959 [0.9911, 0.9981] @30 0.9979 [0.9940, 0.9993] | 0.9559 | 0.9660 |
| rerank | all | n=3045 | @1 0.9586 [0.9509, 0.9651] @5 0.9934 [0.9899, 0.9957] @10 0.9947 [0.9915, 0.9968] @30 0.9947 [0.9915, 0.9968] | 0.9746 | 0.9797 |
| rerank | selection | n=1582 | @1 0.9564 [0.9452, 0.9654] @5 0.9943 [0.9892, 0.9970] @10 0.9949 [0.9901, 0.9974] @30 0.9949 [0.9901, 0.9974] | 0.9738 | 0.9792 |
| rerank | confirmation | n=1463 | @1 0.9610 [0.9499, 0.9698] @5 0.9925 [0.9866, 0.9958] @10 0.9945 [0.9892, 0.9972] @30 0.9945 [0.9892, 0.9972] | 0.9755 | 0.9803 |

## Métricas a nivel de sección

| etapa | mitad | n | hit@1 @5 @10 @30 [Wilson 95 %] | MRR@10 | nDCG@10 |
|---|---|---|---|---|---|
| dense | all | n=3045 | @1 0.6194 [0.6020, 0.6365] @5 0.8883 [0.8767, 0.8990] @10 0.9304 [0.9208, 0.9389] @30 0.9494 [0.9411, 0.9567] | 0.7336 | 0.7820 |
| dense | selection | n=1582 | @1 0.6327 [0.6087, 0.6561] @5 0.8925 [0.8763, 0.9069] @10 0.9393 [0.9265, 0.9501] @30 0.9539 [0.9424, 0.9631] | 0.7447 | 0.7925 |
| dense | confirmation | n=1463 | @1 0.6049 [0.5796, 0.6297] @5 0.8838 [0.8664, 0.8992] @10 0.9207 [0.9057, 0.9335] @30 0.9446 [0.9317, 0.9552] | 0.7216 | 0.7707 |
| bm25 | all | n=3045 | @1 0.6082 [0.5907, 0.6254] @5 0.8598 [0.8470, 0.8717] @10 0.9061 [0.8952, 0.9159] @30 0.9369 [0.9277, 0.9450] | 0.7150 | 0.7619 |
| bm25 | selection | n=1582 | @1 0.6188 [0.5946, 0.6425] @5 0.8616 [0.8437, 0.8777] @10 0.9046 [0.8891, 0.9181] @30 0.9387 [0.9258, 0.9495] | 0.7221 | 0.7668 |
| bm25 | confirmation | n=1463 | @1 0.5967 [0.5714, 0.6216] @5 0.8578 [0.8390, 0.8748] @10 0.9077 [0.8918, 0.9215] @30 0.9351 [0.9213, 0.9466] | 0.7074 | 0.7565 |
| fusion | all | n=3045 | @1 0.6562 [0.6391, 0.6728] @5 0.9103 [0.8997, 0.9200] @10 0.9484 [0.9400, 0.9557] @30 0.9675 [0.9606, 0.9732] | 0.7659 | 0.8110 |
| fusion | selection | n=1582 | @1 0.6732 [0.6497, 0.6959] @5 0.9134 [0.8985, 0.9263] @10 0.9526 [0.9410, 0.9620] @30 0.9690 [0.9593, 0.9765] | 0.7778 | 0.8209 |
| fusion | confirmation | n=1463 | @1 0.6377 [0.6128, 0.6620] @5 0.9070 [0.8911, 0.9209] @10 0.9440 [0.9310, 0.9546] @30 0.9658 [0.9552, 0.9740] | 0.7530 | 0.8003 |
| rerank | all | n=3045 | @1 0.7228 [0.7067, 0.7384] @5 0.9376 [0.9284, 0.9457] @10 0.9517 [0.9435, 0.9588] @30 0.9517 [0.9435, 0.9588] | 0.8137 | 0.8483 |
| rerank | selection | n=1582 | @1 0.7295 [0.7070, 0.7508] @5 0.9399 [0.9271, 0.9506] @10 0.9539 [0.9424, 0.9631] @30 0.9539 [0.9424, 0.9631] | 0.8186 | 0.8525 |
| rerank | confirmation | n=1463 | @1 0.7157 [0.6920, 0.7382] @5 0.9351 [0.9213, 0.9466] @10 0.9494 [0.9370, 0.9595] @30 0.9494 [0.9370, 0.9595] | 0.8083 | 0.8436 |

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
| text | n=1914 | @1 0.7309 [0.7106, 0.7503] @5 0.9551 [0.9448, 0.9635] @10 0.9728 [0.9645, 0.9792] @30 0.9859 [0.9796, 0.9903] | @1 0.8046 [0.7862, 0.8217] @5 0.9676 [0.9587, 0.9746] @10 0.9754 [0.9675, 0.9815] |
| text-image | n=763 | @1 0.5138 [0.4783, 0.5491] @5 0.8100 [0.7806, 0.8362] @10 0.8925 [0.8686, 0.9126] @30 0.9253 [0.9044, 0.9419] | @1 0.5675 [0.5321, 0.6022] @5 0.8702 [0.8445, 0.8923] @10 0.8991 [0.8757, 0.9185] |
| text-table | n=148 | @1 0.5608 [0.4803, 0.6382] @5 0.8986 [0.8395, 0.9376] @10 0.9392 [0.8885, 0.9677] @30 0.9595 [0.9144, 0.9813] | @1 0.6689 [0.5897, 0.7396] @5 0.9392 [0.8885, 0.9677] @10 0.9459 [0.8970, 0.9724] |
| text-table-image | n=220 | @1 0.5636 [0.4976, 0.6275] @5 0.8773 [0.8273, 0.9143] @10 0.9364 [0.8960, 0.9617] @30 0.9591 [0.9241, 0.9783] | @1 0.5864 [0.5203, 0.6494] @5 0.9091 [0.8638, 0.9404] @10 0.9318 [0.8906, 0.9582] |

### Nivel de sección, por `query_type`

| valor | n | fusion @1 @5 @10 @30 [Wilson] | rerank @1 @5 @10 [Wilson] |
|---|---|---|---|
| abstractive | n=1793 | @1 0.5761 [0.5531, 0.5988] @5 0.8868 [0.8713, 0.9006] @10 0.9364 [0.9242, 0.9468] @30 0.9604 [0.9503, 0.9685] | @1 0.6497 [0.6274, 0.6715] @5 0.9208 [0.9074, 0.9324] @10 0.9403 [0.9284, 0.9504] |
| extractive | n=1252 | @1 0.7708 [0.7467, 0.7932] @5 0.9441 [0.9300, 0.9555] @10 0.9657 [0.9541, 0.9744] @30 0.9776 [0.9679, 0.9845] | @1 0.8275 [0.8056, 0.8474] @5 0.9617 [0.9495, 0.9710] @10 0.9681 [0.9568, 0.9765] |

### Nivel de documento, por `source`

| valor | n | fusion @1 @5 @10 @30 [Wilson] | rerank @1 @5 @10 [Wilson] |
|---|---|---|---|
| text | n=1914 | @1 0.9514 [0.9408, 0.9602] @5 0.9948 [0.9904, 0.9972] @10 0.9969 [0.9932, 0.9986] @30 1.0000 [0.9980, 1.0000] | @1 0.9775 [0.9699, 0.9833] @5 0.9969 [0.9932, 0.9986] @10 0.9984 [0.9954, 0.9995] |
| text-image | n=763 | @1 0.8781 [0.8530, 0.8995] @5 0.9672 [0.9521, 0.9777] @10 0.9830 [0.9711, 0.9900] @30 0.9908 [0.9812, 0.9955] | @1 0.9187 [0.8972, 0.9361] @5 0.9830 [0.9711, 0.9900] @10 0.9843 [0.9727, 0.9910] |
| text-table | n=148 | @1 0.9189 [0.8636, 0.9530] @5 0.9932 [0.9627, 0.9988] @10 1.0000 [0.9747, 1.0000] @30 1.0000 [0.9747, 1.0000] | @1 0.9459 [0.8970, 0.9724] @5 1.0000 [0.9747, 1.0000] @10 1.0000 [0.9747, 1.0000] |
| text-table-image | n=220 | @1 0.9318 [0.8906, 0.9582] @5 0.9955 [0.9747, 0.9992] @10 1.0000 [0.9828, 1.0000] @30 1.0000 [0.9828, 1.0000] | @1 0.9409 [0.9015, 0.9651] @5 0.9955 [0.9747, 0.9992] @10 0.9955 [0.9747, 0.9992] |

### Nivel de documento, por `query_type`

| valor | n | fusion @1 @5 @10 @30 [Wilson] | rerank @1 @5 @10 [Wilson] |
|---|---|---|---|
| abstractive | n=1793 | @1 0.9202 [0.9068, 0.9319] @5 0.9844 [0.9775, 0.9892] @10 0.9911 [0.9856, 0.9945] @30 0.9961 [0.9920, 0.9981] | @1 0.9476 [0.9363, 0.9570] @5 0.9900 [0.9842, 0.9936] @10 0.9916 [0.9862, 0.9949] |
| extractive | n=1252 | @1 0.9441 [0.9300, 0.9555] @5 0.9928 [0.9864, 0.9962] @10 0.9976 [0.9930, 0.9992] @30 1.0000 [0.9969, 1.0000] | @1 0.9744 [0.9641, 0.9818] @5 0.9984 [0.9942, 0.9996] @10 0.9992 [0.9955, 0.9999] |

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

Ingesta: 1759.0 s; búsqueda: 929.6 s; latencia por pregunta p50 283.4 ms y p95 368.7 ms sobre este tamaño de índice (incluye las cuatro etapas); índice en disco: 1637248840 bytes (Qdrant desechable, borrado al terminar).
