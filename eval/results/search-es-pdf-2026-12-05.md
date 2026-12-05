# S02: búsqueda sobre PDF en español (2026-12-05)

Preguntas escritas por personas sobre PDF en español. La respuesta correcta sale del
conjunto de datos (el pasaje se localiza en las páginas del PDF) y la nota la calcula
un programa. Ningún LLM crea ni juzga nada. Las cifras van aparte de UniDoc (inglés).

Fuentes:
- `ragquas`: 201 preguntas humanas de RAGQuAS. Los PDF se generan desde el texto de las
  páginas web citadas, así que no son PDF de la vida real: miden ingesta y búsqueda en
  español, no maquetas difíciles. No consta cómo se eligieron los contextos de oro.
- `boe`: las 20 preguntas de oro (hechas a mano) sobre PDF reales de boe.es, con 81
  documentos de relleno al azar. La parte `generated` la hizo un LLM y no se usa.

Preparación: {"ragquas": {"cases_in": 201, "cases_kept": 201, "cases_dropped": 0, "docs_unmatched": 4, "pdfs": 133}, "boe": {"cases_in": 20, "cases_kept": 20, "cases_dropped": 0, "docs_unmatched": 0, "pdfs": 100, "descarga_fallida": []}, "n_cases": 221, "n_pdfs": 233}

`hit@k`: parte de preguntas con una página de evidencia entre los k primeros resultados.
Entre corchetes, el intervalo de Wilson al 95 %.

## Por página

| Fuente | Mitad | n | hit@1 | hit@5 | hit@10 | MRR@10 |
|---|---|---|---|---|---|---|
| overall | all | 221 | 0.787 [0.729, 0.836] | 0.996 [0.975, 0.999] | 0.996 [0.975, 0.999] | 0.881 |
| overall | selection | 105 | 0.771 [0.682, 0.841] | 1.000 [0.965, 1.000] | 1.000 [0.965, 1.000] | 0.875 |
| overall | confirmation | 116 | 0.802 [0.720, 0.864] | 0.991 [0.953, 0.999] | 0.991 [0.953, 0.999] | 0.886 |
| ragquas | all | 201 | 0.781 [0.719, 0.833] | 0.995 [0.972, 0.999] | 0.995 [0.972, 0.999] | 0.877 |
| ragquas | selection | 98 | 0.775 [0.683, 0.847] | 1.000 [0.962, 1.000] | 1.000 [0.962, 1.000] | 0.878 |
| ragquas | confirmation | 103 | 0.786 [0.698, 0.855] | 0.990 [0.947, 0.998] | 0.990 [0.947, 0.998] | 0.877 |
| boe | all | 20 | 0.850 [0.640, 0.948] | 1.000 [0.839, 1.000] | 1.000 [0.839, 1.000] | 0.917 |
| boe | selection | 7 | 0.714 [0.359, 0.918] | 1.000 [0.646, 1.000] | 1.000 [0.646, 1.000] | 0.833 |
| boe | confirmation | 13 | 0.923 [0.667, 0.986] | 1.000 [0.772, 1.000] | 1.000 [0.772, 1.000] | 0.962 |

## Por documento

| Fuente | Mitad | n | hit@1 | hit@5 | hit@10 | MRR@10 |
|---|---|---|---|---|---|---|
| overall | all | 221 | 0.991 [0.968, 0.998] | 1.000 [0.983, 1.000] | 1.000 [0.983, 1.000] | 0.996 |
| overall | selection | 105 | 1.000 [0.965, 1.000] | 1.000 [0.965, 1.000] | 1.000 [0.965, 1.000] | 1.000 |
| overall | confirmation | 116 | 0.983 [0.939, 0.995] | 1.000 [0.968, 1.000] | 1.000 [0.968, 1.000] | 0.991 |
| ragquas | all | 201 | 0.990 [0.965, 0.997] | 1.000 [0.981, 1.000] | 1.000 [0.981, 1.000] | 0.995 |
| ragquas | selection | 98 | 1.000 [0.962, 1.000] | 1.000 [0.962, 1.000] | 1.000 [0.962, 1.000] | 1.000 |
| ragquas | confirmation | 103 | 0.981 [0.932, 0.995] | 1.000 [0.964, 1.000] | 1.000 [0.964, 1.000] | 0.990 |
| boe | all | 20 | 1.000 [0.839, 1.000] | 1.000 [0.839, 1.000] | 1.000 [0.839, 1.000] | 1.000 |
| boe | selection | 7 | 1.000 [0.646, 1.000] | 1.000 [0.646, 1.000] | 1.000 [0.646, 1.000] | 1.000 |
| boe | confirmation | 13 | 1.000 [0.772, 1.000] | 1.000 [0.772, 1.000] | 1.000 [0.772, 1.000] | 1.000 |

## Ingesta de los PDF

Veredictos: {"ready": 233}.
Aislamiento: {"tenant_results": 6630, "tenant_leaks": 0, "owner_results": 6630, "owner_leaks": 0, "cross_tenant_reads": 221, "cross_tenant_read_leaks": 0, "cross_owner_reads": 221, "cross_owner_read_leaks": 0, "control_read": 5, "b_queries": 50, "b_results": 1500, "b_leaks": 0}.

Límite: el corpus es pequeño (233 PDF), así que el examen es más fácil que MIRACL o MLDR;
`boe` tiene solo 20 preguntas y su intervalo es ancho. Sirve para detectar roturas, no para
comparar con otros exámenes.

Etapa medida: tras el reordenador (`rerank`), 30 candidatos. Hardware: RTX 5080 (Skynet).
