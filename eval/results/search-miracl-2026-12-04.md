# Examen de búsqueda MIRACL-es (2026-12-04)

Examen completo: las 648 consultas de `dev` sobre 333.333 pasajes.

El examen pregunta al buscador con preguntas reales en español y comprueba
si el pasaje que las responde (juzgado por personas) sale entre los primeros
resultados. Ningún LLM crea etiquetas ni decide nada: la respuesta correcta
sale de los juicios del conjunto y la nota la calcula un programa.

Términos: `recall@k` es la parte de preguntas con algún relevante entre los
k primeros; `MRR@10` premia que el primer acierto salga arriba (media de
1/posición hasta el puesto 10); `nDCG@10` pesa además la nota de relevancia
y la posición (1 es perfecto). El intervalo de Wilson (95 %) dice entre qué
valores puede estar el recall real con las preguntas medidas. Cada consulta
cae en selección o en confirmación por el hash de su id.

## Alcance

Conjunto: MIRACL-es `dev` (solo `dev`: el `train` lo vio bge-m3 al entrenarse).
Idioma: español (las cifras van con las de español).
Consultas: 648; corpus: 333333 pasajes (330357 distractores con semilla 20261204).
Señuelos: 200 copias marcadas en otro tenant y otro dueño.
Dispositivo: cuda (NVIDIA GeForce RTX 5080); commit c5cf6480067baf13cbadb09a2b4d3601d97c9a1b.
Modelos: {'dense': ['BAAI/bge-m3', '5617a9f61b028005a4858fdac845db406aefb181'], 'sparse': ['Qdrant/bm25', '22b8d2af71a76161e18dd432d2cee0eefa66e412'], 'reranker': ['BAAI/bge-reranker-v2-m3', '953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e']}.

## Métricas por etapa y mitad

| etapa | mitad | n | recall@5 [Wilson] @10 [Wilson] @30 [Wilson] | MRR@10 | nDCG@10 |
|---|---|---|---|---|---|
| dense | all | n=648 | @5 0.9830 [0.9699, 0.9905] @10 0.9877 [0.9758, 0.9937] @30 0.9907 [0.9799, 0.9957] | 0.9427 | 0.8901 |
| dense | selection | n=324 | @5 0.9969 [0.9827, 0.9995] @10 0.9969 [0.9827, 0.9995] @30 0.9969 [0.9827, 0.9995] | 0.9681 | 0.9136 |
| dense | confirmation | n=324 | @5 0.9691 [0.9441, 0.9832] @10 0.9784 [0.9561, 0.9895] @30 0.9846 [0.9644, 0.9934] | 0.9174 | 0.8667 |
| bm25 | all | n=648 | @5 0.8812 [0.8540, 0.9039] @10 0.9167 [0.8929, 0.9356] @30 0.9491 [0.9293, 0.9635] | 0.7703 | 0.6755 |
| bm25 | selection | n=324 | @5 0.8858 [0.8466, 0.9160] @10 0.9259 [0.8921, 0.9497] @30 0.9568 [0.9288, 0.9741] | 0.7871 | 0.6829 |
| bm25 | confirmation | n=324 | @5 0.8765 [0.8362, 0.9080] @10 0.9074 [0.8709, 0.9344] @30 0.9414 [0.9102, 0.9621] | 0.7534 | 0.6681 |
| fusion | all | n=648 | @5 0.9892 [0.9779, 0.9948] @10 0.9923 [0.9821, 0.9967] @30 0.9985 [0.9913, 0.9997] | 0.9252 | 0.8809 |
| fusion | selection | n=324 | @5 0.9938 [0.9778, 0.9983] @10 1.0000 [0.9883, 1.0000] @30 1.0000 [0.9883, 1.0000] | 0.9415 | 0.8975 |
| fusion | confirmation | n=324 | @5 0.9846 [0.9644, 0.9934] @10 0.9846 [0.9644, 0.9934] @30 0.9969 [0.9827, 0.9995] | 0.9090 | 0.8643 |
| rerank | all | n=648 | @5 0.9954 [0.9865, 0.9984] @10 0.9985 [0.9913, 0.9997] @30 0.9985 [0.9913, 0.9997] | 0.9659 | 0.9358 |
| rerank | selection | n=324 | @5 0.9969 [0.9827, 0.9995] @10 1.0000 [0.9883, 1.0000] @30 1.0000 [0.9883, 1.0000] | 0.9690 | 0.9419 |
| rerank | confirmation | n=324 | @5 0.9938 [0.9778, 0.9983] @10 0.9969 [0.9827, 0.9995] @30 0.9969 [0.9827, 0.9995] | 0.9629 | 0.9297 |

Etapas: `dense` es solo vectores (bge-m3); `bm25` solo palabras (BM25);
`fusion` mezcla ambas con RRF; `rerank` reordena las 30 de la fusión con
el reordenador y se queda con 10.

## Comparación con XQuAD y SQAC

La fase 1 medía 91,0 % de acierto (documento entre los 5 primeros tras el
reordenador) sobre 15.944 preguntas y 5.226 documentos, con latencia p50 de
232 ms en la misma tarjeta (RTX 5080). Tres diferencias explican por qué
esta cifra no se puede comparar uno a uno con aquel 91,0 %:

1. Etiquetas humanas: MIRACL-es trae juicios de relevancia hechos por
   personas sobre pasajes de Wikipedia; XQuAD y SQAC derivan la respuesta
   del propio texto de noticias (pregunta generada del pasaje).
2. Muchos más distractores: 333.333 pasajes frente a 5.226 documentos.
3. Otro dominio: Wikipedia frente a noticias.

## Aislamiento

El examen vive en el tenant A con el dueño o1; 200 copias marcadas más
ruido viven en el tenant B y en el tenant A con el dueño o2. Todas las
consultas corren como A/o1 y ningún resultado puede traer puntos ajenos
(0 fugas, comprobado por tenant, dueño y marcador). Además se repiten 50 consultas como B: B ve 1500 señuelos y 0 pasajes de A (fugas de B: 0).

## Contaminación

Aviso: bge-m3 vio el `train` de MIRACL al entrenarse (está en sus datos de
ajuste) y del reordenador se asume lo mismo (parte de bge-m3 sin mezcla
publicada). Por eso el examen usa solo `dev`, nunca `train`; `test-b` no
trae etiquetas públicas. Aun así la cifra puede estar hinchada por memoria
del modelo, no solo por búsqueda.

## Coste

Ingesta: 2842.0 s; búsqueda: 153.4 s; latencia por consulta p50 218.0 ms y p95 237.4 ms sobre este tamaño de índice; índice en disco: 2708526996 bytes (Qdrant desechable, borrado al terminar).
