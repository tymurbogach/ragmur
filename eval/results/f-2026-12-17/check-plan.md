# F04: el redactor revisa su propia respuesta

Escrito antes de ejecutar ningún prompt de revisión. Las puertas no cambian después de ver cifras.

## La idea

Después de redactar, una segunda llamada corta al mismo modelo pregunta:
«¿estos fragmentos contienen de verdad la respuesta a esta pregunta exacta?».
Si dice que no, la respuesta sale con aviso. La respuesta no se borra ni se cambia.

## De dónde sale

- Hoy el aviso solo mira la nota de la búsqueda (§3.76). En NoMIRACL-es `dev` deja sin avisar 57 de las 87 trampas que se contestan.
- Con los datos ya guardados de F01: el 9b se niega a contestar 71 de esas 87. Como revisor detectaría mucho, pero no cabe en la GPU junto a `core` y al 4b.
- El 4b con los prompts estrictos de §3.75 se niega en 30 a 40 de esas 87, con 4 % a 9 % de falsas alarmas.

## Candidatos

Tres prompts, todos con `qwen3.5:4b`, temperatura 0. Están en `eval/phase1/check.py`.

- `exact`: ve la respuesta y contesta SI o NO.
- `quote`: ve la respuesta, copia primero la frase que la sostiene y después contesta SI o NO.
- `blind`: no ve la respuesta. Solo dice si la pregunta se puede contestar con los fragmentos.

## Qué cuenta

- **Trampa sin avisar**: pregunta sin respuesta en sus fragmentos, contestada y sin ningún aviso.
- **Falsa alarma**: respuesta que cita un fragmento relevante y sale con aviso.

El aviso nuevo es «nota de búsqueda baja **o** el revisor dice que no».
Si la respuesta del revisor no se entiende, cuenta como «sí».

## Puertas

Elección en NoMIRACL `dev`, español e inglés. Un prompt es elegible si en **cada** idioma:

1. Las trampas sin avisar bajan un 30 % o más (relativo).
2. Las falsas alarmas son el 12 % o menos.

Entre los elegibles gana el que deja menos trampas sin avisar sumando los dos idiomas.

Confirmación en NoMIRACL `test`, una vez por idioma, solo con el elegido. Pasa si en **cada** idioma:

1. Las trampas sin avisar bajan un 25 % o más, con McNemar p < 0,05.
2. Las falsas alarmas son el 13 % o menos.
3. La revisión añade 1 s o menos a la mediana, en la RTX 5080.

Si pasa en un idioma y en el otro no, se activa solo en el que pasa.
Si ningún prompt llega a la puerta de `dev`, se cierra con sus números.

## Resultado de la primera ronda

Ningún prompt llegó a la puerta de `dev` (`check-dev.json`): cortan del 35 % al 84 % de las trampas sin avisar, con 15 % a 44 % de falsas alarmas. NoMIRACL `test` no se ha tocado.

## Segunda ronda, escrita antes de medirla

El fallo de la primera ronda es que un SI o NO no tiene listón que mover.
Ollama devuelve la probabilidad de cada palabra, así que el revisor puede dar un número: la probabilidad de NO.

- Señales: `exact`, `blind` y la media de las dos. Mismos prompts, sin cambiar una palabra.
- Aviso: nota de búsqueda baja **o** probabilidad de NO mayor o igual que `t`.
- `t` se elige por idioma en `dev`: el valor que menos trampas deja sin avisar con 11,5 % de falsas alarmas o menos.
- Las respuestas que se revisan son las del redactor final, con la regla de fuentes en conflicto.
- «Hoy», para calcular la bajada, es el sistema de antes: su redactor y solo la nota de búsqueda.

Las puertas no cambian: en `dev`, bajada del 30 % o más con 12 % de falsas alarmas o menos; en `test`, bajada del 25 % o más con p < 0,05, falsas alarmas del 13 % o menos y 1 s o menos añadido.
Se elige la señal que pasa en más idiomas y, a igualdad, la que deja menos trampas sin avisar. Un idioma que no llega en `dev` no lee su `test`.

## Resultado de la segunda ronda

`blind` pasa en español (35,1 % menos trampas sin avisar, 11,2 % de falsas alarmas) y se queda corta en inglés (26,9 %). Ninguna otra señal pasa.

## Tercera ronda, escrita antes de leer ningún `test`

El corte de la nota de búsqueda, 0,75, se eligió solo con español (§3.76). En inglés no tiene por qué ser ese.

- Señal fija: `blind`. No se prueban otras.
- Por idioma se eligen juntos, en `dev`, dos números: el corte de la nota de búsqueda (0,75 a 5 en pasos de 0,25) y el listón `t`. El criterio es el mismo: menos trampas sin avisar con 11,5 % de falsas alarmas o menos.
- «Hoy» sigue siendo el sistema de antes, con el corte 0,75.
- Las puertas de `dev` y de `test` no cambian. Cada idioma lee su `test` una vez.

Es la última ronda. Lo que no pase aquí se cierra.

## Medición del sistema que se despliega, escrita antes de calcularla

La regla de fuentes en conflicto se retira también en inglés: baja el acierto en MLQA-en de 65,1 % a 58,9 % (p < 0,001, `before-vs-after.json`).
El aprobado en inglés de la tercera ronda era con esa regla, así que hay que medir el sistema sin ella: redactor original, `blind` con listón 0,929450034598652 y corte 1,75.

- No se ajusta ningún número.
- Es la **segunda lectura** de NoMIRACL-en `test`, y se declara en el informe.
- Puertas, las mismas: bajada del 25 % o más, p < 0,05, falsas alarmas del 13 % o menos, 1 s o menos añadido.
- Si no pasa, el inglés se queda como estaba.
