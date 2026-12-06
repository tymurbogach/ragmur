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
Dispositivo: cuda (NVIDIA GeForce RTX 5080); commit 83678f46be33cb22709c6bf75bf529730b9e6880.
Modelos: {'dense': ['BAAI/bge-m3', '5617a9f61b028005a4858fdac845db406aefb181'], 'sparse': ['Qdrant/bm25', '22b8d2af71a76161e18dd432d2cee0eefa66e412'], 'reranker': ['BAAI/bge-reranker-v2-m3', '953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e']}.

## Métricas por etapa y mitad

| etapa | mitad | n | recall@5 [Wilson] @10 [Wilson] @30 [Wilson] | MRR@10 | nDCG@10 |
|---|---|---|---|---|---|
| dense | all | n=648 | @5 0.9846 [0.9718, 0.9916] @10 0.9907 [0.9799, 0.9957] @30 0.9923 [0.9821, 0.9967] | 0.9430 | 0.8898 |
| dense | selection | n=324 | @5 0.9907 [0.9731, 0.9968] @10 0.9969 [0.9827, 0.9995] @30 0.9969 [0.9827, 0.9995] | 0.9634 | 0.9081 |
| dense | confirmation | n=324 | @5 0.9784 [0.9561, 0.9895] @10 0.9846 [0.9644, 0.9934] @30 0.9877 [0.9687, 0.9952] | 0.9227 | 0.8715 |
| bm25 | all | n=648 | @5 0.8735 [0.8456, 0.8969] @10 0.9028 [0.8775, 0.9233] @30 0.9522 [0.9329, 0.9661] | 0.7573 | 0.6597 |
| bm25 | selection | n=324 | @5 0.8889 [0.8500, 0.9187] @10 0.9105 [0.8744, 0.9370] @30 0.9599 [0.9326, 0.9764] | 0.7727 | 0.6638 |
| bm25 | confirmation | n=324 | @5 0.8580 [0.8158, 0.8918] @10 0.8951 [0.8569, 0.9239] @30 0.9444 [0.9139, 0.9646] | 0.7420 | 0.6556 |
| fusion | all | n=648 | @5 0.9907 [0.9799, 0.9957] @10 0.9954 [0.9865, 0.9984] @30 0.9985 [0.9913, 0.9997] | 0.9264 | 0.8786 |
| fusion | selection | n=324 | @5 0.9938 [0.9778, 0.9983] @10 1.0000 [0.9883, 1.0000] @30 1.0000 [0.9883, 1.0000] | 0.9513 | 0.8946 |
| fusion | confirmation | n=324 | @5 0.9877 [0.9687, 0.9952] @10 0.9907 [0.9731, 0.9968] @30 0.9969 [0.9827, 0.9995] | 0.9014 | 0.8625 |
| rerank | all | n=648 | @5 0.9938 [0.9842, 0.9976] @10 0.9969 [0.9888, 0.9992] @30 0.9969 [0.9888, 0.9992] | 0.9636 | 0.9319 |
| rerank | selection | n=324 | @5 0.9969 [0.9827, 0.9995] @10 1.0000 [0.9883, 1.0000] @30 1.0000 [0.9883, 1.0000] | 0.9685 | 0.9372 |
| rerank | confirmation | n=324 | @5 0.9907 [0.9731, 0.9968] @10 0.9938 [0.9778, 0.9983] @30 0.9938 [0.9778, 0.9983] | 0.9587 | 0.9266 |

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

Ingesta: 2883.9 s; búsqueda: 158.4 s; latencia por consulta p50 228.6 ms y p95 252.7 ms sobre este tamaño de índice; índice en disco: 2692389273 bytes (Qdrant desechable, borrado al terminar).
