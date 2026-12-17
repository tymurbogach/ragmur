# ¿Contesta mejor Ragmur con `qwen3.5:9b` que con `qwen3.5:4b`?

Escrito el 2026-12-17, antes de generar ninguna respuesta con el 9b para esta medición.

## Por qué

La búsqueda en español está cerca de su techo (`DECISIONS.md` §3.77). La palanca barata que queda es el redactor.

## Cómo

Solo cambia el modelo. Mismo prompt, mismos 5 fragmentos, temperatura 0, sin razonamiento, Ollama 0.40.14, contexto 8192, RTX 5080.

- 1.907 preguntas de SQAC `test`, con los fragmentos guardados en el ciclo K.
- Los 600 casos del ciclo K sin la respuesta en los fragmentos.
- Las 245 preguntas trampa de NoMIRACL-es `dev`, con los fragmentos guardados en el ciclo U.

Las cifras del 4b son las ya medidas en esos ciclos con los mismos fragmentos.
La nota la calcula un programa: contención de la respuesta humana y F1 de tokens sin marcadores de cita.

## Puertas

Se recomienda el 9b solo si cumple las cinco:

1. Acierto por contención en SQAC: +2 puntos o más sobre el 62,0 %, con p < 0,05 (McNemar exacto pareado).
2. F1 medio de tokens en SQAC: no baja. Impide ganar la puerta 1 escribiendo más largo.
3. Abstención en los 600 casos sin respuesta: baja 3 puntos o menos.
4. Preguntas trampa de NoMIRACL `dev` contestadas: no suben de 87 de 245.
5. Mediana de redacción en SQAC: sube 1 s o menos. El arnés tiene la GPU para sí; en producción será más.

Ponerlo en producción es una decisión aparte, del usuario, y antes hay que comprobar que cabe en la VRAM junto a los modelos de `core`.
