# ¿Contesta Ragmur cuando no tiene la respuesta?

**Sí, y muchas veces con el sello de «verificado». Probamos cuatro arreglos para que se calle y ninguno vale, pero hemos añadido un aviso que caza una parte.** Medido el 2026-12-16 y el 2026-12-17 en Skynet (RTX 5080), con el modelo de producción (`qwen3.5:4b`).

## Cómo lo medimos

Con NoMIRACL: preguntas en español, cada una con 10 textos de Wikipedia que una persona nativa revisó.
En unas la respuesta está. En otras, las trampa, no está en ninguno y lo correcto es contestar «no lo sé».
Para cada pregunta, el buscador de Ragmur eligió los 5 mejores trozos, contestó la IA de producción y calificó el verificador de producción.

## El problema

| | Preguntas trampa (245) | Preguntas con respuesta (639) |
|---|---:|---:|
| Contesta en vez de decir «no lo sé» | **35,5 %** (entre 30 % y 42 %) | 88,9 % |
| De lo que contesta, sale **entero verificado** | **54 %** | 60 % |
| De lo que contesta, sale verificado o dudoso | 68 % | 78 % |

La segunda fila es la importante: el verificador aprueba casi igual una respuesta a una pregunta trampa que una respuesta de verdad.
No es que funcione mal. Comprueba si la frase está respaldada por el texto, y nunca recibe la pregunta.

## Cómo falla

- **Otra cosa con nombre parecido.** «¿Quién es el baterista de Deacon Blue?» contesta con el baterista de CN Blue. Verificado.
- **Mismo tema, sin el dato.** «¿Qué representan los colores de la bandera de Brasil?» describe la bandera y no dice qué representan. Verificado.
- **Lo dice con palabras.** «Los fragmentos no contienen información sobre…», en vez de devolver `NO_INFO`. No inventa nada, pero la app lo trata como una respuesta.

El 35,5 % incluye este último caso. De 45 respuestas trampa leídas al azar, 15 eran de ese tipo.
Quitándolas, **inventar de verdad inventa alrededor de 1 de cada 4 veces**. Es una estimación por muestra.

## Los cuatro arreglos

Reglas fijadas antes de medir: bajar las trampas contestadas 10 puntos, sin perder más de 5 en las buenas ni más de 2 en el examen SQAC.

| Arreglo | Contesta trampas | Contesta bien, citando el texto correcto | |
|---|---:|---:|---|
| Como está hoy | 35,5 % | 83,9 % | |
| 1. Prompt estricto | 22,0 % | 76,1 % | No: se vuelve miedosa (−7,8) |
| 2. Prompt estricto con ejemplos | 24,9 % | 75,7 % | No: se vuelve miedosa (−8,2) |
| 3. Prompt que le hace pensar antes | 31,8 % | 81,8 % | No: apenas arregla (−3,7) |
| 4. Callar si el buscador puntúa bajo | 23,3 % | 80,3 % | No: en SQAC calla 131 respuestas correctas (−6,9) |

El cuarto es el que engaña: con este examen solo, pasaba. En otro tipo de textos el mismo corte rompe.

Los prompts 1 y 2 prohíben contestar «no lo pone» con palabras, así que parte de su bajada es un cambio de formato y no menos invención.

## Lo que sí hemos puesto: avisar en vez de callar

La nota del buscador no sirve para silenciar, pero sí para avisar.
Desde el 2026-12-17, `/v1/answer` devuelve `weak_evidence: true` cuando ningún trozo encontrado se parece mucho a la pregunta.

Lo comprobamos en la mitad de examen de NoMIRACL, que no habíamos abierto, con los mínimos escritos antes de mirar:

| | Tenía que dar | Dio |
|---|---:|---:|
| Avisa en respuestas a preguntas trampa (109) | 25 % o más | **37 %** |
| Falsa alarma en respuestas buenas (1.224) | 7 % o menos | **4 %** |

No es la solución entera: dos de cada tres trampas siguen pasando sin aviso.
Y la falsa alarma cambia con el tipo de texto: en SQAC sería del 11 %.

## Qué queda

**Que el verificador vea la pregunta.** Ataca la causa. Es más trabajo: cambia la API de `core` y hay que repetir su examen.

## Límites

- Solo Wikipedia en español y un modelo de 4.000 millones de parámetros.
- En esta medición cada trozo llevaba delante el título de su página. En producción no siempre, así que las notas del buscador pueden ser distintas.
