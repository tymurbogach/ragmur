# P3b y P4b: segundo intento con la clase neutral ponderada

Fecha: 2026-12-07. Runs: `p3b-20261207T174346` (entrenamiento) y `p3beval-20261207T174346` (medición). Hardware: RTX 5080 en Skynet. Preinscrito en `training/PLAN.md` antes de entrenar (commit `68d42bc`).

## Cambio respecto a P3

Solo `--class-weights balanced`: pesos 0,770 (apoyada), 4,849 (neutral) y 0,669 (contradicha). Los scripts son los de P3 con otro identificador, otras rutas de salida y ese argumento.

## Resultado

La mejor época en `confirmation` fue la 3. El entrenamiento duró 31,6 segundos de GPU.

| Conjunto | Modelo | Recall de apoyo | Falso apoyo |
|---|---|---:|---:|
| `confirmation` (1.553 pares) | Actual | 54,15 % | 4,94 % |
| `confirmation` (1.553 pares) | Candidato | 64,25 % | 4,94 % |
| EU dev (233) | Actual | 47,30 % | 4,40 % (Wilson 2,15 % a 8,81 %) |
| EU dev (233) | Candidato | 67,57 % | **13,21 %** (Wilson 8,80 % a 19,35 %) |

El umbral de EU dev sale de `confirmation`, como en P3.

Falsos apoyos en EU dev por etiqueta correcta:

| Etiqueta | Afirmaciones | Actual | Candidato |
|---|---:|---:|---:|
| Neutral (el documento no lo dice) | 80 | 7 | 20 |
| Contradicha | 79 | 0 | 1 |

## Puerta

**No pasa.** El falso apoyo en EU dev supera el máximo del 5 %. El candidato se descartó y sus pesos se borraron. El examen nuevo no se leyó.

## Lo que se aprende

Ponderar la clase neutral no corrige el problema: la explicación propuesta en §3.52 (pocos pares neutrales) no se sostiene como causa suficiente. Una hipótesis sin comprobar es que entrenar con frases sueltas hace al modelo más permisivo con fragmentos largos.

Fue la segunda mirada a EU dev como puerta. No habrá un tercer intento elegido mirando EU dev.
