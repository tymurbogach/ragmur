# Ciclo T: fase 1 cerrada para español e inglés (2026-12-06)

Este documento reúne lo hecho y medido en el ciclo T. Cada cifra sale de un resumen versionado
en `eval/results/`. Los sellados no se abrieron. Ningún LLM crea etiquetas. U03 no se ha ejecutado.

Términos. `FS` (falso apoyo): parte de afirmaciones no apoyadas que el verificador da por apoyadas.
`recall`: parte de afirmaciones apoyadas que acepta. Entre corchetes, intervalo de Wilson al 95 %.

## Cuadro de resultados

| Fase | Qué se hizo | Resultado | Archivo |
|------|-------------|-----------|---------|
| T01 | Verificador MiniCheck en inglés dentro del servicio, con enrutado por idioma | Español y casos dudosos siguen con mDeBERTa (0,90) sin cambios | `DECISIONS.md` §3.46 |
| T02 | Umbrales del inglés con la clase real del servicio (67.761 pares) | `supported` 0,9582: en `test` FS 0,047, recall 0,351, AUC 0,832 | `nli-en-service-2026-12-05.md` |
| T03 | Detector de idioma sobre datos públicos | Peor error de idioma 0,015 %; las dudas van al modelo multilingüe | `language-2026-12-05.md` |
| T04 | `/v1/verify` real de extremo a extremo (subir, indexar, buscar, verificar) | Inglés: FS 0,045 [0,028, 0,072], recall 0,213. Español: FS 0,035, recall 0,528, contradicciones 0,562 | `verify-live-2026-12-05.md` |
| T05 | Limpieza del texto roto de los PDF | PDF con fallo en UniDoc: de 149 (9,3 %) a 7 (0,4 %) | `z01-2026-12-06/pdf-ingest-unidoc-2026-12-04.md` |
| T06 | `content_sha256` en el detalle y el listado de documentos | Con test | `ARCHITECTURE.md` |
| T07 | Puerta de inferencia de 16 a 32 | Con 50 usuarios: 0 respuestas 503 (antes 2,7 %); p95 482 ms en la prueba y 639 ms en el Z01 | `load-gate32-2026-12-05.json`, `DECISIONS.md` §3.48 |
| T08 | Z01 con las 16 etapas, despliegue reconstruido | Todas en verde, 0 fugas, 0 respuestas 500, 0 restos en Skynet | `z01-2026-12-06/` |

## Z01 en tres runs del mismo commit `83678f4`

- `20261205T161615-7180273f`: `static`, `ingest`, `suite`, `nli` pasaron. Un reinicio del portátil mató el run en `search`.
- `20261205T173858-c3ee3852`: `search`, `service`, `pilot`, `fuzz`, `pdf_ingest`, `nli_ext`, `verify_e2e`, `resilience`, `load` y `search_miracl` pasaron. `search_mldr` falló por un corte de red con Skynet y `search_unidoc` porque la carpeta de muestra del examen anterior ya existía.
- `20261205T222658-1ff540cd`: `search_mldr` y `search_unidoc` pasaron tras borrar esa muestra, que la propia etapa regenera.
- Las cifras de búsqueda coinciden con las del 4 de diciembre salvo ruido en el cuarto decimal (MIRACL rerank hit@5 0,9938 frente a 0,9954).

## Qué cambia para ti

- El servicio verifica en inglés y en español. En inglés no se emite `contradicted`; en español sí.
- Cualquier duda de idioma se resuelve con el modelo multilingüe, que es el comportamiento medido.
- El detalle de cada documento trae el SHA-256 del original.
- Un PDF con fuentes sin mapa de texto se indexa limpio y `diagnostic` avisa si pierde más del 2 % del texto.

## Límites de estas cifras

- El inglés mide un comprobador de hechos sobre resúmenes y respuestas de LLM, no documentos de usuario. AttributedQA tiene FS 0,37 y ExpertQA recall 0,08.
- El recall de inglés por la API (0,213) es menor que por pares (0,351): el verificador solo ve los 5 fragmentos que devuelve la búsqueda.
- Una instancia aguanta 25 usuarios con p95 de unos 150 ms. Con 50 usuarios el p95 ronda 480 a 640 ms. Más capacidad exige más GPU u otra instancia; hoy solo puede haber una por el candado de instancia.
- Las 7 incidencias de PDF que quedan: 4 firmas de PDF inválidas (3 `unsupported`) y texto con controles aún por encima del 1 % en 6 documentos. Son fallos de la fuente, no del servicio.
- El `test.csv` sellado de InferES no está en el portátil. Antes de U03 hay que decidir dónde se lee.

## Qué te toca decidir

1. **U03:** el examen final con los sellados. Corre una sola vez y solo con tu orden expresa.
2. Dónde leer el `test.csv` sellado de InferES.
