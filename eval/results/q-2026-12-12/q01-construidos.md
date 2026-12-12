# Q01: casos construidos (ciclo Q, 2026-12-12)

Recuentos completos en `q01-construidos.json`. Los ficheros están fuera de Git, en `~/.local/share/ragmur/q/constructed/`. El examen no se muestra: solo recuentos.

## Qué es un caso construido

Un caso construido es una frase real de Wikipedia con, como mucho, un valor cambiado a propósito. El párrafo de donde sale es el **fragmento**: el texto que el verificador lee para decidir si la frase está apoyada. Nadie pone la etiqueta a mano: sale de la construcción. No interviene ningún LLM (modelo de lenguaje grande).

Solo hay dos tipos de valor:

- **Cantidad**: un número que no es un año (`1.500`, `1,5`, `mil quinientos`, `300 vecinos`).
- **Fecha**: un año (1000-2100) o un día con mes («3 de mayo»).

Un número corto con pista de año («en el año 70», «495 a. C.», «752 Ab urbe condita», «en el 751,», «en el novecientos once») no es una cantidad: se excluye. Así el entrenamiento, que es solo de cantidades, no ve ningún año.

Los valores se comparan ya interpretados: `1.500` y `mil quinientos` valen lo mismo.

## Las cuatro clases

| Clase | Qué es | Etiqueta |
|---|---|---|
| Positivo | La frase tal cual | Apoyada |
| Positivo difícil | El mismo valor escrito de otra forma (`1.500` → `mil quinientos`, «3 de mayo de 1990» → «3/5/1990») | Apoyada |
| Ausente | Otro valor que no está en ningún fragmento del caso | No apoyada |
| Intercambiado | Otro valor que sí está en el mismo párrafo, en otro sitio | No apoyada |

Cambio mínimo de un valor ausente: 20 % en cantidades; 2 años o más en años; otro mes o el día movido 3 o más en día con mes. Un año nuevo no cruza 2023 (el último año completo del volcado de Wikipedia, de abril de 2024): un hecho pasado no pasa al futuro, ni al revés. Cada frase nueva se vuelve a leer y debe cambiar exactamente un valor.

Reglas del intercambiado para que la frase siga siendo creíble:

- En cantidades, el valor de origen lleva detrás la misma unidad o el mismo sustantivo («300 colonos» solo se cambia por otro «… colonos»; un porcentaje, por otro porcentaje).
- En día con mes, la fecha completa resultante (día, mes y el año que tenga la frase) está escrita en el párrafo. Si no, se descarta ese origen.

## Exclusiones

Un valor dudoso nunca se cambia: se excluye y se cuenta el motivo. Ejemplos: «más de 500», «(más de 500)», «¿más de 500?», «por lo menos 300», «hacia 1990», «la década de 1980», los extremos de «entre 1990 y 1995», «entre 300 a 400», «entre un 55 % y un 78 %», «de 200 a 300», alternativas («dos o tres», «dos o en tres», «una o dos»), números pegados a letras («A4»), ordinales («1.º», «213.er»), identificadores («n.º 8», «Windows 7»), años cortos con pista («en el año 70») y números de cuatro cifras sin pista de año («1500 soldados»). En los artículos recorridos hubo 202.491 valores que se podían cambiar y 122.438 excluidos.

Antes de escribir el entrenamiento, el generador vuelve a leer cada caso y falla si el valor cambiado o mostrado es un año. Una comprobación aparte, con otras expresiones regulares (patrones de texto), no encontró ningún año en `train_quantities.jsonl`.

## Cubos de Wikipedia

Un **hash** es un número fijo que se calcula a partir de un texto: el mismo texto da siempre el mismo número. La **sal** es un texto fijo que se añade antes de calcularlo (`ragmur-q-2026-12-12:eswiki-title:`); cambiarla cambiaría el reparto. Con el hash del título, cada artículo cae en un **cubo**: entrenamiento, práctica, examen o reserva. Un artículo nunca está en dos cubos.

