# Ciclo F: resultado

Medido el 2026-12-17 en Skynet (RTX 5080), con `qwen3.5:4b` como redactor. «Antes» es producción en `c8fa1d9`. «Ahora» es lo desplegado al cerrar el ciclo.

## Qué cambió

Dos cosas, las dos solo en inglés y las dos en `answer`. `core` (fase 1) no cambió: ninguna mejora de fase 1 pasó sus puertas.

1. Las preguntas en inglés llevan la línea `Answer in English.` (`DECISIONS.md` §3.83).
2. Las respuestas en inglés pasan una autorrevisión, y el corte de búsqueda floja sube de 0,75 a 1,75 (§3.82).

## Antes y ahora

| Examen | Antes [IC 95 %] | Ahora [IC 95 %] | p (pareado) |
|---|---:|---:|---:|
| Inglés, acierta (MLQA-en, 1.500) | 65,1 % [62,6 – 67,4] | **69,1 % [66,7 – 71,4]** | < 0,001 |
| Inglés, contesta en español por error (MLQA-en) | 10,2 % (143 de 1.400) | **0,3 % (4 de 1.389)** | |
| Inglés, se inventa algo y no avisa (NoMIRACL-en, 342 trampas) | 40,6 % [35,6 – 45,9] | **29,8 % [25,2 – 34,9]** | < 0,001 |
| Inglés, aviso en una respuesta buena (NoMIRACL-en) | 2,9 % [2,2 – 3,8] | 6,1 % [5,1 – 7,4] (peor) | |
| Español, acierta (MLQA-es) | 56,3 % [53,8 – 58,8] | igual | |
| Español, se inventa algo y no avisa (NoMIRACL-es, 311 trampas) | 22,2 % [17,9 – 27,1] | igual | |
| Español, aviso en una respuesta buena (NoMIRACL-es) | 4,0 % [3,0 – 5,3] | igual | |

**Tiempo:** la redacción tarda lo mismo (p50 0,49 s antes, 0,47 s ahora, MLQA-en). La autorrevisión añade 0,30 s (p50) a cada respuesta en inglés. En español no se añade nada.

**Límites de estas cifras:**
- NoMIRACL-en `test` se leyó más de una vez en el ciclo (con la regla de §3.81, con la autorrevisión sola y con el arreglo de idioma). Corte y listón se congelaron en `dev` y no se tocaron después.
- El español se da por igual porque su prompt, su corte y su código de respuesta no cambiaron.
- Las «trampas» de NoMIRACL tienen ruido: en algunas los fragmentos sí traen la respuesta (ver ejemplos).

## Ejemplos

Elegidos con semilla 20261217 entre los casos que cambiaron.

**Contestaba en español y fallaba; ahora acierta** (53 casos así en MLQA-en):

- *Where are Winston and Julia kept?*
  - Antes: «Winston y Julia son encarcelados en el Ministerio del Amor [1].»
  - Ahora: «Winston and Julia are imprisoned in the Ministry of Love [1].»
- *What part of the world criticized TRIPS the most?*
  - Antes: «No se especifica en los fragmentos proporcionados qué parte del mundo criticó más a TRIPS…»
  - Ahora: «Developing countries, academics, and non-governmental organizations have criticized TRIPS. [1]»

**Se inventaba la respuesta sin decir nada; ahora sale el aviso** (28 casos así en NoMIRACL-en):

- *When was Hafiz the poet born?* Contesta con el nacimiento de otros dos Hafiz (1871 y 1931). Ahora avisa.
- *How old is Tibet?* Contesta con la antigüedad de las piezas de un museo. Ahora avisa.
- *Who discovered the molecule?* Contesta con cuatro moléculas distintas. Ahora avisa.

**Lo que no mejora.** De los 8 casos sin aviso que se apartaron antes de medir (`examples.json`), los 8 siguen sin aviso. Por ejemplo, *What is the name of the president of South Korea?* sigue contestando con una mezcla de presidentes. En otros, como *Who was the first Nobel prize winner for Literature?*, la «trampa» no lo era: la respuesta está en los fragmentos.

**Lo que empeora.** 41 preguntas de MLQA-en que acertaba ahora las falla (frente a 101 que fallaba y ahora acierta).

## Probado y no adoptado

| Idea | Resultado |
|---|---|
| Redactor más grande (`qwen3.5:9b`) | Acierta menos: 58,9 % frente a 62,0 % en SQAC (§3.78) |
| Verificador LettuceDetect, español e inglés | Lejos de la puerta en los dos idiomas (§3.80) |
| Mejorar la búsqueda en inglés | Techo de 5 a 7 puntos en texto y tablas; no compensa (§3.79) |
| Regla «si dos documentos se contradicen, di los dos» | Funciona, pero baja 6 puntos el acierto en inglés (§3.81) |
| Autorrevisión en español | Avisa de más inventos (19,7 % a 11,3 % sin aviso), pero sube los avisos falsos del 16 % al 29 %. Queda apagada (§3.82) |

## Vuelta atrás

- Sin el arreglo de idioma: imagen `ragmur_deploy-answer:pre-lang`.
- Sin nada de este ciclo: imagen `ragmur_deploy-answer:pre-f` y `.env.answer.pre-f` en la carpeta del despliegue.
