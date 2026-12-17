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
