# Ciclo K: ¿contesta mejor Ragmur con 10 fragmentos que con 5?

Escrito el 2026-12-16, antes de ejecutar ninguna llamada al modelo.

## Por qué

Hoy `answer` da 5 fragmentos (trozos de documento) al LLM redactor. El ciclo J vio
que con 10 el fragmento correcto está entre ellos más veces. Eso no dice que la
respuesta mejore: con más texto el modelo también puede liarse o inventar.

## Cómo se mide

- Preguntas: las de `test` de SQAC, escritas en español por personas y con respuesta corta humana.
- Índice: los párrafos de SQAC escondidos entre los 300.000 párrafos de Wikipedia del ciclo J.
- Búsqueda: modelos y código reales de `core`. Se busca una vez por pregunta.
- Brazos: los 5 primeros fragmentos contra los 10 primeros de la misma lista.
- Redactor: el de producción. `qwen3.5:4b`, sin razonamiento, temperatura 0, 1.024 tokens de salida, contexto 8.192.
- Caso «la respuesta está»: todas las preguntas, con lo que la búsqueda devolvió.
- Caso «la respuesta no está»: 600 preguntas (semilla 20261216) sin el párrafo de oro
  ni ningún fragmento que contenga la respuesta. Lo correcto es `NO_INFO`.
- Nota: la calcula `eval/phase1/topk.py`. Acierto = la respuesta humana aparece en la respuesta.

## Puerta

Se recomienda pasar a 10 solo si se cumplen las tres:

1. Los aciertos suben 2 puntos o más, con p < 0,05 (McNemar exacto, pareado).
2. Cuando la respuesta no está, las respuestas inventadas suben 3 puntos o menos.
3. La mediana del tiempo de redacción sube 1 segundo o menos (RTX 5080).

Si falla una, `answer_top_k` se queda en 5. Los umbrales no se cambian después de ver los datos.

## Límites conocidos

- Una respuesta correcta dicha con otras palabras cuenta como fallo. Afecta a los dos brazos.
- Algunas preguntas de SQAC se escribieron mirando su párrafo y no se entienden solas.
- «La respuesta no está» se construye por coincidencia de texto: otro fragmento podría contenerla con otras palabras.
- No mide la verificación posterior, que con 10 fragmentos tiene más texto que leer.
