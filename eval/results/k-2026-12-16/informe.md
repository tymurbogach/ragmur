# ¿Contesta mejor Ragmur con 10 trozos que con 5?

**No. Se queda en 5.** Medido el 2026-12-16 en Skynet (RTX 5080), con el modelo que usa producción (`qwen3.5:4b`).

## Qué hicimos

Cogimos 1.907 preguntas en español con su respuesta escrita por una persona (examen SQAC).
Escondimos sus textos entre 300.000 párrafos de Wikipedia.
Para cada pregunta buscamos una vez, y le pedimos la respuesta a la IA dos veces: con los 5 primeros trozos y con los 10 primeros.

## Resultado

| | 5 trozos | 10 trozos |
|---|---:|---:|
| Acierta | **62,0 %** (1.183) | 61,4 % (1.170) |
| Dice «no lo sé» teniendo textos delante | 6,7 % | 7,8 % |
| Tiempo de redacción, caso típico | 0,50 s | 0,62 s |
| Tiempo de redacción, 1 de cada 20 peor | 1,4 s | 2,3 s |

La diferencia de aciertos es ruido (p = 0,37): con 10 acertó 84 que antes fallaba y falló 97 que antes acertaba.

## Por qué

| Dónde estaba el trozo bueno | Preguntas | Acierta con 5 | Acierta con 10 |
|---|---:|---:|---:|
| Entre los 5 primeros | 1.469 | 1.141 | 1.121 (−20) |
| Entre el 6 y el 10 | 45 | 5 | 16 (+11) |
| Ni entre los 10 | 393 | 37 | 33 (−4) |

Los trozos 6 a 10 sí rescatan alguna pregunta. Pero son pocas, y el texto de más despista en más preguntas de las que rescata.

## La puerta

Fijada antes de medir, en [plan.md](plan.md).

- Acertar 2 puntos más: **no** (−0,7).
- Inventar 3 puntos más como mucho cuando la respuesta no está: sí (−0,5).
- Tardar 1 segundo más como mucho: sí (+0,12).

## Algo que hemos visto de paso

En 600 preguntas le quitamos a propósito los trozos con la respuesta.
Lo correcto era decir «no lo sé», y contestó algo el 56 % de las veces, igual con 5 que con 10.

Ese 56 % está inflado: hay preguntas que no se entienden solas («¿Dónde aterrizó el avión?») y otras que contestó bien con otro texto.
Pero leyendo ejemplos aparece un fallo real: **contesta sobre otra cosa parecida**.
Le preguntan qué cargo tiene Joseba Egibar y responde, con su cita, sobre Joseba Etxeberria.

Esto es una observación sobre 25 respuestas leídas, no una medición. No sabemos todavía con qué frecuencia pasa.

## Límites

- «Acierta» significa que la respuesta humana aparece tal cual. Una respuesta buena con otras palabras cuenta como fallo, por eso el 62 % es bajo. Afecta igual a 5 y a 10.
- Es un solo examen (Wikipedia y noticias) y un solo modelo. Con un modelo más grande el resultado podría ser otro.
- No se midió la verificación posterior, que con 10 trozos tardaría más.

Comprobado de paso: ninguna de las 1.907 búsquedas devolvió textos de otro cliente ni de otro usuario.

## Exámenes publicados que hemos encontrado

Descargados en `~/.local/share/ragmur/external-benchmarks/`:

| Examen | Preguntas en español | Para qué nos sirve | Licencia |
|---|---:|---|---|
| [SQAC](https://huggingface.co/datasets/PlanTL-GOB-ES/SQAC) | 15.036 entrenar, 1.864 ajustar, 1.910 examen | Medir y entrenar respuestas | CC BY o CC BY-SA (la ficha dice las dos) |
| [MLQA](https://github.com/facebookresearch/MLQA) es-es | 500 ajustar, 5.253 examen | Segundo examen de respuestas | CC BY-SA 3.0 |
| [NoMIRACL](https://huggingface.co/datasets/miracl/nomiracl) es | 2.163 con respuesta, 556 sin ella | **Medir si se inventa la respuesta**, con etiquetas humanas | Apache 2.0 |

Ya los teníamos bajados y sin usar para esto:

| Examen | Qué trae | Pega |
|---|---|---|
| MIRACL-es `train` | Preguntas con el párrafo correcto, para entrenar el buscador | El buscador actual ya lo vio al entrenarse |
| MessIRve `train` | Búsquedas reales de Google con su párrafo | Solo uso no comercial |
| RagQuAS | 201 preguntas de la vida diaria con sus webs | Solo uso no comercial, y respuestas largas que un programa no puede corregir |

Vistos y descartados por ahora:

- [WebFAQ](https://huggingface.co/datasets/PaDaS-Lab/webfaq-retrieval): enorme y CC BY, pero son preguntas frecuentes rascadas de webs sin revisar. Candidato solo si algún día entrenamos el buscador.
- [UNED-RAG ES](https://portalcientifico.uned.es/documentos/6aee704373566bb0bdbc53fe): 261 preguntas hechas para esto, pero no hemos encontrado dónde se descargan los datos.
- [AbSanitas](https://huggingface.co/datasets/BSC-LT/AbSanitas): medicina, licencia que prohíbe uso comercial y obras derivadas.
- [Turismo de Valencia](https://zenodo.org/records/17384690) y el grueso del examen del BOE: las respuestas las escribió una IA, y nuestra regla es no calificar con eso.

Antes de entrenar con cualquiera hay que pasar el control de fugas: muchos salen de la misma Wikipedia, y si el texto del examen está en el entrenamiento la nota es mentira.
