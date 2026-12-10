# M03: cribado de verificadores sin entrenar (2026-12-10)

Reglas de `training/PLAN.md` («Ciclo M»). Solo práctica. Cifras en `m03-screening.json`; se reproduce con `uv run python -m training.select_m screen`. Hardware: Skynet, RTX 5080.

*Precisión equilibrada (PE)*: media del recall de las apoyadas y del de las no apoyadas. Cada candidato usa el umbral más bajo que cumple la meta de falso apoyo (FS) en todos los conjuntos de su idioma.

## Español (metas: resúmenes FS <= 10 %, frases FS <= 5 %)

| Candidato | Umbral | Resúmenes: recall / FS / PE | Frases: recall / FS / PE | ¿Pasa? |
|---|---|---|---|---|
| Actual (referencia, 0,90) | 0,90 | 40,2 / 33,8 / 53,2 | 50,4 / 4,7 / 72,8 | |
| mDeBERTa actual con umbral nuevo | 0,995 | 10,2 / 9,5 / 50,4 | 17,9 / 0,4 / 58,7 | No |
| XLM-R-large | 0,997 | 1,9 / 1,1 / 50,4 | 42,1 / 4,9 / 68,6 | No |
| bge-m3 sin entrenar | 0,866 | **46,0** / 9,8 / **68,1** | 40,1 / 1,9 / 69,1 | No: frases -3,7 |
| bge-m3 con fragmentos unidos | 0,669 | 25,6 / 9,8 / 57,9 | 49,2 / 3,5 / 72,8 | Sí |
| Y2 época 2 | 0,918 | 18,0 / 5,8 / 56,1 | 63,2 / 4,9 / 79,1 | Sí |
| **Y1 época 2 (finalista)** | 0,894 | 23,2 / 9,6 / 56,8 | **66,1** / 4,9 / **80,6** | Sí |

La regla de combinar `best` da casi lo mismo que `d7` en todos (ver `m03-screening.json`).

## Inglés (metas: FS <= 10 % en los dos conjuntos)

| Candidato | Umbral | RAGTruth: recall / FS / PE | AggreFact: recall / FS / PE | ¿Pasa? |
|---|---|---|---|---|
| Actual (referencia, 0,9582) | 0,9582 | 62,3 de PE | 63,6 de PE | |
| MiniCheck actual con umbral nuevo | 0,828 | 43,9 / 9,3 / 67,3 | 48,3 / 9,9 / 69,2 | Sí |
| **MiniCheck con fragmentos unidos (finalista)** | 0,869 | **51,9** / 9,8 / **71,1** | 45,3 / 9,4 / 67,9 | Sí |
| MiniCheck-DeBERTa | 0,805 | 45,5 / 7,7 / 68,9 | 46,3 / 9,9 / 68,2 | Sí |
| bge-m3 sin entrenar | 0,825 | 49,7 / 9,3 / 70,2 | 47,1 / 9,9 / 68,6 | Sí (mitad de latencia) |
| bge-m3 con fragmentos unidos | 0,783 | 28,7 / 5,2 / 61,8 | 35,6 / 9,9 / 62,8 | No |
| Y2 época 2 | 0,945 | 46,6 / 9,8 / 68,4 | 24,3 / 7,2 / 58,5 | No |

## Conclusiones

- Inglés: el finalista ya cumple las metas en la práctica sin entrenar nada. Solo cambian el umbral y la forma de pasar los fragmentos.
- Español: Y1 es finalista, pero en resúmenes solo reconoce el 23 % de las verdades. No cumple «recall >= 40 %», así que se activa M05.
- bge-m3 es el mejor modelo base sin entrenar con mucha diferencia en resúmenes (PE 68 frente a 50). Es el candidato natural de M05.
- Unir los fragmentos ayuda a MiniCheck en respuestas de IA y perjudica a bge-m3.
- Fuera: HHEM-2.1-open (pide `trust_remote_code`). XLM-R se cargó con el tokenizador de bge-m3 (mismo `sentencepiece.bpe.model`, misma huella).
