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
Dispositivo: cuda (NVIDIA GeForce RTX 5080); commit fd835ded1ea3e7636e532e61b56b6b966dbc27a3.
Modelos: {'dense': ['BAAI/bge-m3', '5617a9f61b028005a4858fdac845db406aefb181'], 'sparse': ['Qdrant/bm25', '22b8d2af71a76161e18dd432d2cee0eefa66e412'], 'reranker': ['BAAI/bge-reranker-v2-m3', '953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e']}.

Texto de cada artículo: título delante de la sección 0; cada tabla
Markdown en el sitio de su marcador; los marcadores de imagen se quitan
(un buscador de texto no ve imágenes); dos saltos de línea entre
secciones. Tres artículos de ruido no traen secciones: entra su resumen.

## Métricas a nivel de documento (artículo)

| etapa | mitad | n | hit@1 @5 @10 @30 [Wilson 95 %] | MRR@10 | nDCG@10 |
|---|---|---|---|---|---|
| dense | all | n=3045 | @1 0.9189 [0.9087, 0.9281] @5 0.9810 [0.9755, 0.9852] @10 0.9888 [0.9844, 0.9920] @30 0.9947 [0.9915, 0.9968] | 0.9460 | 0.9566 |
| dense | selection | n=1582 | @1 0.9216 [0.9073, 0.9339] @5 0.9817 [0.9738, 0.9872] @10 0.9912 [0.9852, 0.9947] @30 0.9956 [0.9909, 0.9979] | 0.9483 | 0.9588 |
| dense | confirmation | n=1463 | @1 0.9159 [0.9006, 0.9291] @5 0.9802 [0.9717, 0.9862] @10 0.9863 [0.9790, 0.9911] @30 0.9938 [0.9883, 0.9968] | 0.9436 | 0.9542 |
| bm25 | all | n=3045 | @1 0.8913 [0.8797, 0.9019] @5 0.9655 [0.9584, 0.9714] @10 0.9780 [0.9722, 0.9826] @30 0.9898 [0.9856, 0.9928] | 0.9238 | 0.9371 |
| bm25 | selection | n=1582 | @1 0.8957 [0.8797, 0.9098] @5 0.9671 [0.9572, 0.9748] @10 0.9779 [0.9694, 0.9840] @30 0.9905 [0.9844, 0.9942] | 0.9261 | 0.9388 |
| bm25 | confirmation | n=1463 | @1 0.8865 [0.8693, 0.9018] @5 0.9638 [0.9529, 0.9722] @10 0.9781 [0.9693, 0.9845] @30 0.9891 [0.9823, 0.9933] | 0.9213 | 0.9353 |
| fusion | all | n=3045 | @1 0.9287 [0.9190, 0.9373] @5 0.9872 [0.9825, 0.9906] @10 0.9938 [0.9903, 0.9960] @30 0.9974 [0.9948, 0.9987] | 0.9562 | 0.9657 |
| fusion | selection | n=1582 | @1 0.9324 [0.9189, 0.9437] @5 0.9874 [0.9806, 0.9918] @10 0.9924 [0.9868, 0.9957] @30 0.9975 [0.9935, 0.9990] | 0.9579 | 0.9666 |
| fusion | confirmation | n=1463 | @1 0.9248 [0.9102, 0.9372] @5 0.9870 [0.9798, 0.9917] @10 0.9952 [0.9902, 0.9977] @30 0.9973 [0.9930, 0.9989] | 0.9544 | 0.9646 |
| rerank | all | n=3045 | @1 0.9576 [0.9499, 0.9642] @5 0.9934 [0.9899, 0.9957] @10 0.9947 [0.9915, 0.9968] @30 0.9947 [0.9915, 0.9968] | 0.9740 | 0.9793 |
| rerank | selection | n=1582 | @1 0.9564 [0.9452, 0.9654] @5 0.9943 [0.9892, 0.9970] @10 0.9949 [0.9901, 0.9974] @30 0.9949 [0.9901, 0.9974] | 0.9736 | 0.9791 |
| rerank | confirmation | n=1463 | @1 0.9590 [0.9476, 0.9680] @5 0.9925 [0.9866, 0.9958] @10 0.9945 [0.9892, 0.9972] @30 0.9945 [0.9892, 0.9972] | 0.9744 | 0.9795 |

## Métricas a nivel de sección

