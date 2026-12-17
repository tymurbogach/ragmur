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

### Los apartados antes de medir

Ids fijados con semilla 20261217 sobre el «antes», antes de ver ningún «después» (`examples.json`). Se cuentan todos, mejoren o no.

**Inglés, 4 respuestas buenas.** Dos salían en español y ahora salen en inglés. Ninguna de las 4 recibe un aviso falso.

- *Who is David Ray Stephens?*
  - Antes: «David Ray Stephens es un compositor independiente, artista grabador y productor discográfico estadounidense…»
  - Ahora: «David Ray Stephens is an American independent songwriter, recording artist, and record producer based in Camarillo, California [1]…»
- *Where is Spanish Bay located?*
  - Antes: «Spanish Bay es una bahía en la provincia canadiense de Nueva Escocia [1]…»
  - Ahora: «Spanish Bay is located on the Atlantic coast of Cape Breton Island in the Canadian province of Nova Scotia [1]…»
- *What is 2015 Pan American Games officially called as?* y *When was Berlin wall built?*: acertaba y sigue acertando.

**Inglés, 8 respuestas trampa que salían sin aviso.** Las 8 siguen sin aviso.

- *When was Marlboro founded?* y *Can you tour the Beacham Theatre?* salían en español y ahora salen en inglés, pero sin aviso. La de Beacham contesta «sí» apoyándose en unas fiestas, que no es lo que se pregunta.
- *What is the name of the president of South Korea?* sigue mezclando varios presidentes.
- *Who was the first Nobel prize winner for Literature?*, *Who first introduced the concept of mathematical functions?*, *How large is Wichita Falls?* y *When were Peter III and Catherine the Great married?*: la respuesta parece correcta con esos fragmentos. NoMIRACL las etiqueta como trampa.
- *When was the electrostatic machine invented?*: contesta, sin aviso, igual que antes.

**Español, 8 trampas y 4 buenas.** Sin cambios: el sistema en español es el mismo. Por ejemplo, *¿En qué idioma se inicia la canción "I've Got The Power" de Snap?* sigue contestando de quién es un sampleo, sin aviso. *¿Cuál es el Dan máximo en kárate?* sigue contestando bien: el 10º Dan.

**Deacon Blue**, probado en la página desplegada con un documento sobre CN Blue:

- *¿Quién es el baterista de CN Blue?* → «El baterista de la banda CN Blue es Kang Min-hyuk [1].» Verificado.
- *¿Quién es el baterista de Deacon Blue?* → «Eso no lo encuentro en tus documentos.»

Es comportamiento en español de antes de este ciclo. Se comprueba aquí que sigue en pie; no es una mejora del ciclo F.

### Elegidos después, entre los que mejoraron

Muestra con semilla entre los casos que cambiaron. Enseñan cómo es una mejora; no dicen cada cuánto ocurre.

**Contestaba en español y fallaba; ahora acierta** (53 casos así en MLQA-en):

- *Where are Winston and Julia kept?*
  - Antes: «Winston y Julia son encarcelados en el Ministerio del Amor [1].»
  - Ahora: «Winston and Julia are imprisoned in the Ministry of Love [1].»
- *What part of the world criticized TRIPS the most?*
  - Antes: «No se especifica en los fragmentos proporcionados qué parte del mundo criticó más a TRIPS…»
  - Ahora: «Developing countries, academics, and non-governmental organizations have criticized TRIPS. [1]»

**Contestaba a otra cosa sin decir nada; ahora sale el aviso** (28 casos así en NoMIRACL-en):

- *When was Hafiz the poet born?* Contesta con el nacimiento de otros dos Hafiz (1871 y 1931). Ahora avisa.
- *How old is Tibet?* Contesta con la antigüedad de las piezas de un museo. Ahora avisa.
- *Who discovered the molecule?* Contesta con cuatro moléculas distintas. Ahora avisa.

### Lo que empeora

- 41 preguntas de MLQA-en que acertaba ahora las falla (frente a 101 que fallaba y ahora acierta).
- Contesta a algo menos de preguntas de MLQA-en: 93,3 % antes, 92,6 % ahora.
- La línea en inglés solo se añade si el detector reconoce la pregunta como inglesa. Una pregunta muy corta puede quedarse sin ella.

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
