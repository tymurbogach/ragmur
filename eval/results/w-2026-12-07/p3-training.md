# P3: ajuste fino del verificador en español

Fecha: 2026-12-07. Runs: `p3-20261207T140300` (entrenamiento) y `p3eval-20261207T143000` (medición). Hardware: RTX 5080 en Skynet. Modelo base: `MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7` @ `b5113eb38ab63efdd7f280f8c144ea8b13f978ce`. PyTorch 2.12.0+cu130; Transformers 5.22.2.

## Entrenamiento

Se usaron 1,571 pares de InferES para entrenar y 1,553 pares de confirmación para elegir la época. No se leyó el examen sellado de temas 6 y 10 ni el test de la UE.

El entrenamiento duró 29.5 segundos de cálculo GPU. Se probaron tres épocas con tasa de aprendizaje 1e-05, lote 16 y semilla 13. La época 2 fue la mejor.

| Modelo | Umbral de apoyo | Recall en confirmación | Falso apoyo |
|---|---:|---:|---:|
| Base | 0.8623 | 54.15% | 4.94% |
| Candidato, época 2 | 0.9149 | 63.05% | 4.94% |

El recall subió 8.90% con el falso apoyo dentro del máximo de 5 % en confirmación.

## Comprobación en EU dev

Se aplicó a EU dev el umbral que salió de confirmación. El verificador usó el mismo cálculo de puntuaciones y la regla D7 del servicio.

| Modelo | Recall de apoyo | Falso apoyo (Wilson 95 %) |
|---|---:|---:|
| Base | 47.30% | 4.40% (2.15%–8.81%) |
| Candidato | 51.35% | 9.43% (5.80%–14.98%) |

El candidato mejora el recall de EU dev en 4.05%, pero su falso apoyo sube a 9.43%. El máximo permitido es 5 %. P3 queda completado; P4 debe cerrar la puerta al examen si este resultado se mantiene.

Los dos scripts que lanzaron el entrenamiento y la medición se archivan tal como corrieron en `p3-train-as-run.py.txt` y `p3-evaluate-as-run.py.txt`. El umbral de confirmación se elige solo con la probabilidad de apoyo; la regla D7 se aplica en EU dev.

El checkpoint y los volcados por par se eliminaron al descartar el candidato tras P4. Se conserva este resumen agregado. El examen sellado no se leyó.
