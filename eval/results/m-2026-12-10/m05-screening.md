# M05: ajuste fino de bge-m3 en español (2026-12-10)

Reglas de `training/PLAN.md` («M05», preinscrito en `2175201`). Solo práctica. Cifras en `m05-screening.json`; se reproduce con `uv run python -m training.select_m m05`. Hardware: Skynet, RTX 5080.

Base: `bge-m3-zeroshot-v2.0` `9abf1c8`, dos clases. B1 = datos de Y1; B2 = datos de Y2 (con RAGTruth). 3 épocas, tasa 1e-5, lote 16, longitud 512, semilla 13. Informes de entrenamiento en `m05/`.

| Brazo | Pares | Pérdida por época | Tiempo |
|---|---|---|---|
| B1 | 7.607 | 0,273 / 0,159 / 0,092 | 10 min |
| B2 | 25.357 | 0,266 / 0,173 / 0,118 | 33 min |

B1 tiene más pares de SEAHORSE que Y1 (5.880) con la misma regla: el tokenizador de bge-m3 hace caber más artículos en 512 piezas.

## Español (metas: resúmenes FS <= 10 %, frases FS <= 5 %)

| Punto | Umbral | Resúmenes: recall / FS / PE | Frases: recall / FS / PE | Ganancia 95 % | ¿Pasa? |
|---|---|---|---|---|---|
| Actual (0,90) | 0,90 | 40,2 / 33,8 / 53,2 | 50,4 / 4,7 / 72,8 | | |
| bge-m3 sin entrenar | 0,866 | 46,0 / 9,8 / 68,1 | 40,1 / 1,9 / 69,1 | [+3,7, +7,5] | No: frases -3,7 |
| Y1 época 2 (finalista de M03) | 0,894 | 23,2 / 9,6 / 56,8 | 66,1 / 4,9 / 80,6 | [+3,8, +7,5] | Sí |
| **B1 época 1 (finalista)** | 0,801 | 23,7 / 7,8 / 58,0 | 67,6 / 4,9 / 81,3 | [+4,7, +8,5] | Sí |
| B1 época 2 | 0,963 | 19,3 / 5,6 / 56,9 | 67,6 / 4,9 / 81,3 | [+4,2, +7,9] | Sí |
| B1 época 3 | 0,995 | 21,5 / 6,9 / 57,3 | 66,7 / 4,9 / 80,9 | [+4,2, +8,0] | Sí |
| B2 época 1 | 0,841 | 22,6 / 7,8 / 57,4 | 58,5 / 4,9 / 76,8 | [+2,1, +5,9] | Sí |
| B2 época 2 | 0,977 | 16,8 / 3,9 / 56,4 | 63,3 / 4,9 / 79,2 | [+3,0, +6,6] | Sí |
| B2 época 3 | 0,991 | 16,8 / 3,3 / 56,7 | 63,7 / 4,9 / 79,4 | [+3,1, +6,8] | Sí |

Coste de B1 época 1: p95 2,5 veces el actual, 2,5 GiB (límite: 3 veces y 6 GiB). El modelo entrenado declara `float32` y el base `float16`; es la causa probable (sin medir) de que vaya más lento que bge-m3 sin entrenar (0,9 veces). Corregirlo exige volver a medir.

Huella SHA-256 de los pesos de B1 época 1: `c367452f57f482fb90ca489b7b29c861dcd8c99ad74730090b7dde6e40fa599a`.

## Inglés (solo información; el finalista quedó fijado en M03)

Ningún punto B pasa en inglés: en AggreFact bajan la PE (56 a 61 frente a 63,6 del actual). El finalista sigue siendo MiniCheck con fragmentos unidos.

## Conclusiones

- Entrenar con nuestros datos lleva bge-m3 al mismo sitio que Y1: mejora mucho las frases sueltas y pierde los resúmenes (recall de 46 a 24 %). La frase de InferES con FS <= 5 % es la que fija el umbral.
- B1 época 1 supera por poco a Y1 (nota 69,7 frente a 68,7) y es el finalista en español para M06. Ningún punto cumple «recall de resúmenes >= 40 %»: esa meta de `TASKS.md` M.2 queda sin cumplir en práctica.
- Añadir RAGTruth (B2) empeora el español y no basta para el inglés.
- B1 es de dos clases: si se adopta, el español deja de emitir `contradicted` salvo decisión D3 en contra.
