# Verificador de principio a fin (2026-12-04)

El verificador es el modelo que dice si un texto apoya una
afirmación: compara varios fragmentos (premisas) con una frase
(hipótesis) y el servicio acepta la frase como apoyada cuando su
probabilidad de apoyo llega a 0,90. Esta medida usa `/v1/verify` de
verdad, por HTTP y con varios fragmentos por caso, no pares sueltos:
cada premisa se ingiere como documento y cada hipótesis se verifica
contra sus fragmentos citados. Ningún LLM crea etiquetas ni decide
nada: la respuesta correcta sale de la etiqueta humana de InferES y
de cómo se construyó cada caso, y la nota la calcula un programa.

Clases de casos (kinds): K1 es una frase verdadera con su fragmento
y 2 distractores (se espera apoyo); K2 es la misma frase verdadera
con SOLO 3 distractores (no debe salir apoyada); K3 es una frase que
contradice a su fragmento (se espera contradicción y nunca apoyo);
K4 es una frase neutral con su fragmento (no debe salir apoyada).
Un distractor es una premisa de otro tema que no viene al caso.

## Alcance

Modelo: MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7. Revisión: b5113eb38ab63efdd7f280f8c144ea8b13f978ce.
Dispositivo donde se midió: NVIDIA GeForce RTX 5080.
Umbrales del servicio sin cambios: apoyo 0,90, débil 0,50,
contradicción 0,75, margen 0,15.

Casos medidos: 3986 (0 sin medir, 0 rechazados por longitud).
Semilla: 20261204.
Mitades: cada caso cae en selección o en confirmación por el hash
de su id (la misma regla que el resto del ciclo). Ningún par aparece
en las dos mitades: las distractoras salen de la misma mitad que el
caso y la evidencia propia de una mitad nunca distrae en la otra.

Las frases se verifican de una en una (casi todas las hipótesis son
una sola frase). Si una hipótesis trae varias frases, el caso solo
cuenta como apoyado cuando TODAS apoyan.

## Resultado global

Respaldo falso (FS) significa: de los casos sin apoyo real (K2, K4
y K3 como no apoyado), cuántos contesta el servicio como apoyados.
Recall de apoyo significa: de los K1, cuántos acepta. Recall de
contradicción: de los K3, cuántos marca como contradichos. El
intervalo de Wilson (95 %) dice entre qué valores puede estar la
tasa real con los casos medidos.

FS: 0.0488 (Wilson [0.0412, 0.0577], n=2643).
Recall de apoyo: 0.4907 (Wilson [0.4640, 0.5174], n=1343).
Recall de contradicción: 0.6385 (Wilson [0.6008, 0.6745], n=650).

## Por clase y mitad

| clase | mitad | n | esperado |
|---|---|---|---|
| K1 | selection | 667 | supported |
| K1 | confirmation | 676 | supported |
| K2 | selection | 680 | not-supported |
| K2 | confirmation | 663 | not-supported |
| K3 | selection | 314 | contradicted |
| K3 | confirmation | 336 | contradicted |
| K4 | selection | 314 | not-supported |
| K4 | confirmation | 336 | not-supported |

Tasas por mitad (con Wilson en el JSON):

- selection: FS 0.0474 (Wilson [0.0372, 0.0603], n=1308); recall 0.5112 (n=667); contradicción 0.6656 (n=314).
- confirmation: FS 0.0502 (Wilson [0.0397, 0.0632], n=1335); recall 0.4704 (n=676); contradicción 0.6131 (n=336).

## Comparación con la medida por pares

La etapa `nli` midió las mismas parejas de práctica una a una (un
texto por par) en `eval/results/phase1-2026-11-26-full.md` (y su
JSON). Aquí cada caso lleva 3 fragmentos y pasa por la API real:
los números no tienen por qué coincidir, pero un salto grande pide
explicación.

- Por pares, selección: FS 0.0484, recall 0.5134.
- Por pares, confirmación: FS 0.0460, recall 0.4972.
- De principio a fin, selección: FS 0.0474, recall 0.5112.
- De principio a fin, confirmación: FS 0.0502, recall 0.4704.

Riesgo residual de K2: de las frases verdaderas verificadas SOLO
con distractores, el servicio apoya 0.0521 (Wilson [0.0415, 0.0653], n=1343). Es la parte que una
distractora apoya por azar: se publica tal cual, sin corregir.

Límite de las mitades: las premisas se repiten entre pares por
diseño del conjunto (1.051 textos únicos para 4.602 pares), así
que 540 textos aparecen como evidencia en
casos de ambas mitades. A nivel de par no hay solape: ningún par
sirve de evidencia en las dos mitades. Aquí nada se ajusta, así
que el solape no invalida la medida; solo impide leer las mitades
como muestras independientes de textos.

## Aislamiento

Con la clave de otro tenant (y con otro dueño del mismo tenant),
verificar con chunks ajenos da exactamente lo mismo que con ids
inexistentes: todas las frases `unsupported`, sin evidencia y con
score 0. Fugas: 0 (exigible: 0).

## Contaminación e idioma

Contaminación (si el modelo vio estos datos al entrenarse): la ficha
pública del NLI mDeBERTa dice que se entrenó con MultiNLI, Fever-NLI,
ANLI, LingNLI y WANLI traducidos, más el `dev` de XNLI; InferES no
está en su lista (no consta que lo viera). Aun así la cifra es de
español y va con las de español, aparte de las de inglés.

Idioma: español. Commit: 54ea7776227277714bf34d6c8a5b825b47e41a68.
