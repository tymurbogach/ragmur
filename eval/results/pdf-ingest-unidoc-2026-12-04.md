# Ingesta robusta de PDF de UniDoc-Bench (2026-12-04)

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
| commerce_manufacturing | 200 | 2403 | 8080 | 0.9 | 185 | 0 | 15 |
| construction | 200 | 2516 | 9496 | 0.9 | 178 | 0 | 22 |
| crm | 200 | 2341 | 7636 | 0.8 | 191 | 0 | 9 |
| education | 200 | 2768 | 11590 | 1.1 | 168 | 0 | 32 |
| energy | 200 | 2445 | 10365 | 1.0 | 183 | 2 | 15 |
| finance | 200 | 2947 | 10098 | 1.0 | 187 | 0 | 13 |
| healthcare | 200 | 2320 | 13603 | 1.3 | 163 | 0 | 37 |
| legal | 200 | 2108 | 6896 | 0.7 | 193 | 1 | 6 |

## Rechazados con motivo

| PDF | veredicto | motivo |
|---|---|---|
| commerce_manufacturing/0240392.pdf | fail | controles por encima del 1 % |
| commerce_manufacturing/0314440.pdf | fail | controles por encima del 1 % |
| commerce_manufacturing/1654818.pdf | fail | controles por encima del 1 % |
| commerce_manufacturing/2762994.pdf | fail | controles por encima del 1 % |
| commerce_manufacturing/3231473.pdf | fail | controles por encima del 1 % |
| commerce_manufacturing/3274043.pdf | fail | controles por encima del 1 % |
| commerce_manufacturing/3683713.pdf | fail | controles por encima del 1 % |
| commerce_manufacturing/4308782.pdf | fail | controles por encima del 1 % |
| commerce_manufacturing/4569145.pdf | fail | controles por encima del 1 % |
| commerce_manufacturing/5663148.pdf | fail | controles por encima del 1 % |
| commerce_manufacturing/5694814.pdf | fail | controles por encima del 1 % |
| commerce_manufacturing/5824781.pdf | fail | controles por encima del 1 % |
| commerce_manufacturing/5981833.pdf | fail | controles por encima del 1 % |
| commerce_manufacturing/7747919.pdf | fail | controles por encima del 1 % |
| commerce_manufacturing/7805319.pdf | fail | controles por encima del 1 % |
| construction/0237817.pdf | fail | controles por encima del 1 % |
| construction/0886209.pdf | fail | controles por encima del 1 % |
| construction/1281598.pdf | fail | controles por encima del 1 % |
| construction/1400072.pdf | fail | controles por encima del 1 % |
| construction/1858503.pdf | fail | controles por encima del 1 % |
| construction/2421739.pdf | fail | controles por encima del 1 % |
| construction/2450693.pdf | fail | controles por encima del 1 % |
| construction/2568707.pdf | fail | controles por encima del 1 % |
| construction/2692012.pdf | fail | controles por encima del 1 % |
| construction/3147496.pdf | fail | controles por encima del 1 % |
| construction/3222486.pdf | fail | controles por encima del 1 % |
| construction/3271563.pdf | fail | controles por encima del 1 % |
| construction/4193476.pdf | fail | controles por encima del 1 % |
| construction/4280740.pdf | fail | controles por encima del 1 % |
| construction/4455456.pdf | fail | controles por encima del 1 % |
| construction/4653234.pdf | fail | controles por encima del 1 % |
| construction/4792246.pdf | fail | controles por encima del 1 % |
| construction/4913473.pdf | fail | controles por encima del 1 % |
| construction/5149295.pdf | fail | controles por encima del 1 % |
| construction/5254543.pdf | fail | controles por encima del 1 % |
| construction/5513408.pdf | fail | controles por encima del 1 % |
| construction/6949231.pdf | fail | controles por encima del 1 % |
| crm/0539778.pdf | fail | controles por encima del 1 % |
| crm/1746402.pdf | fail | controles por encima del 1 % |
| crm/1986913.pdf | fail | controles por encima del 1 % |
| crm/2676341.pdf | fail | controles por encima del 1 % |
| crm/4724222.pdf | fail | controles por encima del 1 % |
| crm/4837459.pdf | fail | controles por encima del 1 % |
| crm/5939295.pdf | fail | controles por encima del 1 % |
| crm/6302639.pdf | fail | controles por encima del 1 % |
| crm/7420484.pdf | fail | controles por encima del 1 % |
| education/0148752.pdf | fail | controles por encima del 1 % |
| education/0452026.pdf | fail | controles por encima del 1 % |
| education/0615714.pdf | fail | controles por encima del 1 % |
| education/1247724.pdf | fail | controles por encima del 1 % |
| … | | 102 más en el JSON |

## Aislamiento y contaminación

El examen vive en el tenant A con el dueño o1; las copias marcadas de
páginas de evidencia viven en el tenant B y en A con el dueño o2 (0
fugas exigibles). UniDoc-Bench es de 2025, posterior a bge-m3 (2024-02)
y al reordenador: no consta que los vieran (sin evidencia de
contaminación).

## Coste

Ingesta: 1588.6 s; índice en disco: 1230964080 bytes (Qdrant desechable, borrado al terminar). Dispositivo: cuda (NVIDIA GeForce RTX 5080); commit 37ef31b01393a893f218c656deac5fe61c31056c.
