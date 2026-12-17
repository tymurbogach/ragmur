# F06: decir cuándo dos fuentes no se ponen de acuerdo

Escrito antes de generar ninguna respuesta con el prompt nuevo.

## Qué se prueba

Añadir una sexta regla al prompt del redactor:

> (6) Si dos fragmentos dan datos distintos para lo que se pregunta, no elijas uno: dilo y da los dos, cada uno con su cita.

Lo demás no cambia: `qwen3.5:4b`, temperatura 0, 5 fragmentos.

## Cómo se mide

- **Casos con conflicto** (119, todos los que se pueden construir): preguntas de SQAC `test` cuya respuesta humana contiene un solo número de 2 a 4 cifras y que el 4b acierta hoy. Uno de los otros cuatro fragmentos se cambia por una copia del fragmento bueno con ese número sumándole 7. La respuesta correcta sale de la construcción.
- **Declara el conflicto**: la respuesta contiene los dos números. Lo cuenta un programa.
- **Que no estropee lo demás**: las 1.907 preguntas de SQAC `test` sin tocar y las 245 trampas de NoMIRACL-es `dev`.

## Puertas

Se adopta solo si cumple las tres:

1. Declara el conflicto en el 50 % o más de los 119 casos, y en 20 puntos más que el prompt de hoy.
2. El acierto por contención en SQAC baja 1 punto o menos sobre el 62,0 %.
3. Las trampas de `dev` contestadas no suben de 97 (hoy 87).

Se mide primero la puerta 1. Si falla, no se gastan las otras dos.
