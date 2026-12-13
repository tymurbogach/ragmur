# Ciclo L: informe final (2026-12-13)

## En una frase

La doble llave (B1 y mDeBERTa de acuerdo) no sirve contra las frases neutrales: mDeBERTa también acepta la mayoría de las frases neutrales que B1 da por buenas. El examen no se leyó y el servicio no cambia.

## Términos

- **FS (falso apoyo):** de las frases falsas, cuántas da por buenas. Queremos pocas.
- **Recall:** de las frases verdaderas, cuántas reconoce. Queremos muchas.
- **Frase neutral:** el texto ni la confirma ni la niega.
- **`v`:** la probabilidad mínima que mDeBERTa tiene que dar para no vetar la frase.

## Qué se midió

Reglas fijadas antes de mirar nada (`training/PLAN.md`, «Ciclo L», commit 161df31). Las decisiones las calcula `training/select_l.py`. Práctica en Skynet, lanzada desde WSL (`scripts/skynet-job.sh`).

## Resultado de la práctica (`l03-practica.md`)

| `v` | FS neutral en esXNLI A | Peor pérdida de recall | ¿Cumple (≤ 3 puntos)? |
|---|---|---|---|
| sin veto (B1 solo) | 13,2 % (13,4 % en Q06, que era `float32`) | — | — |
| 0,02 (el elegido) | 12,7 % | 2,1 puntos (InferES) | Sí |
| 0,05 | 12,2 % | 3,5 puntos (construidos) | No |
| 0,2 | 10,4 % | 16,9 puntos (construidos) | No |
| 0,5 | 8,9 % | 37,9 puntos (construidos) | No |

- Con `v` = 0,02 el FS neutral baja medio punto. La regla pedía al menos 3. **Inutilidad: el ciclo para.**
- Para bajar 4 puntos hay que perder casi 38 puntos de recall en cifras construidas. No compensa.
- **Por qué:** las frases neutrales que B1 acepta son también las que mDeBERTa acepta. En la mayoría de los casos fallan los dos a la vez: incluso con `v` = 0,5 siguen pasando unas dos de cada tres. Juntar sus votos apenas ayuda.

## Consecuencias

- El servicio no cambia: B1 en `float16` solo.
- La mitad B de esXNLI sigue sellada y sin leer: queda para un ciclo futuro.
- El código del examen (`prepare_l exam`, `run_l exam`, `select_l exam`) queda escrito, sin usar. `run_l exam` y `select_l` tienen tests; `prepare_l exam` no.
- El falso apoyo en respuestas de IA (36,8 % en MEMERAG-es) queda como límite documentado (`DECISIONS.md` §3.69 y `ARCHITECTURE.md`).
- El usuario cierra la mejora de la fase 1 con estos dos límites (§3.70).

## Lo que sí quedó

- Las puntuaciones corren en el Ubuntu de Skynet dentro de `tmux`: un reinicio del portátil ya no las corta. Z01 todavía se lanza desde el portátil (faltan sus datos en WSL).
