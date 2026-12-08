# Ciclo X: reentrenamiento con SEAHORSE. No se adopta

Fecha: 2026-12-08. Run `x-20261208`, RTX 5080 en Skynet, PyTorch 2.12.0+cu130. Reglas preinscritas en `training/PLAN.md` (commit `2e189e8`) y finalista registrado antes del examen (`c86c9aa`).

## Práctica: cuatro brazos

Nota: media del *recall* (frases ciertas reconocidas) con falso apoyo <= 5 % en SEAHORSE `validation` e InferES `confirmation`. Cifras completas en `x03-selection.json`.

| Modelo (mejor época) | SEAHORSE | InferES | Media |
|---|---:|---:|---:|
| Actual | 7,0 % | 54,1 % | 30,6 % |
| **X1** SEAHORSE + InferES (época 2) | 16,2 % | 65,9 % | **41,1 %** |
| X2 X1 con destilación (época 2) | 11,9 % | 60,0 % | 35,9 % |
| X3 X1 + titulares (época 3) | 9,0 % | 63,3 % | 36,2 % |
| X4 X3 con destilación (época 3) | 12,5 % | 62,7 % | 37,6 % |

Finalista: X1 época 2, umbral de apoyo 0,89922833.

## Examen: MEMERAG-es, una lectura

| | Recall | Falso apoyo |
|---|---:|---:|
| Actual (0,90) | 53,2 % [48,2 a 58,3] | 39,5 % [32,7 a 46,6] |
| Finalista | 51,6 % [46,5 a 56,7] | 30,3 % [24,1 a 37,2] |

| Condición de adopción | Resultado |
|---|---|
| McNemar sobre las apoyadas, p < 0,05 a favor | **No** (p = 0,77; 43 frases solo las acierta el nuevo, 49 solo el actual) |
| Falso apoyo no mayor que el actual | Sí |
| Veto EU dev | Sí |

**No se adopta.** La regla pedía reconocer más verdades y el finalista reconoce las mismas. El modelo actual sigue en el servicio.

## Datos que no deciden

Se miraron después del examen. Sirven para entender y para un ciclo futuro, no para cambiar el veredicto.

- Falso apoyo frase a frase en MEMERAG: 29 errores solo del actual y 12 solo del nuevo (McNemar, p = 0,006).
- Área bajo la curva en MEMERAG (0,5 es azar): 0,60 el actual y 0,70 el nuevo.
- **Efecto malo:** el finalista marca como `contradicted` 113 de 370 frases ciertas; el actual, 73.
  - En 58 de las 113 (actual: 32 de 73) otro fragmento sí las apoya, y la contradicción de uno de los cinco la anula.
  - Hipótesis sin comprobar: la pérdida de los «No» de SEAHORSE dejó libre la clase contradicción, y con cinco fragmentos basta que uno la dispare.
  - La práctica tiene un solo fragmento por frase y no podía verlo. Una práctica futura necesita fragmentos de relleno.
- EU dev (tercera mirada, pesa menos): recall 47,3 % → 94,6 %, falso apoyo 3,1 % → 0,6 %.
  - Solapamiento con el entrenamiento: 0,06 % de media de las secuencias de 8 palabras; 1 de 233 afirmaciones aparece literal en algún texto.

## Límites

- La regla de recorte dejó fuera el 85 % de los «Sí» de SEAHORSE: de 5.139 quedaron 787. La mayoría de los artículos con su resumen no caben en 512 *tokens*.
- X2 y X4 fueron mucho más lentos. Causa probable: con la destilación la memoria de la GPU quedaba casi llena (15,9 de 16,3 GB).
- El comando local de entrenamiento se cortó a las 2 horas, su límite. El entrenamiento siguió dentro del contenedor y la puntuación de X4 se lanzó después.
- InferES temas 6 y 10 y `eu_nli_test.yaml` no se leyeron. SEAHORSE-es `test` no se puntuó.

## Qué queda

- Pesos del finalista en el portátil, fuera de Git: `~/.local/share/ragmur/models/verifier-x1-epoch2/`, SHA-256 `279c6e65fe1749ae5c1b7fc9dae1649139c45ba13dd0b77715b3a6794cc8a61a`. Vienen de datos no comerciales.
- Contenedor y volumen temporales borrados; el despliegue de Skynet sigue parado y sin cambios.
