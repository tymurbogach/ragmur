# Plan: contestar en inglés a las preguntas en inglés

Escrito el 2026-12-17, antes de medir.

## El fallo

El redactor contesta en español a alrededor del 10 % de las preguntas en inglés (143 de 1.400 respuestas en MLQA-en; 179 de 1.867 en NoMIRACL-en `test`). La regla «responde en el idioma de la pregunta» del prompt no basta, porque el prompt está en español.

## El candidato

Uno solo: si la pregunta se detecta como inglesa, el mensaje de usuario termina con la línea `Answer in English.`. El prompt de una pregunta en español queda idéntico, byte a byte. Sin más redacciones ni ajustes después de ver el resultado.

## Puertas

Se compara con lo desplegado hoy: redactor `4b`, corte 1,75 y revisión `blind` con listón 0,929450034598652. NoMIRACL-en `test` ya se ha leído antes; se dice aquí. No se ajusta nada con él.

| Puerta | Hoy | Pasa si |
|---|---:|---|
| 1. Respuestas en español a preguntas de MLQA-en (1.500) | 10,2 % | 2 % o menos |
| 2. Acierto en MLQA-en (1.500) | 65,1 % | 64,1 % o más |
| 3. Trampas sin aviso, NoMIRACL-en `test` (342) | 104 | 115 o menos |
| 4. Falsas alarmas, NoMIRACL-en `test` | 6,4 % | 8,0 % o menos |

Entra solo si pasan las cuatro. Si falla una, se queda como está y se anota.
