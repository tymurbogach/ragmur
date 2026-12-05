# C01: candidatos del reordenador (2026-12-05)

Pregunta: ¿mejora la búsqueda si el reordenador recibe 50 o 100 candidatos en vez de 30?
Examen: MLDR-es completo (9.551 documentos), 200 consultas `dev` y 200 `test`. Nivel de documento.
`hit@k`: parte de consultas con un documento relevante entre los k primeros. `MRR@10`: media
de 1/posición del primer relevante (0 si no sale en los 10 primeros).

Disciplina: se elige en la mitad de selección de `dev`, se confirma en la de confirmación y
`test` solo se informa. Se cambia de 30 solo si la confirmación gana al menos 1,5 puntos de
hit@5 sin perder MRR. Ningún LLM interviene. Hardware: RTX 5080 (Skynet).

| Candidatos | Parte | n | hit@1 | hit@5 | MRR@10 |
|---|---|---|---|---|---|
| 30 | selection | 103 | 0.893 | 0.951 | 0.923 |
| 30 | confirmation | 97 | 0.969 | 1.000 | 0.985 |
| 30 | dev | 200 | 0.930 | 0.975 | 0.953 |
| 30 | test | 200 | 0.940 | 0.970 | 0.954 |
| 50 | selection | 103 | 0.893 | 0.951 | 0.919 |
| 50 | confirmation | 97 | 0.969 | 1.000 | 0.983 |
| 50 | dev | 200 | 0.930 | 0.975 | 0.950 |
| 50 | test | 200 | 0.935 | 0.970 | 0.952 |
| 100 | selection | 103 | 0.893 | 0.951 | 0.920 |
| 100 | confirmation | 97 | 0.969 | 1.000 | 0.983 |
| 100 | dev | 200 | 0.930 | 0.975 | 0.951 |
| 100 | test | 200 | 0.935 | 0.975 | 0.954 |

Mejor en selección: 30 candidatos.
Ganancia en confirmación frente a 30: hit@5 +0.000, MRR@10 +0.000.
**Decisión: 30 candidatos.**