| etapa | mitad | n | hit@1 @5 @10 @30 [Wilson 95 %] | MRR@10 | nDCG@10 |
|---|---|---|---|---|---|
| dense | all | n=3045 | @1 0.6217 [0.6043, 0.6387] @5 0.8897 [0.8780, 0.9003] @10 0.9314 [0.9218, 0.9398] @30 0.9498 [0.9414, 0.9570] | 0.7351 | 0.7834 |
| dense | selection | n=1582 | @1 0.6372 [0.6132, 0.6605] @5 0.8957 [0.8797, 0.9098] @10 0.9412 [0.9285, 0.9518] @30 0.9545 [0.9431, 0.9637] | 0.7481 | 0.7955 |
| dense | confirmation | n=1463 | @1 0.6049 [0.5796, 0.6297] @5 0.8831 [0.8656, 0.8986] @10 0.9207 [0.9057, 0.9335] @30 0.9446 [0.9317, 0.9552] | 0.7210 | 0.7703 |
| bm25 | all | n=3045 | @1 0.6059 [0.5884, 0.6231] @5 0.8601 [0.8473, 0.8720] @10 0.9061 [0.8952, 0.9159] @30 0.9369 [0.9277, 0.9450] | 0.7139 | 0.7611 |
| bm25 | selection | n=1582 | @1 0.6131 [0.5889, 0.6368] @5 0.8616 [0.8437, 0.8777] @10 0.9046 [0.8891, 0.9181] @30 0.9387 [0.9258, 0.9495] | 0.7193 | 0.7648 |
| bm25 | confirmation | n=1463 | @1 0.5981 [0.5727, 0.6229] @5 0.8585 [0.8397, 0.8754] @10 0.9077 [0.8918, 0.9215] @30 0.9351 [0.9213, 0.9466] | 0.7081 | 0.7570 |
| fusion | all | n=3045 | @1 0.6522 [0.6351, 0.6689] @5 0.9107 [0.9000, 0.9203] @10 0.9491 [0.9407, 0.9564] @30 0.9678 [0.9609, 0.9735] | 0.7638 | 0.8096 |
| fusion | selection | n=1582 | @1 0.6694 [0.6458, 0.6922] @5 0.9140 [0.8992, 0.9269] @10 0.9539 [0.9424, 0.9631] @30 0.9697 [0.9600, 0.9770] | 0.7757 | 0.8197 |
| fusion | confirmation | n=1463 | @1 0.6336 [0.6086, 0.6579] @5 0.9070 [0.8911, 0.9209] @10 0.9440 [0.9310, 0.9546] @30 0.9658 [0.9552, 0.9740] | 0.7509 | 0.7987 |
| rerank | all | n=3045 | @1 0.7222 [0.7060, 0.7378] @5 0.9376 [0.9284, 0.9457] @10 0.9514 [0.9432, 0.9585] @30 0.9514 [0.9432, 0.9585] | 0.8132 | 0.8478 |
| rerank | selection | n=1582 | @1 0.7301 [0.7077, 0.7514] @5 0.9399 [0.9271, 0.9506] @10 0.9532 [0.9417, 0.9626] @30 0.9532 [0.9417, 0.9626] | 0.8187 | 0.8524 |
| rerank | confirmation | n=1463 | @1 0.7136 [0.6899, 0.7362] @5 0.9351 [0.9213, 0.9466] @10 0.9494 [0.9370, 0.9595] @30 0.9494 [0.9370, 0.9595] | 0.8072 | 0.8429 |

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
| text | n=1914 | @1 0.7288 [0.7085, 0.7483] @5 0.9545 [0.9443, 0.9630] @10 0.9734 [0.9651, 0.9797] @30 0.9859 [0.9796, 0.9903] | @1 0.8041 [0.7857, 0.8212] @5 0.9676 [0.9587, 0.9746] @10 0.9749 [0.9669, 0.9810] |
| text-image | n=763 | @1 0.5059 [0.4705, 0.5413] @5 0.8139 [0.7847, 0.8399] @10 0.8912 [0.8671, 0.9114] @30 0.9266 [0.9059, 0.9430] | @1 0.5675 [0.5321, 0.6022] @5 0.8702 [0.8445, 0.8923] @10 0.8991 [0.8757, 0.9185] |
| text-table | n=148 | @1 0.5676 [0.4870, 0.6447] @5 0.8986 [0.8395, 0.9376] @10 0.9459 [0.8970, 0.9724] @30 0.9595 [0.9144, 0.9813] | @1 0.6622 [0.5827, 0.7334] @5 0.9392 [0.8885, 0.9677] @10 0.9459 [0.8970, 0.9724] |
| text-table-image | n=220 | @1 0.5500 [0.4840, 0.6143] @5 0.8727 [0.8222, 0.9105] @10 0.9409 [0.9015, 0.9651] @30 0.9591 [0.9241, 0.9783] | @1 0.5864 [0.5203, 0.6494] @5 0.9091 [0.8638, 0.9404] @10 0.9318 [0.8906, 0.9582] |

