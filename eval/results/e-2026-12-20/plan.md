# Ciclo E: un examen de trampas nuevo para combinar lector y reordenador (2026-12-20)

## Por qué

El ciclo D (§3.91) dejó una pista viva: el lector (`deepset/xlm-roberta-large-squad2`) y la mejor nota del reordenador fallan en trampas distintas. Combinarlos podría avisar mejor. Pero NoMIRACL `test` ya se ha leído cinco veces, y hace falta un examen que nadie haya visto.

## El examen nuevo: MIRACL-es `train`

MIRACL (el conjunto del que sale NoMIRACL) trae 2.162 preguntas de entrenamiento en español. Personas nativas juzgaron cada pasaje: 10.025 relevantes y 11.506 no relevantes. NoMIRACL-es sale del `dev` de MIRACL; con `train` solo comparte 4 preguntas, que se quitan. Hasta hoy `train` solo se usó como lista de exclusión (`eval/external/messirve.py`).

**Construcción, fijada antes de mirar nada:**

1. Cada pregunta va a un solo tipo, según su huella SHA-256 (par: trampa; impar: contestable).
2. **Trampa:** la pregunta con solo sus pasajes juzgados no relevantes. Hacen falta 3 o más.
3. **Contestable:** la pregunta con todos sus pasajes juzgados. Hacen falta 3 o más no relevantes y 1 o más relevante.
4. El troceador y el reordenador reales eligen 5 fragmentos, igual que en NoMIRACL. Una contestable cuenta solo si le llega un fragmento relevante.

La etiqueta humana solo decide el tipo de caso; nunca entra como rasgo. A diferencia de NoMIRACL, aquí la trampa se fabrica quitando los pasajes buenos; pero los que quedan son pasajes que una persona juzgó no relevantes, no fragmentos parecidos del mismo artículo como en MLQA.

**Límite:** solo hay español. No hay en el disco preguntas de entrenamiento de MIRACL en inglés.

## La combinación, una sola

Regresión logística con dos rasgos: la mejor nota del reordenador y la nota del lector (la del fragmento que más contesta, como en D6a). Se ajusta en NoMIRACL-es `dev`: ya leído, pero ajustar ahí no contamina el examen. El listón se congela en `dev` a la misma falsa alarma que el corte de hoy (0,75). Ese corte también se eligió en `dev` (§3.75), así que la comparación es pareja.

## Puertas, en MIRACL-es `train`, lectura única

1. **Curva:** a la misma falsa alarma que el corte de hoy en este examen, la combinación avisa 5 puntos más de trampas o más, McNemar p < 0,05.
2. **Listón congelado:** trampas avisadas +5 puntos o más (p < 0,05) y falsas alarmas +2 puntos como mucho.

Se informa aparte, sin puerta: el lector solo, y cuánto avisa el corte de hoy en este examen.

## Tareas

| Id | Tarea | Dónde |
|---|---|---|
| E1 | Construir los casos de MIRACL-es `train` | Portátil |
| E2 | Trocear y reordenar con los modelos reales | Skynet, contenedor desechable; producción parada unos minutos |
| E3 | Notas del lector para `dev` y el examen | Skynet, sin parar producción |
| E4 | Ajustar en `dev`, congelar y guardar en un commit | Portátil |
| E5 | Leer el examen una vez | Portátil |

**Al terminar, pase o no, se para.** Si pasa, llevar el lector a un servicio lo decide Tymur (reglas 9 y 10). Si falla, se anota y la pista queda cerrada.
