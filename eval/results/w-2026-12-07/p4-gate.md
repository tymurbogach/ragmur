# P4: puerta al examen sellado

Fecha: 2026-12-07. Runs: `p3-20261207T140300` y `p3eval-20261207T143000`. El examen nuevo no se leyó.

## Decisión

**No abrir P5.** El candidato da 9.43% de falso apoyo en EU dev con el umbral calibrado en confirmación. El máximo del plan es 5 %. Por tanto, el candidato no cumple la puerta y se descarta.

| Criterio | Resultado | Estado |
|---|---:|---|
| Ganancia de recall en confirmación con FS ≤ 5 % | 8.90%; candidato FS 4.94% | Pasa |
| Falso apoyo en EU dev ≤ 5 % | 9.43% (Wilson 95 % 5.80%–14.98%) | Falla |
| No regresión de recall en EU dev mayor de 3 puntos | 4.05% | Pasa |

No ejecuté las matrices E2E adicionales ni la comprobación de ruta inglesa. El falso apoyo en EU dev ya impide abrir el examen, así que esas medidas no cambiarían la decisión.

El checkpoint y los volcados por par se eliminaron. El modelo actual sigue adoptado. P5 permanece pendiente de una orden expresa y no se ejecutó.
