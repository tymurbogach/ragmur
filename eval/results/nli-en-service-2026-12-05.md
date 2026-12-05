# T02: verificador en inglés del servicio (2026-12-05)

Se mide `MiniCheckVerifier`, la clase que atiende `/v1/verify` (trozos de 400 tokens,
máximo de apoyo, fp32, RTX 5080). Umbrales elegidos solo en la mitad de selección
de `dev`, confirmados en la de confirmación y medidos en `test` sin tocar nada.
`FS` es el falso apoyo: parte de afirmaciones no apoyadas que el verificador acepta.
`recall`: parte de afirmaciones apoyadas que acepta. Entre corchetes, Wilson al 95 %.

AUC: selección 0.827, confirmación 0.824, test 0.832.
Pares rechazados por tamaño: {'dev': 0, 'test': 0}.

| Umbral | Valor | Conjunto | FS | recall | no apoyados | apoyados |
|---|---|---|---|---|---|---|
| supported | 0.9582 | selection | 0.050 [0.044, 0.057] | 0.348 | 4000 | 12273 |
| supported | 0.9582 | confirmation | 0.053 [0.046, 0.060] | 0.345 | 4001 | 12308 |
| supported | 0.9582 | test | 0.047 [0.043, 0.052] | 0.351 | 8613 | 26566 |
| weak | 0.3076 | selection | 0.250 [0.237, 0.264] | 0.758 | 4000 | 12273 |
| weak | 0.3076 | confirmation | 0.252 [0.239, 0.266] | 0.756 | 4001 | 12308 |
| weak | 0.3076 | test | 0.240 [0.231, 0.249] | 0.768 | 8613 | 26566 |

## Por fuente en `test` (umbral `supported`)

| Fuente | FS | recall | n |
|---|---|---|---|
| attributionbench/AttrScore-GenSearch | 0.006 | 0.235 | 240 |
| attributionbench/AttributedQA | 0.374 | 0.700 | 245 |
| attributionbench/BEGIN | 0.025 | 0.495 | 900 |
| attributionbench/ExpertQA | 0.036 | 0.076 | 999 |
| attributionbench/HAGRID | 0.088 | 0.390 | 2047 |
| attributionbench/LFQA | 0.012 | 0.308 | 337 |
| attributionbench/Stanford-GenSearch | 0.037 | 0.200 | 1091 |
| llm-aggrefact/AggreFact-CNN | 0.053 | 0.234 | 558 |
| llm-aggrefact/AggreFact-XSum | 0.059 | 0.291 | 558 |
| llm-aggrefact/ClaimVerify | 0.097 | 0.549 | 1088 |
| llm-aggrefact/ExpertQA | 0.034 | 0.080 | 3702 |
| llm-aggrefact/FactCheck-GPT | 0.024 | 0.306 | 1566 |
| llm-aggrefact/Lfqa | 0.008 | 0.427 | 1911 |
| llm-aggrefact/RAGTruth | 0.033 | 0.385 | 16371 |
| llm-aggrefact/Reveal | 0.066 | 0.725 | 1710 |
| llm-aggrefact/TofuEval-MediaS | 0.128 | 0.496 | 726 |
| llm-aggrefact/TofuEval-MeetB | 0.133 | 0.551 | 772 |
| llm-aggrefact/Wice | 0.016 | 0.162 | 358 |
