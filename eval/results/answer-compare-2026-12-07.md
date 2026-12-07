# Comparación de modelos de lenguaje para `answer` (2026-12-07)

Cifras de fase 2: no se mezclan con las de fase 1. Instrumento y reglas: `eval/answer_compare.py` (commit `288a47e`, fijadas antes de ejecutar). Resúmenes por modelo: `eval/results/answer-compare-2026-12-07/`.

## Condiciones

- 100 preguntas de la mitad `dev` de XQuAD-es con los 5 fragmentos que devolvió nuestra búsqueda. La reserva sellada no se leyó.
- 99 casos con la respuesta en los fragmentos y 100 sin ella. Los cuatro modelos reciben los mismos 199 casos, el mismo prompt de `answer`, temperatura 0 y 1024 tokens de salida.
- Locales: Ollama 0.40.14, contexto 8192, razonamiento apagado, RTX 5080 de 16 GB con `core` en marcha y sin carga. La latencia incluye el túnel SSH desde el portátil.
- Gemini: API de Google, nivel gratuito, razonamiento por defecto. La latencia incluye la red.

## Resultados (intervalo de Wilson al 95 %)

| Modelo | Acierta | Cita el fragmento correcto | Se abstiene teniendo la respuesta | Se abstiene sin tenerla |
|---|---:|---:|---:|---:|
| `qwen3.5:4b` | 88,9 % (81 a 94) | 97,0 % (91 a 99) | 0,0 % (0 a 4) | 81,0 % (72 a 87) |
| `qwen3.5:9b` | 80,8 % (72 a 87) | 84,8 % (76 a 91) | 14,1 % (9 a 22) | 95,0 % (89 a 98) |
| `gemma4:e4b` | 83,8 % (75 a 90) | 91,9 % (85 a 96) | 3,0 % (1 a 9) | 84,0 % (76 a 90) |
| `gemini-2.5-flash` | 82,8 % (74 a 89) | 85,9 % (78 a 91) | 8,1 % (4 a 15) | 93,0 % (86 a 97) |

| Modelo | Memoria extra de la tarjeta | Total con `core` | Latencia p50 | p95 |
|---|---:|---:|---:|---:|
| `qwen3.5:4b` | 4,1 GB | 11,4 de 15,9 GB | 0,40 s | 0,80 s |
| `qwen3.5:9b` | 6,6 GB | 13,9 de 15,9 GB | 0,36 s | 0,73 s |
| `gemma4:e4b` | 5,0 GB | 12,3 de 15,9 GB | 0,26 s | 0,39 s |
| `gemini-2.5-flash` | ninguna | 7,3 de 15,9 GB | 0,87 s | 9,02 s |

La memoria es el máximo de `nvidia-smi` (muestreo cada 15 s) menos los 7.467 MiB previos. 1 GB aquí son 1.024 MiB.

## Cómo leerlo

En **acierto** los cuatro intervalos se solapan: esta prueba no distingue cuál acierta más. La diferencia clara está en la **abstención**: `qwen3.5:9b` calla más cuando falta la respuesta (89 a 98 frente a 72 a 87 de `qwen3.5:4b`), y también cuando no falta (9 a 22 frente a 0 a 4). Elegir modelo es elegir qué error se tolera más. `gemma4:e4b` es el punto medio y el más rápido.

## Límites

- **La memoria se midió con `core` sin carga.** `core` en reposo ya varía (7.467 MiB al medir, 8.229 MiB más tarde). Con `qwen3.5:9b` el margen puede quedar cerca de 1,3 GB y no se ha probado bajo carga.
- **Las cifras de memoria valen para contexto 8192 y una petición a la vez.** El Ollama general de Skynet usa contexto 32768 y no cabría igual. Los dos contenedores Ollama existentes usan además el mismo puerto.
- **El programa puntúa por palabras exactas.** Una respuesta correcta con otras palabras cuenta como fallo.
- **Algunos casos "sin respuesta" sí la tienen.** Ejemplo: un fragmento escribe «llamadaNueva Holanda» sin espacio y el programa no ve la respuesta. De los 5 casos que los tres locales contestaron, al menos 2 eran contestables. Las tasas de la última columna son, por tanto, aproximadas. Las reglas no se cambiaron después de ver los resultados.
- **`qwen3.5:4b` a veces dice que no está con sus propias palabras** en vez de `NO_INFO` (5 de sus 19 respuestas sin información, según una búsqueda de frases hecha después). `answer` lo trataría como una respuesta.
- **Es una prueba fácil:** preguntas cortas sobre párrafos de Wikipedia. No mide resúmenes, respuestas que juntan varios fragmentos ni documentos reales largos.
- El verificador de `core` comprueba que una frase esté respaldada por el documento, no que conteste a la pregunta.
- **Muse Spark no se midió:** no hay clave y el modelo entrena con lo que recibe (`DECISIONS.md` §3.53).
