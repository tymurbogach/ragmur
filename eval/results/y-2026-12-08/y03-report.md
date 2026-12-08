# Ciclo Y (2026-12-08): mejora en respuestas de IA, empeora en resúmenes, sin adoptar

Reglas preinscritas en `training/PLAN.md`, sección «Ciclo Y». Cifras en `y02-selection.json` (práctica) e `y03-descriptive.json` (conjuntos ya gastados). Hardware: Skynet, RTX 5080.

## En una frase

En MEMERAG-es (respuestas de IA, segunda mirada) el modelo nuevo da por buenas menos frases sin respaldo y reconoce las mismas verdades. En resúmenes, con el umbral que salió de la regla, reconoce menos de la mitad de las verdades que el actual. **No se adopta** y el examen nuevo (SEAHORSE-es `test`) **no se ha leído**.

## Práctica y elección

*Recall* con falso apoyo <= 5 %, en %. «Contradichas» son frases ciertas marcadas como contradichas, sumadas en los tres conjuntos.

| Modelo | Media | Resúmenes (es) | Frases (es) | RAGTruth (en) | Contradichas |
|---|---|---|---|---|---|
| Actual | 23,9 | 6,1 | 52,3 | 13,2 | 747 |
| Y1 época 2 | 36,0 | 17,3 | 66,1 | 24,6 | 403 |
| **Y2 época 2 (finalista)** | **39,9** | 17,7 | 63,2 | 38,8 | 184 |

Y2 gana a Y1 solo por RAGTruth, que está en inglés, y en producción el inglés lo atiende MiniCheck. En los dos conjuntos en español, Y1 época 2 queda algo por encima (41,7 frente a 40,5). La regla preinscrita no cambia: el finalista es Y2 época 2.

## Por qué no fue al examen

El *umbral* (listón a partir del cual una frase se da por apoyada) salía de la práctica como el más estricto de los tres conjuntos: 0,922, marcado por las frases sueltas. Con ese listón, en la práctica de resúmenes el modelo reconoce 17,7 % de las verdades frente a 40,2 % del actual: 240 frases que solo acierta el actual contra 65 que solo acierta el nuevo. La condición 1 del examen pedía lo contrario, así que suspender era seguro.

No leer el examen solo puede llevar a no adoptar, nunca a un aprobado falso, y conserva el último examen limpio. No se ha movido el umbral ni cambiado de finalista a la vista de la práctica.

El fondo del problema: el modelo ordena mejor las frases dentro de cada tipo de texto, pero su nivel de confianza cambia mucho de un tipo a otro, y un solo listón no sirve igual a resúmenes largos y a frases sueltas. La regla tenía este fallo desde que se escribió.

## Conjuntos ya gastados (informativo, no decide)

Con el finalista y su umbral, sin probar otros. Se reproduce con `uv run python -m training.select_y describe`.

| Conjunto | | Actual | Nuevo |
|---|---|---|---|
| **MEMERAG-es** (respuestas de IA, 555 frases) | Sin respaldo dadas por buenas | 39,5 % | **27,0 %** |
| | Verdades reconocidas | 53,2 % | 52,7 % |
| | Verdades marcadas como contradichas | 73 de 370 | 74 de 370 |
| | AUC (calidad al ordenar; 0,5 es azar, 1 es perfecto) | 0,60 | 0,70 |
| **EU dev** (233 frases) | Sin respaldo dadas por buenas | 3,1 % | 1,3 % |
| | Verdades reconocidas | 47,3 % | 78,4 % |
| **RAGTruth test** (inglés, 3.000 frases) | Sin respaldo dadas por buenas | 19,8 % | 15,2 % |
| | Verdades reconocidas | 46,5 % | 50,7 % |
| | Verdades marcadas como contradichas | 394 de 2.783 | 49 de 2.783 |

Frente al ciclo X en MEMERAG-es: falso apoyo 30,3 % → 27,0 % y contradichas ciertas 113 → 74.

Cautelas: MEMERAG se mira por segunda vez y motivó el diseño, así que su cifra puede ser optimista. EU dev se ha mirado varias veces. Aun con examen, la condición «contradichas ciertas no suben» de MEMERAG habría fallado por una frase (74 frente a 73).

## Regla R1 (informativa)

«El apoyo sobre el umbral gana aunque otro fragmento contradiga». En MEMERAG-es con el modelo nuevo: reconoce 61,4 % de verdades (en vez de 52,7 %), marca contradichas 42 (en vez de 74) y el falso apoyo sube de 27,0 % a 30,8 %. Cambia lo que `/verify` dice cuando las fuentes se contradicen (`DECISIONS.md` §3.36): decide el usuario. Medida después de ver MEMERAG, así que no es una prueba limpia.

## Incidencia

El primer entrenamiento de Y2 se cortó a las 2 horas por llenar la memoria de la GPU. Se repitió con la misma receta calculando cada lote en dos mitades. Detalle en `training/PLAN.md`.

## Pesos

Fuera de Git, no comerciales y **no desplegados**:

- `~/.local/share/ragmur/models/verifier-y2-epoch2/`, `model.safetensors` SHA-256 `a1ff27a15b135334f446daebd887c8d8799658467b69a39f6ebb0e1d29ac8fd0`, umbral 0,9219698309898378.
- `~/.local/share/ragmur/models/verifier-y1-epoch2/`, SHA-256 `5605f6a4c2be158b868730c39b4b38d28cb9af75092a868b6195d7c0d6252a41`.
