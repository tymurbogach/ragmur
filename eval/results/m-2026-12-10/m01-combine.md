# M01: cómo combinar varios fragmentos (2026-12-10)

Sin GPU, con las puntuaciones por fragmento que guardó el ciclo Y. Cifras completas en `m01-combine.json`; se reproduce con `uv run python -m training.combine_m`.

Reglas: `d7` (la actual: la contradicción de cualquier fragmento gana salvo apoyo fuerte con margen), `r1` (el apoyo sobre el umbral gana siempre) y `best` (decide el fragmento que más apoya).

## Práctica (decide)

Recall con falso apoyo (FS) <= 5 %, en %, y verdades marcadas como contradichas con el umbral 0,90.

| Conjunto | Modelo | Recall d7 / r1 / best | Contradichas d7 / r1 / best |
|---|---|---|---|
| Resúmenes (es) | actual | 6,1 / 5,8 / 5,3 | 232 / 119 / 64 |
| Resúmenes (es) | Y2 época 2 | 17,7 / 17,9 / 17,8 | 109 / 103 / 104 |
| Frases (es) | actual | 52,3 / 49,8 / 49,8 | 86 / 61 / 10 |
| Frases (es) | Y2 época 2 | 63,2 / 63,3 / 63,3 | 53 / 52 / 46 |
| RAGTruth (en) | actual | 13,2 / 14,1 / 14,0 | 429 / 340 / 128 |
| RAGTruth (en) | Y2 época 2 | 38,8 / 39,1 / 39,1 | 22 / 14 / 12 |

## Conclusiones

- La regla de combinar casi no cambia cuántas verdades se reconocen a igual falso apoyo: lo decide el modelo.
- `best` reduce mucho las verdades marcadas como contradichas con el modelo actual (resúmenes 232 → 64; frases 86 → 10).
- Con el modelo actual, en resúmenes el recall con FS <= 5 % es 6 %: casi no separa verdad de mentira. Es el punto más débil y el objetivo de M03.
- Informativo (MEMERAG-es, ya gastado): con `best` las verdades contradichas bajan de 73 a 4 con el mismo FS.

`best` y `d7` pasan a M03 como dimensión de cada candidato.
