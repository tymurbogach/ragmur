# X02: el verificador actual en respuestas reales de IA

Fecha: 2026-12-08. Run `x-20261208`, RTX 5080 en Skynet. Datos: MEMERAG (`data/memerag/`), CC BY-NC 4.0. Cada fragmento del contexto es una cita y se puntúa como en `/verify`. Medido antes de entrenar nada.

*Recall*: frases ciertas que el verificador reconoce. *Falso apoyo*: frases no respaldadas que da por buenas. Entre corchetes, intervalo de Wilson al 95 %.

| Conjunto | Verificador y umbral | Frases (sí + no) | Recall | Falso apoyo |
|---|---|---:|---:|---:|
| **MEMERAG español** | mDeBERTa `b5113eb`, 0,90 | 370 + 185 | 53,2 % [48,2 a 58,3] | **39,5 %** [32,7 a 46,6] |
| MEMERAG inglés | MiniCheck, 0,9582 | 261 + 126 | 36,0 % [30,4 a 42,0] | 19,0 % [13,1 a 26,8] |
| EU dev (documentos) | mDeBERTa, 0,90 | 74 + 159 | 47,3 % [36,3 a 58,5] | 3,1 % [1,4 a 7,1] |
| InferES `confirmation` | mDeBERTa, 0,90 | 663 + 890 | 52,0 % [48,2 a 55,8] | 4,6 % [3,4 a 6,2] |
| SEAHORSE-es `validation` | mDeBERTa, 0,90 | 776 + 539 | 38,8 % [35,4 a 42,3] | 27,6 % [24,0 a 31,6] |

## Qué significa

- **En respuestas escritas por una IA, el verificador español da por buenas 4 de cada 10 frases que los expertos marcan como no respaldadas.** Las prácticas anteriores (frases sueltas y documentos con afirmaciones construidas) daban un 2 a 5 % y no lo mostraban.
- Comparación de idiomas en el mismo examen: el área bajo la curva (0,5 es azar, 1 es perfecto) es 0,60 en español y 0,66 en inglés. Los dos idiomas van mal en este caso; el español, algo peor. No son las mismas frases en los dos idiomas.
- Para no pasar del 5 % de falso apoyo en MEMERAG, el recall caería al 6,5 % en español y al 18 % en inglés.

Cifras de los umbrales actuales del servicio. No se ha ajustado nada con ellas.