De la reserva solo se calcula el hash del título: su texto no se procesa ni se escribe. El recorrido para cuando se llenan las cuotas (784.000 párrafos leídos de 14 millones).

| Cubo | Cantidades | Fechas | Total |
|---|---|---|---|
| Práctica | 300 ausentes, 300 intercambiados, 300 positivos, 300 difíciles | igual | 2.400, un caso por artículo |
| Examen | 500 ausentes, 500 intercambiados, 500 positivos, 500 difíciles | igual | 4.000, un caso por artículo |
| Entrenamiento | 1.260 por clase | ninguna | 5.040 filas + 2.562 copias de relleno = 7.602 pares (tope 7.607) |

Un **relleno** es un fragmento de otro artículo que no tiene que ver con la frase, como los fragmentos sobrantes que devuelve una búsqueda. Práctica y examen llevan su párrafo y 4 rellenos de otros artículos del mismo cubo. Entrenamiento lleva un solo fragmento; las copias de relleno las añade el entrenamiento, como en M05.

## Fechas reservadas

Las fechas no entran en el entrenamiento: son el **tipo reservado**. Si Q1 mejora las fechas sin haberlas visto, la mejora no viene de copiar el generador.

## Pasada anti-fuga 2

Una **fuga** es un texto de examen o de práctica que también está en los datos de entrenamiento: inflaría la nota. Esta pasada compara los artículos de los tres cubos usados (entrenamiento, práctica y examen) con:

- los exámenes y prácticas del ciclo Q: mFACE-es, esXNLI A, RAGQuAS, MEMERAG-es, SEAHORSE `validation` e InferES `confirmation`;
- lo que B1 vio al entrenar: 13.480 textos de SEAHORSE y 1.813 de InferES de la copia de entrenamiento de Y. RAGTruth no entra: está en inglés.

El método usa **tejas**: trozos de 80 letras seguidas. Si varias tejas de un texto aparecen en el otro, los dos comparten texto. Se mira en las dos direcciones; en textos cortos se compara la frase exacta con su huella **SHA-256** (un hash de 64 cifras).

Un artículo que coincide se quita, sea del cubo que sea, y la cuota se llena con el siguiente. Se quitaron 34 artículos de entrenamiento, 37 de práctica y 29 de examen, casi todos por MEMERAG-es (que sale de Wikipedia). Los textos de B1 aparecen como motivo 4 veces en entrenamiento, 8 en práctica y 2 en examen (un artículo puede tener varios motivos). El desglose por cubo y motivo está en el JSON.

## RAGQuAS (informativo)

50 respuestas únicas, sin caracteres invisibles. Solo negativos, y solo con valores que están en sus contextos: 36 casos de 25 respuestas. Cantidades: 23 ausentes y 8 intercambiados. Fechas: 4 ausentes y 1 intercambiado. Con tan pocas fechas, su dirección queda sin definir. Hay menos casos que antes porque las reglas del intercambiado (misma unidad) y las exclusiones son más estrictas.

## Límites

- Los positivos difíciles de fecha son todos de día con mes: los años no tienen otra forma segura. Los negativos de fecha son sobre todo años (unos 87 %). Los intercambiados de día con mes son pocos (25 en práctica y 32 en examen) porque la fecha completa tiene que estar en el párrafo. Q03 y Q06 deben comparar por subtipo.
- El recorrido sigue el orden del corpus: los artículos son sobre todo los de identificador más bajo (los más antiguos).
- Longitud: el verificador lee como mucho 512 **tokens** (trozos de palabra). Con el tokenizador de bge-m3, que es el mismo del verificador B1, 2 de los 1.260 positivos de entrenamiento pasan de 512 (máximo 533); 9 de las 5.040 filas y 1 de las 2.562 copias de relleno. Q05 debe decidir si los recorta o los quita.
- Reproducir: `uv run python -m eval.construct build`. Dos ejecuciones dan los mismos SHA-256.
