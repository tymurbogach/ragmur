# Ciclo R: resumen de resultados (2026-12-05)

Este documento reúne en un cuadro todo lo medido en el ciclo R. Cada cifra sale de un
resumen versionado en `eval/results/`. Ningún valor por defecto del servicio cambió.
Los conjuntos son públicos y con respuesta conocida. Ningún LLM crea etiquetas ni da notas.
Las cifras en inglés van aparte de las de español. Los sellados no se abrieron.

Términos. `hit@5`: parte de preguntas cuya respuesta sale entre los 5 primeros resultados.
`FS` (falso apoyo): parte de afirmaciones falsas que el verificador da por apoyadas.
`Wilson`: intervalo donde puede estar el valor real con las preguntas medidas.

## Cuadro de resultados

| Fase | Qué se probó | Resultado | Archivo |
|------|--------------|-----------|---------|
| R03 | Búsqueda en español, MIRACL-es `dev`, 648 consultas sobre 333.333 pasajes | recall@5 0,995 (Wilson 0,987 a 0,998) tras el reordenador; solo vectores 0,983; solo BM25 0,881; 0 fugas | `search-miracl-2026-12-04.md` |
| R04 | Búsqueda de documentos largos en español, MLDR-es, 9.551 documentos, 200 `dev` y 200 `test` | `test` hit@1 0,935 (Wilson 0,892 a 0,962), hit@5 0,970; `dev` hit@5 0,970; 0 fugas | `search-mldr-2026-12-04.md` |
| R05b y R06 | Búsqueda por página en PDF reales en inglés, UniDoc-Bench, 1.600 PDF y 1.600 preguntas | hit@5 de página 0,757 tras el reordenador (denso 0,743; BM25 0,681; fusión 0,744); 0 fugas | `search-unidoc-2026-12-04.md` |
| R05b | Ingesta de esos 1.600 PDF | 1.448 listos, 3 no admitidos, 149 con texto roto de la fuente (9,3 %) | `pdf-ingest-unidoc-2026-12-04.md` |
| R05a | 24 PDF de la UE por la API real | 24 de 24 listos; 0 errores 5xx; 0 duplicados; 0 fugas | `pdf-ingest-2026-12-04.md` |
| R07 | Verificador en inglés, 67.761 pares, 18 fuentes | FS 0,1925; recall de apoyo 0,3886 | `nli-ext-2026-12-04.md` |
| R08 | Verificador de punta a punta, 3.986 casos construidos | FS 0,0488 (Wilson 0,041 a 0,058); recall 0,4907; contradicciones detectadas 0,6385; 0 fugas | `verify-e2e-2026-12-04.md` |
| R02 | Fuzzing de la API (Schemathesis), 3.046 peticiones | 0 fugas; se corrigió NUL en `owner_id` y nombre de fichero (ahora 422) | `fuzz-2026-12-04.md` |
| R01 | Propiedades con Hypothesis, 16 propiedades x 1.000 ejemplos | 0 defectos del servicio | tests |
| R09a | Resiliencia: cortes de Qdrant y PostgreSQL, reinicio de la API | 11 de 11 escenarios en verde; 0 errores 500; 0 fugas | `resilience-2026-12-04.md` |
| R09b | Carga con Locust, 4 tenants, 5/25/50 usuarios | 0 errores 500; 25 usuarios con p95 147 ms; con 50, p95 de buscar 576 ms y 2,7 % de 503 | `load-2026-12-04.md` |
| R10 | Barridos de ajuste con datos guardados | Se quedan umbral 0,90 y `top_k` 5; lo demás pide una ejecución nueva | `tuning-2026-12-04.md` |
| R11 (Z01) | Ejecución completa, 16 etapas, un solo run | salida 0; 932 de 938 tests pasan, 6 saltos conocidos; 3 tests N03 en verde; 0 restos en Skynet | `phase1-2026-12-04-full.md` |

## Qué mejoró en el servicio y en las pruebas

- La API devuelve 422 si `owner_id` o el nombre de fichero llevan un NUL.
- OpenAPI documenta la lista cerrada de errores de cada ruta.
- El túnel SSH reintenta 4 veces con esperas. Esto desbloquea Z01.
- Los tests N03 leen sus datos de una carpeta estable fuera de `/tmp`.
- La comprobación de PDF ya no confunde viñetas, saltos de página ni letras francesas con basura.
- El fichero de avance de la búsqueda ya no pasa de una etapa a otra.
- El runner `full` incluye todas las etapas nuevas.

## Hallazgos que necesitan tu decisión

1. **Inglés con el verificador actual.** FS 0,1925 y recall de apoyo 0,3886. El umbral 0,90 se calibró en español.
2. **Reintento tras un corte. Resuelto el 2026-12-05.** Con Qdrant pausado 20 s, 4 de 5 documentos quedaban `failed`. Ahora el indexado se repite hasta 3 veces (10, 20 y 40 s) y los 5 terminan `indexed` (`resilience-2026-12-05.md`).
3. **Limitador por IP. Resuelto el 2026-12-05.** El límite por IP cuenta solo las claves inválidas. Las válidas usan su límite por clave (60 por minuto), así que los tenants de una misma IP ya no se frenan entre sí.
4. **Hash del original.** La API no expone el hash guardado del original. Un cliente no puede comprobar que su fichero llegó intacto.
5. **PDF con texto roto.** El 9,3 % de los PDF de UniDoc trae controles o glifos sin mapa que `pypdfium2` no recupera. Quitar los controles C0 en `normalize_extraction` limpiaría parte, pero cambia el texto indexado.
6. **Capacidad.** Con 50 usuarios a la vez el p95 de buscar se multiplica por cinco y aparece un 2,7 % de 503. Hasta 25 usuarios aguanta bien.
7. **Candidatos del reordenador y troceado.** R10 no puede medirlos sin una ejecución nueva. Recomendación: medir primero los candidatos 30, 50 y 100.

## Límites de estas cifras

- bge-m3 vio los datos `train` de MIRACL y MLDR en su entrenamiento. Solo se usan `dev` y `test`.
- UniDoc-Bench es de 2025, posterior a bge-m3. No consta que el modelo lo viera.
- UniDoc va en inglés y a nivel de página. Las cifras no se mezclan con las de español.
- El InferES `test.csv` sellado no existe en el portátil, así que la anti-fuga no lo compara aquí.
- El contenedor `-api` de las pruebas sale `unhealthy` por diseño: ejecuta `sleep` y no el servidor, y la comprobación de salud busca el puerto 8000. No es un fallo.
- Las etapas de búsqueda de Z01 corrieron con subconjuntos pequeños. Las cifras de arriba salen de los exámenes completos.

## Estado de Skynet

- 0 recursos `ragmur-p1-*` tras cada ejecución.
- El despliegue privado estuvo parado desde el 3 de diciembre a las 23:02 UTC (un reinicio de Docker o de la máquina, no las pruebas). Se arrancó de nuevo el 2026-12-05.
- La copia de los volúmenes en `D:` se borró el 2026-12-05 por orden del usuario; los volúmenes originales siguen en Skynet.
- C: tiene unos 273 GB libres. No hace falta compactar el disco.

## Pendiente

- U03, el examen final con los sellados: solo con tu orden expresa.
- S01, búsqueda sobre tus 88 PDF reales: espera tus 30 a 50 preguntas.
