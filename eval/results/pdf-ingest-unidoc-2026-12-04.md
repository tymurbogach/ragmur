# Ingesta robusta de PDF de UniDoc-Bench (2026-12-04)

SUBCONJUNTO FIJADO (no es el examen completo): 60 PDF por dominio y hasta 40 preguntas por dominio, en los 8 dominios (480 PDF y 599 preguntas), en lugar de los 200 PDF y las 200 preguntas por dominio del examen completo. Se recortó porque el disco libre de Skynet bajó a 3 GB. Las cifras valen para este tamaño de muestra; con 200 PDF por dominio habría más distractores y las cifras podrían bajar algo.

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
| commerce_manufacturing | 60 | 794 | 2813 | 1.3 | 54 | 0 | 6 |
| construction | 60 | 720 | 2795 | 0.9 | 50 | 0 | 10 |
| crm | 60 | 658 | 2318 | 0.8 | 58 | 0 | 2 |
| education | 60 | 895 | 3375 | 1.1 | 51 | 0 | 9 |
| energy | 60 | 722 | 3283 | 1.1 | 55 | 1 | 4 |
| finance | 60 | 772 | 2836 | 0.9 | 56 | 0 | 4 |
| healthcare | 60 | 705 | 3962 | 1.3 | 52 | 0 | 8 |
| legal | 60 | 743 | 2538 | 0.8 | 58 | 0 | 2 |

## Rechazados con motivo

| PDF | veredicto | motivo |
|---|---|---|
| commerce_manufacturing/0314440.pdf | fail | controles por encima del 1 % |
| commerce_manufacturing/2762994.pdf | fail | controles por encima del 1 % |
| commerce_manufacturing/3231473.pdf | fail | controles por encima del 1 % |
| commerce_manufacturing/3274043.pdf | fail | controles por encima del 1 % |
| commerce_manufacturing/5663148.pdf | fail | controles por encima del 1 % |
| commerce_manufacturing/5981833.pdf | fail | controles por encima del 1 % |
| construction/0237817.pdf | fail | controles por encima del 1 % |
| construction/0886209.pdf | fail | controles por encima del 1 % |
| construction/1281598.pdf | fail | controles por encima del 1 % |
| construction/1858503.pdf | fail | controles por encima del 1 % |
| construction/3147496.pdf | fail | controles por encima del 1 % |
| construction/3271563.pdf | fail | controles por encima del 1 % |
| construction/4653234.pdf | fail | controles por encima del 1 % |
| construction/4894807.pdf | fail | texto con marcadores de mojibake |
| construction/4913473.pdf | fail | controles por encima del 1 % |
| construction/5149295.pdf | fail | controles por encima del 1 % |
| crm/4867188.pdf | fail | controles por encima del 1 % |
| crm/5939295.pdf | fail | controles por encima del 1 % |
| education/1277731.pdf | fail | controles por encima del 1 % |
| education/1761393.pdf | fail | controles por encima del 1 % |
| education/2456459.pdf | fail | controles por encima del 1 % |
| education/3404974.pdf | fail | controles por encima del 1 % |
| education/5427083.pdf | fail | controles por encima del 1 % |
| education/6445271.pdf | fail | controles por encima del 1 % |
| education/6453473.pdf | fail | controles por encima del 1 % |
| education/7760727.pdf | fail | controles por encima del 1 % |
| education/7932805.pdf | fail | controles por encima del 1 % |
| energy/0355852.pdf | fail | controles por encima del 1 % |
| energy/2257807.pdf | fail | controles por encima del 1 % |
| energy/3094502.pdf | fail | controles por encima del 1 % |
| energy/5066075.pdf | unsupported | La firma del PDF no es válida |
| energy/6284594.pdf | fail | controles por encima del 1 % |
| finance/3432424.pdf | fail | controles por encima del 1 % |
| finance/4108878.pdf | fail | controles por encima del 1 % |
| finance/5405754.pdf | fail | controles por encima del 1 % |
| finance/7689976.pdf | fail | controles por encima del 1 % |
| healthcare/0385168.pdf | fail | controles por encima del 1 % |
| healthcare/1685332.pdf | fail | controles por encima del 1 % |
| healthcare/1781315.pdf | fail | controles por encima del 1 % |
| healthcare/2957521.pdf | fail | controles por encima del 1 % |
| healthcare/4068572.pdf | fail | controles por encima del 1 % |
| healthcare/6263556.pdf | fail | controles por encima del 1 % |
| healthcare/6425199.pdf | fail | controles por encima del 1 % |
| healthcare/7860274.pdf | fail | controles por encima del 1 % |
| legal/3374686.pdf | fail | controles por encima del 1 % |
| legal/7227138.pdf | fail | controles por encima del 1 % |

## Aislamiento y contaminación

El examen vive en el tenant A con el dueño o1; las copias marcadas de
páginas de evidencia viven en el tenant B y en A con el dueño o2 (0
fugas exigibles). UniDoc-Bench es de 2025, posterior a bge-m3 (2024-02)
y al reordenador: no consta que los vieran (sin evidencia de
contaminación).

## Coste

Ingesta: 500.7 s; índice en disco: 935248212 bytes (Qdrant desechable, borrado al terminar). Dispositivo: cuda (NVIDIA GeForce RTX 5080); commit 2b1aefffeb7d4828889f960036d394df04f94a69.
