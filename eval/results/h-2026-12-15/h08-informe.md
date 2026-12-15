# Informe del ciclo H: ¿puede un LLM revisar las respuestas mejor que B1?

Fecha: 2026-12-15. Escrito para Tymur, sin jerga: lo que no se explica aquí está en `DECISIONS.md` §3.72.

## Qué se quería saber

`answer` escribe una respuesta con un modelo de lenguaje (LLM) y después un verificador revisa cada frase contra los documentos. Hoy revisa `core`, con un modelo llamado B1. B1 tiene un fallo conocido: en una medición anterior (`DECISIONS.md` §3.69) dio por buenas el 37 % de las frases que la IA se inventa (falso apoyo, FS). El recall es el porcentaje de frases buenas que el verificador reconoce como buenas. La pregunta: ¿un LLM revisando cada frase lo hace mejor?

## Qué se hizo

1. Se partió MEMERAG-es (frases de respuestas de IA, juzgadas por personas) en dos mitades. La mitad A es de práctica. La mitad B es el examen y **no se ha abierto**.
2. Se construyó el modo `verifier=llm` en `answer`. Por defecto sigue todo igual (`nli`).
3. Se fijaron las reglas de aprobado antes de medir (`training/PLAN.md`). Codex las revisó dos veces.
4. Se midieron tres modelos locales en Skynet, solos y combinados con B1 («B1 y LLM»: una frase solo vale si los dos la aceptan). Y seis modelos remotos como referencia.
5. Se midió el acuerdo entre B1 y el LLM con respuestas reales del golden set.
6. Se añadió la política `ANSWER_UNSUPPORTED_POLICY`: `mark` (por defecto, solo marca) o `remove` (quita del texto las frases sin respaldo).

## Resultado

En la mitad A, B1 deja pasar el 31,2 % de las frases inventadas y reconoce el 70,2 % de las buenas.

| Verificador | Frases inventadas que acepta (menos es mejor) | Buenas que reconoce | ¿Aprobaría? |
|---|---:|---:|---|
| `qwen3.5:4b` solo | 44,1 % | 79,8 % | No |
| `qwen3.5:9b` solo | 49,5 % | 83,3 % | No |
| `gemma4:e4b` solo | 57,0 % | 88,9 % | No |
| B1 y `qwen3.5:4b` | 21,5 % | 64,1 % | No |
| B1 y `qwen3.5:9b` | 24,7 % | 65,7 % | No |
| B1 y `gemma4:e4b` | 22,6 % | 68,2 % | No (65 % de probabilidad de aprobar; hacía falta 80 %) |

**Conclusión según las reglas: no hay candidato.** Los modelos locales pequeños son más indulgentes que B1, no menos. Por eso no se abrió la mitad B y no se adopta nada. El servicio de producción no cambia.

La pista más prometedora es «B1 y `gemma4:e4b`»: baja el falso apoyo unos nueve puntos y pierde dos de recall. Falta un ciclo nuevo, con reglas nuevas, para probarlo. No se retocó nada tras ver los resultados.

### Referencia con modelos remotos (no pueden ser verificador, ver abajo)

| Modelo | Frases inventadas que acepta | Buenas que reconoce |
|---|---:|---:|
| `qwen3.8-flash` | 19,4 % | 69,7 % |
| `deepseek-v4.1-flash` | 19,4 % | 69,7 % |
| `glm-5.3-flash` | 34,4 % | 81,8 % |

Los dos primeros bajan el falso apoyo doce puntos con una baja de 0,5 puntos de recall. Es lo mejor que se ha medido, pero con tres avisos: es práctica y no examen; tardan de 15 a 45 segundos por frase en el peor caso (por la red); y pueden haber visto estos datos al entrenar. `gpt-oss-120b` (Groq) se quedó en 104 de 291 frases por la cuota; `qwen3.8-27b` (Groq) no llegó a puntuarse por la cuota diaria; Gemini hizo 12 frases porque cada llamada tardaba 86 segundos.

### Acuerdo entre B1 y el LLM (tarea 2.5)

- Frases de MEMERAG-es: kappa 0,47 con `qwen3.5:4b`. El kappa mide cuánto coinciden dos jueces descontando el azar: 0 es azar y 1 es acuerdo total.
- Respuestas reales del golden set (27 preguntas, 3 abstenciones): coinciden en 23 de 25 frases (92 %). Casi todas salen apoyadas, así que el kappa aquí (cercano a 0) no informa. Coincidir no significa acertar.
- La política `remove` localizó las 25 frases en el texto original sin fallos.

## Decisiones que tomé por ti (puedes cambiarlas)

- **D7: ningún verificador remoto en producción.** Mandar fragmentos de documentos de clientes a una empresa externa es una decisión tuya. Los remotos solo sirvieron de referencia.
- No hice `git push`, ni desplegué, ni cambié ningún valor por defecto.
- Skynet quedó como estaba: contenedores parados, sin restos, tenant de prueba borrado, claves temporales descartadas.

## Un fallo que encontré y arreglé

Al cambiar de modelo con `PUT /v1/config/llm` a otro proveedor, la clave del anterior viajaba al nuevo. Ya no: las claves solo van al destino configurado (`c0e5a53`, con tests).

## Lo que necesito de ti

1. **D7.** Si aceptas que un modelo remoto verifique en producción, se puede preinscribir un examen limpio sobre la mitad B para `qwen3.8-flash` o `deepseek-v4.1-flash`. Si no, el siguiente paso es el ciclo local con «B1 y `gemma4:e4b`».
2. **Push.** Hay commits locales sin subir.
3. **Despliegue.** Si quieres las mejoras de `answer` (política `remove`, arreglo de claves) en Skynet: `$C up -d --build answer`. `core` no cambió.

## Límites

- Cifras de práctica con 93 frases inventadas: ±10 puntos de incertidumbre.
- La mitad B sigue cerrada: el examen limpio sigue disponible.
- Codex revisó las reglas dos veces. Sus dos objeciones de la segunda ronda (explicar el supuesto de la prueba y escribir el código antes de medir) se corrigieron en `abf0a84`, pero Codex no volvió a confirmarlas antes de medir.
