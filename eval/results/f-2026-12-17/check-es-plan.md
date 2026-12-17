# Examen nuevo de la autorrevisión en español

Escrito antes de buscar ni contestar ninguna de estas preguntas.

## Por qué hay un examen nuevo

La autorrevisión suspendió en NoMIRACL-es `test` (13 % de bajada, p = 0,064; `check-exam.json`).
La causa medida es que se examinó junto con la regla de fuentes en conflicto, que por sí sola sube las trampas contestadas en español de 109 a 132 de 311 (p = 0,0014).
Sin la regla es otro sistema. NoMIRACL-es `test` ya está leído, así que se examina en preguntas nuevas.

## El sistema, congelado

- Redactor de producción en español, sin la regla de fuentes en conflicto.
- Revisor `blind`, listón 0,986439288369006.
- Corte de la nota de búsqueda: 2,0.

Los dos números se eligieron en NoMIRACL-es `dev` (38,6 % de bajada, 10,4 % de falsas alarmas). No se tocan.

## El examen

Preguntas de MLQA es-es `test` que no están en la muestra de 1.500 del marcador, por semilla, con la búsqueda real sobre el mismo índice.

- **Trampas:** 700 preguntas. A cada una se le quitan los fragmentos que contienen la respuesta humana y los del párrafo de origen, y se le dan los 5 mejores que quedan.
- **Contestables:** 700 preguntas, con sus 5 mejores fragmentos sin tocar. Solo cuentan las que tienen la respuesta entre esos 5.
- **Trampa sin avisar:** trampa contestada y sin ningún aviso.
- **Falsa alarma:** respuesta que contiene la respuesta humana y sale con aviso.

«Antes» y «después» reciben las mismas respuestas del redactor. Solo cambia el aviso.

## Puertas

Se activa en español solo si cumple las cuatro:

1. Las trampas sin avisar bajan un 25 % o más.
2. McNemar p < 0,05.
3. Falsas alarmas del 13 % o menos.
4. La revisión añade 1 s o menos a la mediana.

Se lee una vez. Si no pasa, el español se queda como estaba.
