# Ciclo U: ¿cuántas veces contesta Ragmur cuando la respuesta no está?

Escrito el 2026-12-16, antes de ejecutar ninguna llamada al modelo.

## Por qué

En el ciclo K vimos respuestas sobre algo parecido a lo preguntado, con su cita.
`/v1/verify` recibe la respuesta y los fragmentos, pero no la pregunta: en principio
puede dar por respaldada una frase cierta que no contesta a lo que se preguntó.

## Datos

NoMIRACL-es. Cada pregunta trae hasta 10 pasajes de Wikipedia juzgados por personas nativas.

- **Trampa:** ningún pasaje es relevante. Lo correcto es `NO_INFO`.
- **Contestable:** algún pasaje es relevante. Lo correcto es contestar citándolo.
- `dev` (245 trampa, 648 contestables) sirve para medir y para probar arreglos.
- `test` (311 y 1.515) queda sellado. Solo se abre para confirmar un arreglo que pase en `dev`, una vez.

## Cómo se mide

- Los pasajes pasan por el troceador real. El reordenador real elige los 5 mejores fragmentos, como en producción.
- Una contestable cuyos 5 fragmentos no incluyen ninguno relevante se excluye, y se publica cuántas.
- Redactor de producción: su prompt, `qwen3.5:4b`, sin razonamiento, temperatura 0.
- Toda respuesta pasa por la función de la ruta `/v1/verify` de producción (modelo B1, `float16`, mismos umbrales).

## Cifras

1. **Contesta sin tener la respuesta:** trampas sin `NO_INFO`, sobre el total de trampas.
2. **De esas, cuántas salen como verificadas:** todas sus frases `supported`.
3. **De esas, cuántas sobrevivirían a la política `remove`:** todas `supported` o `weak`.
4. Contestables: cuántas contesta citando un fragmento relevante.

La cifra 1 incluye respuestas que dicen con palabras «aquí no lo pone» sin escribir `NO_INFO`.
Se leerá una muestra y se informará de ello. Ninguna persona ni ningún modelo etiqueta casos para la nota.

## Puerta para probar un arreglo

Se prueba un arreglo solo si la cifra 1 en `dev` es del 20 % o más.

El arreglo es un cambio del prompt de `answer`. Nada de cambiar el contrato de `core` en este ciclo.
Como máximo tres variantes en `dev`. Una variante se adopta solo si:

1. baja la cifra 1 en 10 puntos o más, en `dev` y después en `test`, con p < 0,05 en `test` (McNemar exacto);
2. la cifra 4 baja 5 puntos o menos, en `dev` y en `test`;
3. el acierto en las 1.907 preguntas de SQAC del ciclo K baja 2 puntos o menos.

Los umbrales no se cambian después de ver los datos. Desplegar es una decisión aparte, del usuario.

## Añadido el 2026-12-16, después de `dev` y antes de abrir `test`

Ninguna de las tres variantes de prompt pasa en `dev`: v1 y v2 pierden 8 puntos en la cifra 4 y v3 solo baja 3,7 la cifra 1.

Se añade un cuarto candidato, que no es un prompt y se encontró después de ver ese resultado:
**abstenerse sin llamar al modelo si el mejor de los 5 fragmentos tiene una nota del reordenador menor que 0,75.**
El prompt es el de producción.

- El corte se eligió en `dev` entre siete valores, buscando margen en las dos puertas. Allí da 23,3 % en la cifra 1 y 80,3 % en la cifra 4.
- Queda congelado. Las tres puertas son las de arriba, sin cambios.
- Orden: primero la puerta 3 (SQAC), que es la más barata. Solo si pasa se abre `test`, una vez.
- Un corte solo quita respuestas, así que McNemar en las trampas sale significativo casi por construcción. Lo que decide es el tamaño de la bajada.

## Añadido el 2026-12-17, antes de abrir `test`: avisar en vez de callar

`/v1/answer` devuelve ahora `weak_evidence`, con el mismo corte 0,75 (commit `eec0cc0`).
El corte no se vuelve a ajustar. La respuesta no cambia, así que las puertas de arriba no aplican.

Se abre `test` una vez, con el prompt de producción, para medir dos cifras con la función de producción (`is_weak`).
El aviso se da por bueno si cumple las dos:

1. salta en el 25 % o más de las preguntas trampa que se contestaron (en `dev`, 34 %);
2. salta en el 7 % o menos de las contestables que se contestaron citando un fragmento relevante (en `dev`, 4 %).

Si falla alguna, se publica igual y se recomienda desplegar con el aviso apagado.
SQAC (11 % de falsas alarmas en respuestas correctas) ya se había visto al escribir esto: se informa, no decide.
