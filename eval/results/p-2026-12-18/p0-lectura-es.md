# P0: lectura de 40 fallos de la búsqueda en español

Leídos el 2026-12-18 a mano, sin LLM. Examen: MLQA-es `dev` (500 preguntas), búsqueda de producción. Fallo: el párrafo bueno no queda entre los 5 finales. Fallan 101 de 500 (20,2 %). Los 40 salen por semilla 20261218.

## Resultado

| Clase | Casos | Ejemplos |
|---|---:|---|
| Ningún buscador lo encuentra: la pregunta no dice de qué habla | 35 | «¿Dónde entró él?», «¿Qué anticipó?», «¿Cómo llegó a llamarse?», «¿Con qué empresa se firmó el acuerdo?», «¿Qué falta el edificio?» |
| Se podía encontrar | 5 | huracanes y CPHC (queda 7.º), apellido de Ahron (7.º), proceso de «transmutación», Armada de Mongolia, idioma de interpretación |

Un caso de los 35 es ruido de etiqueta: «¿Cuándo empezó la Segunda Guerra Mundial?» devuelve el párrafo que dice «1939», pero MLQA solo da por bueno otro párrafo. Cuenta como fallo y no lo es.

## Qué significa

MLQA lo escribieron personas que tenían delante el párrafo, así que muchas preguntas dependen de él. De los 101 fallos, unos 12 (12 %) eran encontrables. Eso son unos **2 puntos de los 20** que fallan, y es lo máximo que puede ganar cualquier mejora de la búsqueda en este examen.

Los 16 puntos de «no llega a los 30 candidatos» no son margen real. Con preguntas que sí nombran su tema, la búsqueda ya acierta: MIRACL-es 99,4 %, PDF en español 99,6 % (`DECISIONS.md` §3.77).

## Consecuencia para el plan

Una mejora del primer paso (otro modelo de embedding) solo puede notarse en esos pocos casos. La puerta de P3 pide 2 puntos en `dev`, y no es alcanzable con más de unas pocas preguntas. Se mantiene, y se mira también la diferencia en los 5 casos encontrables.
