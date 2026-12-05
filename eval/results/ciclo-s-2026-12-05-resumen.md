# Ciclo S: resumen de la noche (2026-12-05)

Este documento reúne lo que se hizo y se midió después del ciclo R. Cada cifra sale de un
resumen versionado en `eval/results/`. Ningún valor por defecto del servicio cambió en
la verificación ni en la búsqueda. Los sellados no se abrieron. Ningún LLM crea etiquetas.

Términos. `FS` (falso apoyo): parte de afirmaciones falsas que el verificador da por apoyadas.
`recall`: parte de afirmaciones ciertas que acepta. `hit@5`: parte de preguntas cuya respuesta
sale entre los 5 primeros resultados. `AUC`: qué bien separa lo cierto de lo falso (0,5 no separa
nada, 1,0 separa todo).

## Cuadro de resultados

| Fase | Qué se hizo | Resultado | Archivo |
|------|-------------|-----------|---------|
| Reintento | Indexado repetido tras un corte de Qdrant | 5 de 5 documentos `indexed` tras una pausa de 20 s (antes 1 de 5) | `resilience-2026-12-05.md` |
| Límite por IP | Cuenta solo claves inválidas | Los tenants de una misma IP ya no se frenan entre sí | `DECISIONS.md` §3.44 |
| E01 | Verificador en inglés: 3 candidatos MiniCheck (MIT) | Con FS 0,05 en `test`: recall 0,356 (actual 0,125). AUC 0,83 (actual 0,67) | `nli-en-2026-12-05.md` |
| S02 | Búsqueda sobre PDF en español, 221 preguntas humanas, 233 PDF | hit@5 por página 0,996; por documento 1,000; 233 de 233 PDF listos; 0 fugas | `search-es-pdf-2026-12-05.md` |
| D01 | Despliegue reconstruido con el código nuevo | `/health` ok; indexa y busca con una clave de prueba (ya revocada); contenedores sanos | este documento |
| C01 | Reordenador con 30, 50 y 100 candidatos (MLDR-es) | Sin ganancia en confirmación. Se mantienen 30 | `candidates-2026-12-05.md` |

## Despliegue (D01)

- Reconstruí la imagen del despliegue privado de Skynet con el commit de esta noche y la arranqué con CUDA. Los volúmenes no se tocaron.
- Comprobé `GET /health`, subida y búsqueda con una clave de prueba. Borré el documento y revoqué la clave. Quedó un tenant vacío llamado `d01-check`.
- Docker no puede leer sus credenciales por SSH. La construcción corrió como tarea programada en la sesión de Skynet (ya borrada).

## Lo que decidí y por qué

1. **E01 antes que U03.** U03 gasta los sellados una sola vez. Debe medir el verificador ya cerrado.
2. **El inglés mejora mucho con otro modelo, pero no lo meto en el servicio sin tu visto bueno.**
   El umbral no lo arregla: con el modelo actual, bajar el FS al 5 % deja el recall en 0,11.
   MiniCheck-RoBERTa-Large lo sube a 0,36 con el mismo FS. Adoptarlo cambia el contrato de `/verify`
   (hace falta un segundo modelo, detectar el idioma y decidir qué es `weak` o `contradicted` en inglés).
3. **S01 queda sustituida por S02.** Tus 88 PDF ya no existen. No necesito preguntas tuyas.
4. **Candidatos del reordenador: se queda en 30.** Con 50 y 100 la confirmación no gana nada.

## Cómo se eligió cada cosa

- E01: el umbral se eligió en la mitad de selección de `dev`, se confirmó en la de confirmación y `test` se midió solo con el ganador (RoBERTa). El FS salió 0,050 en selección, 0,053 en confirmación y 0,049 en `test`.
- C01: se elegía en selección y se confirmaba en confirmación. Cambiar exigía +1,5 puntos de hit@5 sin perder MRR.
- S02: no hubo ajuste. Las cifras van por mitad.

## Límites de estas cifras

- E01 es inglés y mide un comprobador de hechos sobre resúmenes y respuestas de LLM. No mide el servicio entero. Los datos de entrenamiento de MiniCheck son ANLI y datos sintéticos; no vieron LLM-AggreFact.
- S02: los PDF de RAGQuAS se generan desde texto web, no son PDF de la vida real. Los 20 de BOE son reales, pero 20 preguntas dan un intervalo ancho. El corpus es pequeño (233 PDF), así que el examen es fácil y sirve para detectar roturas.
- C01: hit@1 de `test` con 30 candidatos sale 0,940 aquí y 0,935 en R04. La diferencia viene de cómo se cuentan los fragmentos repetidos de un mismo documento.
- El `test.csv` sellado de InferES no está en el portátil. Antes de U03 hay que decidir dónde se lee.

## Qué te toca decidir

1. **Inglés:** ¿quieres que el servicio verifique en inglés con MiniCheck? Pide un segundo modelo, detección de idioma y un criterio para `weak` y `contradicted`. Si solo vas a servir español, no hace falta.
2. **U03:** ya no está bloqueado por el inglés si decides no tocarlo. Corre solo con tu orden.
3. Siguen abiertas las decisiones del ciclo R sin arreglo: capacidad con 50 usuarios, hash del original y PDF con texto roto.