### Nivel de sección, por `query_type`

| valor | n | fusion @1 @5 @10 @30 [Wilson] | rerank @1 @5 @10 [Wilson] |
|---|---|---|---|
| abstractive | n=1793 | @1 0.5717 [0.5486, 0.5944] @5 0.8873 [0.8719, 0.9012] @10 0.9370 [0.9248, 0.9473] @30 0.9610 [0.9510, 0.9690] | @1 0.6486 [0.6262, 0.6704] @5 0.9208 [0.9074, 0.9324] @10 0.9398 [0.9278, 0.9499] |
| extractive | n=1252 | @1 0.7676 [0.7434, 0.7901] @5 0.9441 [0.9300, 0.9555] @10 0.9665 [0.9550, 0.9751] @30 0.9776 [0.9679, 0.9845] | @1 0.8275 [0.8056, 0.8474] @5 0.9617 [0.9495, 0.9710] @10 0.9681 [0.9568, 0.9765] |

### Nivel de documento, por `source`

| valor | n | fusion @1 @5 @10 @30 [Wilson] | rerank @1 @5 @10 [Wilson] |
|---|---|---|---|
| text | n=1914 | @1 0.9530 [0.9426, 0.9616] @5 0.9943 [0.9897, 0.9968] @10 0.9974 [0.9939, 0.9989] @30 1.0000 [0.9980, 1.0000] | @1 0.9770 [0.9693, 0.9828] @5 0.9969 [0.9932, 0.9986] @10 0.9984 [0.9954, 0.9995] |
| text-image | n=763 | @1 0.8716 [0.8459, 0.8935] @5 0.9672 [0.9521, 0.9777] @10 0.9817 [0.9694, 0.9890] @30 0.9895 [0.9794, 0.9947] | @1 0.9187 [0.8972, 0.9361] @5 0.9830 [0.9711, 0.9900] @10 0.9843 [0.9727, 0.9910] |
| text-table | n=148 | @1 0.9324 [0.8801, 0.9629] @5 0.9932 [0.9627, 0.9988] @10 1.0000 [0.9747, 1.0000] @30 1.0000 [0.9747, 1.0000] | @1 0.9459 [0.8970, 0.9724] @5 1.0000 [0.9747, 1.0000] @10 1.0000 [0.9747, 1.0000] |
| text-table-image | n=220 | @1 0.9136 [0.8691, 0.9440] @5 0.9909 [0.9675, 0.9975] @10 1.0000 [0.9828, 1.0000] @30 1.0000 [0.9828, 1.0000] | @1 0.9318 [0.8906, 0.9582] @5 0.9955 [0.9747, 0.9992] @10 0.9955 [0.9747, 0.9992] |

### Nivel de documento, por `query_type`

| valor | n | fusion @1 @5 @10 @30 [Wilson] | rerank @1 @5 @10 [Wilson] |
|---|---|---|---|
| abstractive | n=1793 | @1 0.9152 [0.9014, 0.9272] @5 0.9838 [0.9769, 0.9887] @10 0.9905 [0.9849, 0.9941] @30 0.9955 [0.9912, 0.9977] | @1 0.9459 [0.9344, 0.9555] @5 0.9900 [0.9842, 0.9936] @10 0.9916 [0.9862, 0.9949] |
| extractive | n=1252 | @1 0.9481 [0.9344, 0.9591] @5 0.9920 [0.9854, 0.9957] @10 0.9984 [0.9942, 0.9996] @30 1.0000 [0.9969, 1.0000] | @1 0.9744 [0.9641, 0.9818] @5 0.9984 [0.9942, 0.9996] @10 0.9992 [0.9955, 0.9999] |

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

Ingesta: 1760.2 s; búsqueda: 932.5 s; latencia por pregunta p50 284.9 ms y p95 370.1 ms sobre este tamaño de índice (incluye las cuatro etapas); índice en disco: 1635474343 bytes (Qdrant desechable, borrado al terminar).
