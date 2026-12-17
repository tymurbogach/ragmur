# F03: un detector de alucinaciones junto al verificador

Escrito antes de puntuar ningún candidato. Las reglas no cambian después de ver cifras.

## La idea

El verificador pone en verde (`supported`) una frase de la respuesta si el fragmento la apoya.
LettuceDetect (KRLabsOrg, licencia MIT) es un modelo pequeño entrenado para lo contrario:
marcar qué palabras de una respuesta no salen de los fragmentos. §3.69 lo dejó como siguiente candidato.

## Términos

- **FS** (falso apoyo): frases sin respaldo que salen en verde. Cuanto más bajo, mejor.
- **Recall**: frases con respaldo que salen en verde. Cuanto más alto, mejor.

## Datos

- Práctica: mitad A de MEMERAG-es (291 frases) y mitad A de MEMERAG-en (194 frases).
- Confirmación: mitad B de cada uno, una lectura por idioma.
- En inglés, MiniCheck ya se midió sobre MEMERAG-en entero. La mitad B solo es ciega para el candidato.

## Candidatos

| Idioma | Detector | Revisión |
|---|---|---|
| Español | `lettucedect-210m-eurobert-es-v1` | `7698129` |
| Español | `lettucedect-610m-eurobert-es-v1` | `ca07082` |
| Inglés | `lettucedect-base-modernbert-en-v1` | `bbd7783` |
| Inglés | `lettucedect-large-modernbert-en-v1` | `22296c7` |

La nota del detector para una frase es la probabilidad máxima de «inventado» entre sus palabras.
Cada detector se prueba sin la pregunta y con ella.
Si la versión con pregunta no gana por 2 puntos, se elige la versión sin pregunta: no cambia el contrato de `/v1/verify`.

Formas de combinar:

- **Doble llave**: verde solo si el verificador actual dice verde y la nota del detector es menor que `t`.
- **Detector solo**: verde si la nota del detector es menor que `t`.

`t` se elige en la mitad A, entre 0,01 y 0,99 en pasos de 0,01.

## Qué significa mejorar

Los dos idiomas fallan distinto, así que la puerta es distinta.

**Español** (B1 hoy: FS 31 %, recall 70 % en la mitad A). El problema es el FS.

1. Elección en A: menor FS con una pérdida de recall de 4 puntos como máximo.
2. Se lee B solo si en A el FS baja 8 puntos o más.
3. Pasa en B si el FS baja 5 puntos o más, con McNemar unilateral p < 0,05, y el recall baja 6 puntos o menos.

**Inglés** (MiniCheck hoy, umbral 0,9582, muy estricto). El problema es el recall.

1. Elección en A: mayor recall con un FS igual o menor que el de hoy.
2. Se lee B solo si en A el recall sube 10 puntos o más.
3. Pasa en B si el recall sube 6 puntos o más, con McNemar unilateral p < 0,05, y el FS sube 3 puntos o menos.

## Para adoptar, además

- En Skynet, el verificador añade 400 ms o menos a la mediana por respuesta.
- Los modelos caben en la GPU junto a lo que ya corre.

## Si no pasa

Se cierra con sus números. No se prueban otros detectores ni otros umbrales sobre B.
