# Examen de búsqueda Open RAGBench (2026-12-10)

HUMO (smoke): subconjunto recortado para probar el instrumento, no es el resultado final. El examen completo mide las 3.045 preguntas sobre los 1.000 artículos enteros.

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
Preguntas: 20 (8 de selección y 12 de confirmación); corpus: 70 artículos (50 sin ninguna pregunta).
Huella del corpus: `c48017453b156b66b25d76acb0f5c88dcde841e325aeda558086ce615dccb5f6`.
Señuelos: 20 artículos con pregunta copiados (solo sus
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
| dense | all | n=20 | @1 1.0000 [0.8389, 1.0000] @5 1.0000 [0.8389, 1.0000] @10 1.0000 [0.8389, 1.0000] @30 1.0000 [0.8389, 1.0000] | 1.0000 | 1.0000 |
| dense | selection | n=8 | @1 1.0000 [0.6756, 1.0000] @5 1.0000 [0.6756, 1.0000] @10 1.0000 [0.6756, 1.0000] @30 1.0000 [0.6756, 1.0000] | 1.0000 | 1.0000 |
| dense | confirmation | n=12 | @1 1.0000 [0.7575, 1.0000] @5 1.0000 [0.7575, 1.0000] @10 1.0000 [0.7575, 1.0000] @30 1.0000 [0.7575, 1.0000] | 1.0000 | 1.0000 |
| bm25 | all | n=20 | @1 0.9500 [0.7639, 0.9911] @5 0.9500 [0.7639, 0.9911] @10 0.9500 [0.7639, 0.9911] @30 1.0000 [0.8389, 1.0000] | 0.9500 | 0.9500 |
| bm25 | selection | n=8 | @1 1.0000 [0.6756, 1.0000] @5 1.0000 [0.6756, 1.0000] @10 1.0000 [0.6756, 1.0000] @30 1.0000 [0.6756, 1.0000] | 1.0000 | 1.0000 |
| bm25 | confirmation | n=12 | @1 0.9167 [0.6461, 0.9851] @5 0.9167 [0.6461, 0.9851] @10 0.9167 [0.6461, 0.9851] @30 1.0000 [0.7575, 1.0000] | 0.9167 | 0.9167 |
| fusion | all | n=20 | @1 1.0000 [0.8389, 1.0000] @5 1.0000 [0.8389, 1.0000] @10 1.0000 [0.8389, 1.0000] @30 1.0000 [0.8389, 1.0000] | 1.0000 | 1.0000 |
| fusion | selection | n=8 | @1 1.0000 [0.6756, 1.0000] @5 1.0000 [0.6756, 1.0000] @10 1.0000 [0.6756, 1.0000] @30 1.0000 [0.6756, 1.0000] | 1.0000 | 1.0000 |
| fusion | confirmation | n=12 | @1 1.0000 [0.7575, 1.0000] @5 1.0000 [0.7575, 1.0000] @10 1.0000 [0.7575, 1.0000] @30 1.0000 [0.7575, 1.0000] | 1.0000 | 1.0000 |
| rerank | all | n=20 | @1 1.0000 [0.8389, 1.0000] @5 1.0000 [0.8389, 1.0000] @10 1.0000 [0.8389, 1.0000] @30 1.0000 [0.8389, 1.0000] | 1.0000 | 1.0000 |
| rerank | selection | n=8 | @1 1.0000 [0.6756, 1.0000] @5 1.0000 [0.6756, 1.0000] @10 1.0000 [0.6756, 1.0000] @30 1.0000 [0.6756, 1.0000] | 1.0000 | 1.0000 |
| rerank | confirmation | n=12 | @1 1.0000 [0.7575, 1.0000] @5 1.0000 [0.7575, 1.0000] @10 1.0000 [0.7575, 1.0000] @30 1.0000 [0.7575, 1.0000] | 1.0000 | 1.0000 |

## Métricas a nivel de sección

| etapa | mitad | n | hit@1 @5 @10 @30 [Wilson 95 %] | MRR@10 | nDCG@10 |
|---|---|---|---|---|---|
| dense | all | n=20 | @1 0.7000 [0.4810, 0.8545] @5 0.9500 [0.7639, 0.9911] @10 0.9500 [0.7639, 0.9911] @30 0.9500 [0.7639, 0.9911] | 0.8167 | 0.8512 |
| dense | selection | n=8 | @1 0.7500 [0.4093, 0.9285] @5 1.0000 [0.6756, 1.0000] @10 1.0000 [0.6756, 1.0000] @30 1.0000 [0.6756, 1.0000] | 0.8750 | 0.9077 |
| dense | confirmation | n=12 | @1 0.6667 [0.3906, 0.8619] @5 0.9167 [0.6461, 0.9851] @10 0.9167 [0.6461, 0.9851] @30 0.9167 [0.6461, 0.9851] | 0.7778 | 0.8135 |
| bm25 | all | n=20 | @1 0.8000 [0.5840, 0.9193] @5 0.9000 [0.6990, 0.9721] @10 0.9000 [0.6990, 0.9721] @30 0.9500 [0.7639, 0.9911] | 0.8417 | 0.8565 |
| bm25 | selection | n=8 | @1 0.8750 [0.5291, 0.9776] @5 1.0000 [0.6756, 1.0000] @10 1.0000 [0.6756, 1.0000] @30 1.0000 [0.6756, 1.0000] | 0.9375 | 0.9539 |
| bm25 | confirmation | n=12 | @1 0.7500 [0.4677, 0.9111] @5 0.8333 [0.5520, 0.9530] @10 0.8333 [0.5520, 0.9530] @30 0.9167 [0.6461, 0.9851] | 0.7778 | 0.7917 |
| fusion | all | n=20 | @1 0.8500 [0.6396, 0.9476] @5 0.9500 [0.7639, 0.9911] @10 0.9500 [0.7639, 0.9911] @30 0.9500 [0.7639, 0.9911] | 0.8917 | 0.9065 |
| fusion | selection | n=8 | @1 0.8750 [0.5291, 0.9776] @5 1.0000 [0.6756, 1.0000] @10 1.0000 [0.6756, 1.0000] @30 1.0000 [0.6756, 1.0000] | 0.9375 | 0.9539 |
| fusion | confirmation | n=12 | @1 0.8333 [0.5520, 0.9530] @5 0.9167 [0.6461, 0.9851] @10 0.9167 [0.6461, 0.9851] @30 0.9167 [0.6461, 0.9851] | 0.8611 | 0.8750 |
| rerank | all | n=20 | @1 0.8500 [0.6396, 0.9476] @5 0.9500 [0.7639, 0.9911] @10 0.9500 [0.7639, 0.9911] @30 0.9500 [0.7639, 0.9911] | 0.9000 | 0.9131 |
| rerank | selection | n=8 | @1 0.8750 [0.5291, 0.9776] @5 1.0000 [0.6756, 1.0000] @10 1.0000 [0.6756, 1.0000] @30 1.0000 [0.6756, 1.0000] | 0.9375 | 0.9539 |
| rerank | confirmation | n=12 | @1 0.8333 [0.5520, 0.9530] @5 0.9167 [0.6461, 0.9851] @10 0.9167 [0.6461, 0.9851] @30 0.9167 [0.6461, 0.9851] | 0.8750 | 0.8859 |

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
| text | n=15 | @1 0.8667 [0.6212, 0.9626] @5 0.9333 [0.7018, 0.9881] @10 0.9333 [0.7018, 0.9881] @30 0.9333 [0.7018, 0.9881] | @1 0.9333 [0.7018, 0.9881] @5 0.9333 [0.7018, 0.9881] @10 0.9333 [0.7018, 0.9881] |
| text-image | n=3 | @1 1.0000 [0.4385, 1.0000] @5 1.0000 [0.4385, 1.0000] @10 1.0000 [0.4385, 1.0000] @30 1.0000 [0.4385, 1.0000] | @1 0.6667 [0.2077, 0.9385] @5 1.0000 [0.4385, 1.0000] @10 1.0000 [0.4385, 1.0000] |
| text-table | n=1 | @1 0.0000 [0.0000, 0.7935] @5 1.0000 [0.2065, 1.0000] @10 1.0000 [0.2065, 1.0000] @30 1.0000 [0.2065, 1.0000] | @1 0.0000 [0.0000, 0.7935] @5 1.0000 [0.2065, 1.0000] @10 1.0000 [0.2065, 1.0000] |
| text-table-image | n=1 | @1 1.0000 [0.2065, 1.0000] @5 1.0000 [0.2065, 1.0000] @10 1.0000 [0.2065, 1.0000] @30 1.0000 [0.2065, 1.0000] | @1 1.0000 [0.2065, 1.0000] @5 1.0000 [0.2065, 1.0000] @10 1.0000 [0.2065, 1.0000] |

### Nivel de sección, por `query_type`

| valor | n | fusion @1 @5 @10 @30 [Wilson] | rerank @1 @5 @10 [Wilson] |
|---|---|---|---|
| abstractive | n=10 | @1 0.8000 [0.4902, 0.9433] @5 1.0000 [0.7225, 1.0000] @10 1.0000 [0.7225, 1.0000] @30 1.0000 [0.7225, 1.0000] | @1 0.8000 [0.4902, 0.9433] @5 1.0000 [0.7225, 1.0000] @10 1.0000 [0.7225, 1.0000] |
| extractive | n=10 | @1 0.9000 [0.5958, 0.9821] @5 0.9000 [0.5958, 0.9821] @10 0.9000 [0.5958, 0.9821] @30 0.9000 [0.5958, 0.9821] | @1 0.9000 [0.5958, 0.9821] @5 0.9000 [0.5958, 0.9821] @10 0.9000 [0.5958, 0.9821] |

### Nivel de documento, por `source`

| valor | n | fusion @1 @5 @10 @30 [Wilson] | rerank @1 @5 @10 [Wilson] |
|---|---|---|---|
| text | n=15 | @1 1.0000 [0.7961, 1.0000] @5 1.0000 [0.7961, 1.0000] @10 1.0000 [0.7961, 1.0000] @30 1.0000 [0.7961, 1.0000] | @1 1.0000 [0.7961, 1.0000] @5 1.0000 [0.7961, 1.0000] @10 1.0000 [0.7961, 1.0000] |
| text-image | n=3 | @1 1.0000 [0.4385, 1.0000] @5 1.0000 [0.4385, 1.0000] @10 1.0000 [0.4385, 1.0000] @30 1.0000 [0.4385, 1.0000] | @1 1.0000 [0.4385, 1.0000] @5 1.0000 [0.4385, 1.0000] @10 1.0000 [0.4385, 1.0000] |
| text-table | n=1 | @1 1.0000 [0.2065, 1.0000] @5 1.0000 [0.2065, 1.0000] @10 1.0000 [0.2065, 1.0000] @30 1.0000 [0.2065, 1.0000] | @1 1.0000 [0.2065, 1.0000] @5 1.0000 [0.2065, 1.0000] @10 1.0000 [0.2065, 1.0000] |
| text-table-image | n=1 | @1 1.0000 [0.2065, 1.0000] @5 1.0000 [0.2065, 1.0000] @10 1.0000 [0.2065, 1.0000] @30 1.0000 [0.2065, 1.0000] | @1 1.0000 [0.2065, 1.0000] @5 1.0000 [0.2065, 1.0000] @10 1.0000 [0.2065, 1.0000] |

### Nivel de documento, por `query_type`

| valor | n | fusion @1 @5 @10 @30 [Wilson] | rerank @1 @5 @10 [Wilson] |
|---|---|---|---|
| abstractive | n=10 | @1 1.0000 [0.7225, 1.0000] @5 1.0000 [0.7225, 1.0000] @10 1.0000 [0.7225, 1.0000] @30 1.0000 [0.7225, 1.0000] | @1 1.0000 [0.7225, 1.0000] @5 1.0000 [0.7225, 1.0000] @10 1.0000 [0.7225, 1.0000] |
| extractive | n=10 | @1 1.0000 [0.7225, 1.0000] @5 1.0000 [0.7225, 1.0000] @10 1.0000 [0.7225, 1.0000] @30 1.0000 [0.7225, 1.0000] | @1 1.0000 [0.7225, 1.0000] @5 1.0000 [0.7225, 1.0000] @10 1.0000 [0.7225, 1.0000] |

## Aislamiento

El examen vive en el tenant A con el dueño o1; las copias marcadas viven
en el tenant B y en el tenant A con el dueño o2. Todas las preguntas
corren como A/o1 y ningún resultado puede traer puntos ajenos
(0 fugas, comprobado por tenant, dueño y marcador). Además se repiten 20 preguntas como B: B ve 600 señuelos y 0 documentos de A (fugas de B: 0).

## Contaminación

Aviso: los artículos son de arXiv entre enero de 2024 y marzo de 2025
(por su número); solo 31 son de enero de 2024, antes de bge-m3
(2024-02). No consta que el modelo ni el reordenador vieran el conjunto
(no está en la lista de datos de ajuste de bge-m3). Aun así la cifra
puede estar influida por memoria del modelo, no solo por búsqueda.

## Coste

Ingesta: 117.2 s; búsqueda: 8.6 s; latencia por pregunta p50 291.5 ms y p95 1207.7 ms sobre este tamaño de índice (incluye las cuatro etapas); índice en disco: 1117347260 bytes (Qdrant desechable, borrado al terminar).
