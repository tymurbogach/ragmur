# M06: examen del ciclo M, una lectura (2026-12-10)

Reglas de `training/PLAN.md` («Ciclo M», M02), sin cambios. Cifras en `m06-exam.json`; se reproducen con `uv run python -m training.select_m exam`. Puntuaciones con `uv run python -m training.run_m exam` (Skynet, RTX 5080). Umbrales fijados en la práctica: B1 época 1 `0.80116` (`m05-screening.json`), MiniCheck con fragmentos unidos `0.86923` (`m03-screening.json`).

*FS*: falso apoyo, la parte de frases sin respaldo que se dan por buenas. *PE*: precisión equilibrada, la media del recall de apoyadas y de no apoyadas.

## Español: B1 época 1 frente a mDeBERTa 0,90 con `d7`. Pasa

| Conjunto | Recall: nuevo / actual | FS: nuevo / actual (límite) | PE: nuevo / actual |
|---|---|---|---|
| SEAHORSE-es `test` (resúmenes) | 25,2 / 45,0 | **7,1** / 35,4 (10) | 59,1 / 54,8 |
| InferES temas 6 y 10 (frases) | 47,8 / 35,8 | 4,0 / 3,4 (5) | 71,9 / 66,2 |
| Veto MEMERAG-es | 69,7 / 53,2 | 36,8 / 39,5 (no sube) | 66,5 / 56,9 |
| Veto EU dev | 87,8 / 47,3 | 2,5 / 3,1 (5) | 92,7 / 72,1 |

- PE media de los dos exámenes: 65,5 frente a 60,5. Ganancia con intervalo al 95 % por grupo: [+3,5, +6,5].
- Verdades marcadas como contradichas: 0 frente a 492. B1 no emite `contradicted` (D3, `DECISIONS.md` §3.61).
- Cumple las cinco condiciones de adopción.
- En la práctica se eligió con la regla `d7` y el examen usa `binary`. B1 no tiene clase de contradicción (vale 0), así que las dos reglas dan exactamente el mismo resultado (comprobado sobre las filas del examen).
- Metas de `TASKS.md` M.2, solo informativas: el FS de resúmenes baja del 35 % al 7 %, pero el recall de resúmenes (25 %) sigue lejos del 40 %.

## Inglés: MiniCheck con fragmentos unidos y umbral 0,869 frente a MiniCheck 0,9582. No pasa

| Conjunto | Recall: nuevo / actual | FS: nuevo / actual (límite) | PE: nuevo / actual |
|---|---|---|---|
| MEMERAG-en | 64,4 / 36,0 | **46,0** / 19,0 (19,0) | 59,2 / 58,5 |
| RAGTruth `test` | 54,7 / 31,7 | **10,6** / 4,5 (10) | 72,0 / 63,6 |

- La PE media sube (65,6 frente a 61,0; [+1,7, +7,6]), pero el FS pasa del límite en los dos conjuntos. Falla la condición 1.
- El umbral más bajo de la práctica (FS <= 10 % en RAGTruth y AggreFact) no se traslada a MEMERAG-en, donde el falso apoyo se dispara.
- Se queda el modelo y el umbral actuales del inglés. El examen no se repite con otro candidato.
