# Examen final U03 (2026-12-06)

Código congelado en el commit `c557444`, árbol limpio. Verificador multilingüe (mDeBERTa, umbrales 0,90 / 0,50 / 0,75, margen 0,15), CPU del portátil. Ningún par fue al modelo inglés. Pre-registro: `DECISIONS.md` §3.49.

| Conjunto | Pares | FS (respaldo falso) | Recall de apoyo | Recall de contradicción | Resultado |
|---|---|---|---|---|---|
| InferES `test.csv`, temas 6 y 10 (independiente) | 180 | 4/120 = 0,033 [0,013 a 0,083] | 19/60 = 0,317 [0,213 a 0,442] | 27/60 = 0,450 | **FAIL** (el recall queda bajo 0,50) |
| `eval/eu_nli_test.yaml` (segunda lectura, no independiente) | 70 | 1/45 = 0,022 [0,004 a 0,116] | 19/25 = 0,760 [0,566 a 0,885] | 19/21 = 0,905 | **PASS** |

## Lectura

- El verificador es seguro en los dos conjuntos: casi nunca apoya algo falso (3,3 % y 2,2 %, dentro del objetivo de 5 %).
- En InferES, frases cortas de inferencia, solo acepta el 32 % de las afirmaciones ciertas. El intervalo (0,21 a 0,44) excluye el objetivo de 0,50. Con el ensayo en dev el recall fue 0,60, así que los temas 6 y 10 son más difíciles que los de práctica.
- En documentos reales de la UE el recall es 0,76 (la primera lectura del 2026-11-18 dio 0,76 también).
- Las afirmaciones ciertas que no se aceptan no se rechazan como falsas en su mayoría: 29 de 60 quedan `unsupported` y 10 `weak`.
- No se ajusta ningún umbral con estas cifras. Cualquier arreglo posterior hace que estos sellados dejen de ser independientes.
