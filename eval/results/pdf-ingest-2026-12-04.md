# Ingesta robusta de PDF (2026-12-04)

Los 24 PDF reales de la UE por la API desechable de Skynet, con la
regla de fallo escrita antes de medir (`docs/pruebas-fase-1.md`).
Sin sellados: solo se leen los PDF y los metadatos del manifiesto.

## Tabla por PDF

| documento | titulo | pags | chunks | segs | index/manif | veredicto | motivo |
|---|---|---|---|---|---|---|---|
| 736395fe-fbf9-11f0-8da5-01aa75ed71a1 | Breve guía de la UE | 36 | 61 | 21.1 | 47121/41268 | ready |  |
| a43004fd-12ef-11f1-8870-01aa75ed71a1 | La UE en 2025 | 119 | 411 | 11.9 | 318686/277091 | ready |  |
| 9cf1c742-2448-11ee-94cb-01aa75ed71a1 | Comprender la unión económica y monetaria | 28 | 55 | 8.6 | 42237/36589 | ready |  |
| a0d2cd8c-1cf9-11f1-8c3a-01aa75ed71a1 | La estrategia Global Gateway | 20 | 51 | 6.2 | 38982/34311 | ready |  |
| 3b55834e-bf89-11f0-a612-01aa75ed71a1 | Monitor de la Educación y la Formación de 2025 | 20 | 78 | 6.0 | 59492/51330 | ready |  |
| aaf2a1b7-466e-11f0-b9f2-01aa75ed71a1 | La etiqueta ecológica de la UE | 20 | 58 | 7.2 | 44435/38435 | ready |  |
| 1fa0183b-dbbe-11f0-8da2-01aa75ed71a1 | Opciones de contenido educativo digital | 56 | 201 | 11.3 | 153723/132397 | ready |  |
| f692aa0b-17a7-11f1-8870-01aa75ed71a1 | IA ética en la enseñanza | 50 | 260 | 7.7 | 199564/172399 | ready |  |
| 7eee7159-da2b-11f0-8da2-01aa75ed71a1 | Europa, mejor juntos | 63 | 188 | 10.9 | 145960/127632 | ready |  |
| bc11dbbe-8cda-11ee-8aa6-01aa75ed71a1 | Monitor de la educación y la formación de 2023 | 24 | 72 | 5.1 | 54936/47684 | ready |  |
| e733191f-5c65-11eb-b487-01aa75ed71a1 | El estado de la naturaleza en la UE | 8 | 30 | 4.7 | 23113/20252 | ready |  |
| 2acad822-fe54-11f0-8da5-01aa75ed71a1 | El presupuesto de Europa | 8 | 23 | 3.9 | 17882/15676 | ready |  |
| 9af3bbaf-5559-11f0-a9d0-01aa75ed71a1 | Ficha informativa sanitaria | 5 | 42 | 3.3 | 31878/27539 | ready |  |
| b4e46873-7528-11e9-9f05-01aa75ed71a1 | Energía limpia para todos los europeos | 26 | 95 | 3.9 | 73045/63177 | ready |  |
| a18b60ce-d888-11eb-895a-01aa75ed71a1 | Premios a la inspiración rural 2021 | 32 | 188 | 6.1 | 144215/125308 | ready |  |
| 6e83d2c4-e503-11ef-bc1c-01aa75ed71a1 | Breve guía de la UE, edición 2024 | 36 | 61 | 7.8 | 47130/41282 | ready |  |
| 543ccb41-26d3-11ef-a195-01aa75ed71a1 | Cómo detectar y combatir la desinformación | 19 | 41 | 6.2 | 31395/27194 | ready |  |
| 33740183-a581-11f0-a7c5-01aa75ed71a1 | El Reglamento de Servicios Digitales explicado | 24 | 47 | 13.8 | 35899/31187 | ready |  |
| f12b6c43-a8ce-11f1-b9e5-01aa75ed71a1 | Panel europeo de ciudadanos sobre equidad intergeneracional | 52 | 228 | 8.6 | 176134/152867 | ready |  |
| 43a17056-ebf1-11e9-9c4e-01aa75ed71a1 | Una Unión que se esfuerza por lograr más resultados | 28 | 95 | 3.8 | 73823/64207 | ready |  |
| 186d5adb-d5d7-11f0-8da2-01aa75ed71a1 | El presupuesto europeo | 2 | 9 | 3.3 | 6311/5452 | ready |  |
| 06d73220-b88a-11f1-81de-01aa75ed71a1 | El rape en la UE | 13 | 44 | 3.7 | 32399/28012 | ready |  |
| 06b9b2a8-5ba5-11f0-a9d0-01aa75ed71a1 | Misión de la UE: restaurar nuestro océano y nuestras aguas | 3 | 10 | 3.4 | 7526/6581 | ready |  |
| 110f1996-8159-11f0-9af8-01aa75ed71a1 | El presupuesto de Europa para investigación | 2 | 7 | 3.3 | 5176/4619 | ready |  |

Listos: 24; no admitidos: 0; fallos: 0; fugas: 0; limitados 429/503: 0.

La API no expone el hash guardado (`GET /v1/documents` no trae
`content_sha256`): el hash comprobado es el del fichero local contra
el manifiesto, y la deduplicacion (misma subida = mismo id con
`duplicate: true`) es la prueba indirecta de que el original se
conserva. Los caracteres indexados suman los textos de Qdrant (el
solape los hincha un poco): quedarse corto es significativo.
