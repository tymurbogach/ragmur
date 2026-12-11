# Ingesta robusta de PDF de UniDoc-Bench (2026-12-10)

Examen completo: 200 PDF por dominio (los de sus preguntas más relleno).

Cada PDF real entra por el pipeline real (el mismo extractor y el mismo
indexador del servicio) y se comprueba: veredicto `ready` (listo) o
`unsupported` (no admitido con motivo: sin texto extraíble o PDF
inválido/protegido); localizadores de página válidos (1 hasta el número
de páginas); reingesta sin duplicados; texto indexado de al menos el
80 % del extraído; y texto sin mojibake (decodificación rota) ni
caracteres de control por encima del 1 % por fragmento. Datos en inglés:
las cifras van aparte de las de español.

## Tabla por dominio

| dominio | PDF | páginas | chunks | s/PDF | listos | no admitidos | fallos |
|---|---|---|---|---|---|---|---|
| commerce_manufacturing | 200 | 2403 | 8079 | 0.9 | 199 | 0 | 1 |
| construction | 200 | 2516 | 9490 | 0.9 | 196 | 0 | 4 |
| crm | 200 | 2341 | 7634 | 0.8 | 200 | 0 | 0 |
| education | 200 | 2768 | 11576 | 1.1 | 200 | 0 | 0 |
| energy | 200 | 2445 | 10371 | 1.0 | 197 | 2 | 1 |
| finance | 200 | 2947 | 10109 | 1.0 | 199 | 0 | 1 |
| healthcare | 200 | 2320 | 13576 | 1.3 | 200 | 0 | 0 |
| legal | 200 | 2108 | 6893 | 0.7 | 199 | 1 | 0 |

## Rechazados con motivo

| PDF | veredicto | motivo |
|---|---|---|
| commerce_manufacturing/5663148.pdf | fail | controles por encima del 1 % |
| construction/2421739.pdf | fail | controles por encima del 1 % |
| construction/2568707.pdf | fail | controles por encima del 1 % |
| construction/3222486.pdf | fail | controles por encima del 1 % |
| construction/4653234.pdf | fail | controles por encima del 1 % |
| energy/2242380.pdf | fail | controles por encima del 1 % |
| energy/3417362.pdf | unsupported | La firma del PDF no es válida |
| energy/5066075.pdf | unsupported | La firma del PDF no es válida |
| finance/2345829.pdf | fail | controles por encima del 1 % |
| legal/4581177.pdf | unsupported | La firma del PDF no es válida |

## Aislamiento y contaminación

El examen vive en el tenant A con el dueño o1; las copias marcadas de
páginas de evidencia viven en el tenant B y en A con el dueño o2 (0
fugas exigibles). UniDoc-Bench es de 2025, posterior a bge-m3 (2024-02)
y al reordenador: no consta que los vieran (sin evidencia de
contaminación).

## Coste

Ingesta: 1586.6 s; índice en disco: 1235681825 bytes (Qdrant desechable, borrado al terminar). Dispositivo: cuda (NVIDIA GeForce RTX 5080); commit fd835ded1ea3e7636e532e61b56b6b966dbc27a3.
