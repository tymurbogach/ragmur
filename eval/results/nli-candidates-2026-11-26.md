# Candidatos NLI C1, C3 y C4 (2026-11-26)

Medidas del orquestador en Skynet (GPU RTX 5080 16 GiB, CUDA) con reglas congeladas
del ciclo V (TASKS.md §7, programa `nli_select` de V01). Sin filas por par: solo agregados.

Ejecuciones (`eval/results/phase1/per_query/<run_id>/`, filas fuera de Git):

| candidato | run_id | salida | descarga (s) | carga (s) | ms/par | pico (MB) |
|---|---|---|---|---|---|---|
| base | 20261125T160918-00526378 | 0 | 0,0 | 4,5 | 1,21 | 656,2 |
| C3 | 20261125T161510-81805eea | 3 (medida válida) | 0,9 | 6,3 | 2,93 | 2307,4 |
| C1 | 20261125T184006-de918442 | 3 (medida válida) | 1,0 | 6,1 | 2,79 | 2307,4 |
| C4 | 20261125T184524-2dd6afc6 | 3 (medida válida) | 2,4 | 5,9 | 1,21 | 1186,4 |

Salida 3 = `quality_failed`: la calidad no pasa el corte, pero la medida vale.
C4 es binario (solo apoya o no apoya, nunca contradice): solo referencia, no elegible solo.
C2 se midió en V02 (FS 0,0949/recall 0,5778 con el umbral del servicio), sin filas EU.

# Selección del verificador (reglas congeladas del ciclo V)

Hardware: Skynet RTX 5080 16 GiB, CUDA. Base: MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7 @ b5113eb38ab63efdd7f280f8c144ea8b13f978ce.
Cada celda FS/recall lleva n e intervalo de Wilson del FS al 95 %.

## Candidatos NLI (con umbral elegido en selección)

| candidato | umbral | selección | confirmación | global | EU dev | R1 | R2 | R3 | elegible |
|---|---|---|---|---|---|---|---|---|---|
| base | 0.90 | 0.0484/0.5134 (n=1503, Wilson [0.0360, 0.0648]) | 0.0460/0.4972 (n=1621, Wilson [0.0342, 0.0616]) | 0.0472/0.5048 (n=3124, Wilson [0.0383, 0.0580]) | 0.0377/0.4730 (n=233, Wilson [0.0174, 0.0799]) | fail | na | pass | no |
| C1 | 0.95 | 0.1060/0.6236 (n=1503, Wilson [0.0872, 0.1282]) | 0.1062/0.6144 (n=1621, Wilson [0.0879, 0.1279]) | 0.1061/0.6188 (n=3124, Wilson [0.0927, 0.1213]) | 0.0818/0.8649 (n=233, Wilson [0.0484, 0.1349]) | fail | fail | pass | no |
| C3 | 0.95 | 0.0634/0.6236 (n=1503, Wilson [0.0490, 0.0816]) | 0.0646/0.6229 (n=1621, Wilson [0.0504, 0.0825]) | 0.0640/0.6232 (n=3124, Wilson [0.0536, 0.0763]) | 0.1006/0.9189 (n=233, Wilson [0.0629, 0.1572]) | fail | fail | pass | no |
| C4 | 0.75 | 0.0369/0.5197 (n=1503, Wilson [0.0262, 0.0516]) | 0.0340/0.4802 (n=1621, Wilson [0.0240, 0.0478]) | 0.0354/0.4989 (n=3124, Wilson [0.0277, 0.0450]) | 0.0126/0.8649 (n=233, Wilson [0.0035, 0.0447]) | fail | pass | pass | no |

## Combinaciones AND(base, X): apoyo solo si los dos apoyan

| combinación | umbrales (base; X) | selección | confirmación | EU dev | R1 | R2 | elegible |
|---|---|---|---|---|---|---|---|
| AND(base,C1) | 0.60; 0.95 | 0.0530/0.5071 (n=1503, Wilson [0.0400, 0.0700]) | 0.0493/0.5099 (n=1621, Wilson [0.0370, 0.0653]) | 0.0063/0.6081 (n=233, Wilson [0.0011, 0.0348]) | fail | pass | no |
| AND(base,C3) | 0.60; 0.95 | 0.0403/0.5087 (n=1503, Wilson [0.0291, 0.0556]) | 0.0350/0.5226 (n=1621, Wilson [0.0249, 0.0491]) | 0.0314/0.6216 (n=233, Wilson [0.0135, 0.0715]) | pass | pass | sí |
| AND(base,C4) | 0.50; 0.65 | 0.0311/0.5008 (n=1503, Wilson [0.0215, 0.0449]) | 0.0340/0.4972 (n=1621, Wilson [0.0240, 0.0478]) | 0.0063/0.6757 (n=233, Wilson [0.0011, 0.0348]) | fail | pass | no |

## Ganador

AND(base,C3)
