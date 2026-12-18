# Ciclo P: mejorar la fase 1 con herramientas y exámenes nuevos

Escrito el 2026-12-18, antes de medir nada. Pedido de Tymur: «refinar primero la fase 1», buscando herramientas, repositorios y exámenes fuera, en español e inglés, con Skynet y carta blanca.

## Dónde estamos

Medido el 2026-12-17 (MLQA, 1.500 preguntas por idioma, redactor `qwen3.5:4b`):

| | Español | Inglés |
|---|---:|---:|
| La búsqueda trae el párrafo bueno entre los 5 que recibe el redactor (fase 1) | 81 % | 85 % |
| El redactor acierta si lo tiene delante (fase 2) | 68 % | 81 % |
| Acierto total | 56 % | 69 % |

Aunque la búsqueda fuera perfecta, el español subiría como mucho unos 13 puntos, y en la práctica bastante menos: `DECISIONS.md` §3.77 vio que muchas preguntas de estos exámenes no se entienden sin su párrafo. Se esperan **pocos puntos**, no 13.

Lo que ya está cerrado y no se reabre sin datos nuevos: reescribir la consulta (§3.73), `top_k` (§3.74), entrenar el reordenador (§3.77), troceado, el redactor 9b (§3.78), LettuceDetect (§3.80).

## Hallazgo de partida

`core` usa `BM25_LANGUAGE=spanish` para **todos** los documentos, también los ingleses. Con un texto inglés, el reductor de palabras y la lista de palabras vacías son los del español. La única comparación que existe (tarea 1.7) usó 35 documentos y 27 consultas, solo en español. Es la palanca más barata, y nunca se ha medido con datos reales ni en inglés.

## Exámenes

Todos de MLQA, sin LLM, sobre el índice de cada idioma (`final prepare`: MLQA `dev` y `test` más el corpus de NoMIRACL como distracción).

| Examen | Qué es | Para qué |
|---|---|---|
| `dev` | Todas las preguntas de MLQA `dev` (es 500, en 1.148). Nunca las ha visto un redactor | Ajustar y descartar |
| `confirm` | 1.500 de MLQA `test` por idioma, semilla 20261218, que no están en el marcador del ciclo F ni en el examen nuevo en español | Confirmar. Se lee una vez por palanca |
| `reserve` | El resto de `test` no usado | Una lectura, para la combinación final |
| Guardas | MIRACL-es (99,4 %), BOE y RagQuAS (99,6 %), MLDR-es (97 %) | No pueden separar candidatos. Valen para comprobar que no baja más de 1 punto |

Las preguntas se congelan con `python -m eval.phase1.ceiling prepare`. Los ids de `dev` y `confirm` quedan en `eval/.datasets/final/{es,en}/questions.{dev,confirm}.json`.

## Palancas, en orden de coste

**P0. Techo.** Sin puertas. Para cada idioma, en `dev`: acierto de la fusión (RRF) entre los 1, 5, 10, 30 y 100 primeros, y acierto tras reordenar. La diferencia entre «entre los 30 candidatos» y «entre los 5 finales» es lo que solo el reordenador puede ganar. Lo que no llega a los 30 es del primer paso (embedding y BM25). Se leen además 40 fallos del español al azar y se clasifican en «ningún buscador lo encontraría» o «se podía encontrar».

**P1. Idioma de BM25.** Español: `spanish` (hoy) contra `disable_stemmer`. Inglés: `spanish` (hoy), `english` y `disable_stemmer`. Pide reindexar, no modelo nuevo.
Puerta en `dev`, por idioma: gana la variante que sube el acierto tras reordenar al menos 1,0 punto, sin bajar MRR@10 ni el acierto de la fusión entre los 30. Esa variante se lee una vez en `confirm`: tiene que subir al menos 0,7 puntos con p < 0,05 (McNemar exacto).

**P2. Constante de la fusión.** `RRF_K` 2 (hoy), 10 y 60. No pide reindexar. Misma puerta que P1.

**P3. Primer paso: modelo de embedding.** Primero un cribado barato sin Qdrant: cada candidato incrusta los mismos párrafos en la GPU y se mide solo el acierto denso entre los 30 primeros, frente al denso de `bge-m3`. Pasa a la tubería completa solo el que gane 2 puntos o más en `dev`.
Candidatos, por orden de prioridad:
- `microsoft/harrier-oss-v1-0.6b` y `-270m` (MIT, 94 idiomas). Los resúmenes de prensa se contradicen en la base y en las dimensiones: **se leen las fichas del modelo antes de usarlos**.
- `Qwen/Qwen3-Embedding-0.6B` y `-4B` (Apache 2.0).
- `intfloat/multilingual-e5-large-instruct`, `Alibaba-NLP/gte-multilingual-base`, `Snowflake/snowflake-arctic-embed-l-v2.0`.
- `bge-m3` en modo multivector (ColBERT) y su vector disperso propio: el mismo modelo que ya cargamos, sin descarga nueva.
Se comprueba de cada uno: licencia, dimensiones, prefijo de consulta, longitud máxima, y que quepa en los 16 GB junto a `qwen3.5:4b`, el reordenador y B1.

**P4. Reordenador.** Solo si P0 muestra un techo del reordenador de 3 puntos o más. `bge-reranker-v2-m3` sigue siendo el primero en MIRACL en las fuentes que he leído. Candidatos: `Qwen3-Reranker-4B` y `gte-multilingual-reranker-base`. Excluido: `jina-reranker-v3`, licencia CC-BY-NC. Cambiar de reordenador invalida el corte 0,75 de español, el 1,75 de inglés y la selección de la autorrevisión en inglés (§3.76): habría que recalibrar los tres.

**P5. Verificación (`/v1/verify`).** Después de la búsqueda. Falso apoyo del 13 % en frases neutrales y del 37 % en respuestas de IA (§3.69, §3.70). Candidato nuevo a leer: `mmBERT-base` (encoder multilingüe moderno) ajustado con PsiloQA (detección de alucinaciones por tramos, 14 idiomas con el español). Examen: MEMERAG mitad A para ajustar, mitad B una vez. Va después de P1 a P4 y necesita su propio plan antes de entrenar nada.

**P6. Exámenes nuevos.** Inventariar y bajar lo público que sirva: MIRACL-es con negativos difíciles (`datalama/miracl-hard-negatives`, Apache 2.0), UNED-RAG ES (261 preguntas con evidencia marcada), TREC RAGTIME 2026 (documentos en español). Se usan para confirmar, no para ajustar. Lo que no se pueda bajar sin cuenta se anota y se deja.

## No se hace

- Nada con tenant `tymur`. Los experimentos usan índices desechables `ragmur-p2-j-*`.
- Cambiar embedding o BM25 en producción obliga a **reindexar todos los documentos**, también los de `tymur`. Antes: copia de seguridad de Qdrant y visto bueno explícito de Tymur para ese paso. «Carta blanca» cubre las pruebas, no reescribir su índice.
- Regla 2: un modelo derivado de un LLM (Qwen3-Reranker, Qwen3-Embedding) puntúa y no redacta. Lo trato como codificador. Si Tymur lo ve como LLM, esos candidatos se descartan.
- Cambios en `core`: un solo Z01 al final. Dependencia nueva de ejecución: se anota en `DECISIONS.md`.
- Antes de cada ejecución con GPU, comprobar que no hay un juego abierto en Skynet.

## Qué cuenta como mejora

Una palanca entra solo si pasa su puerta en `dev` y se confirma una vez en `confirm`. La combinación final se lee una vez en `reserve`. Cada resultado se publica con intervalo y p, también los que no mejoran.

## Fuentes de la búsqueda

- [Qwen3 Embedding (informe)](https://arxiv.org/pdf/2506.05176)
- [harrier-oss-v1-0.6b en Hugging Face](https://huggingface.co/microsoft/harrier-oss-v1-0.6b)
- [jina-reranker-v3](https://huggingface.co/jinaai/jina-reranker-v3) y [su artículo](https://arxiv.org/html/2509.25085v2)
- [BGE-M3: denso, disperso y multivector](https://arxiv.org/html/2402.03216v4)
- [Qdrant: búsqueda híbrida](https://qdrant.tech/documentation/search-tuning/hybrid-search/) y [texto completo con BM25 en español](https://qdrant.tech/documentation/search/text-search/full-text-search/)
- [Comparación de 36 estrategias de troceado](https://arxiv.org/html/2603.06976): gana la agrupación por párrafos; no hay motivo nuevo para reabrir el troceado
- [PsiloQA: detección de alucinaciones por tramos con mmBERT](https://arxiv.org/pdf/2510.04849)
- [MessIRve](https://arxiv.org/pdf/2409.05994), [MIRACL con negativos difíciles](https://huggingface.co/datasets/datalama/miracl-hard-negatives), [UNED-RAG ES](https://portalcientifico.uned.es/documentos/6aee704373566bb0bdbc53fe)

## Adenda del 2026-12-18 (escrita antes de leer `reserve`)

Resultados ya leídos: P1 inglés pasa, P1 español no, P2 cerrado, P3 inglés no pasa en la tubería completa (harrier-0.6b: hit@5 84,7 frente a 84,8), P3 español no llega a la puerta. Los candidatos del reordenador pasan en `dev` y en `confirm` en los dos idiomas.

Lectura única de `reserve` (es 853 preguntas, en 1.500), sin puerta nueva: cifra final de lo que se adopta.

- Español: base (30 candidatos) frente a 100 candidatos.
- Inglés: base frente a `BM25_EXTRA_LANGUAGES=["english"]` con 30 candidatos y con 100. Esto prueba también el diseño que está en `core` (reductor por idioma del documento y unión de las palabras de la consulta), que no se había medido: lo medido hasta ahora usaba el reductor inglés en todo el índice.

Si el diseño de `core` queda por debajo del inglés global en `reserve` por más de 0,5 puntos, no se activa y se vuelve a revisar.

## Segunda adenda del 2026-12-18 (escrita antes de leer `reserve2`)

Lectura de `reserve` en inglés: con el diseño de `core` de entonces (consulta con la unión de los dos reductores), el reductor inglés dio 84,5 a 83,7 en hit@5 (p = 0,16) y bajó el hit@30 de la fusión en 0,9. Mi regla de la primera adenda lo descarta. Los 1,1 puntos de `dev` y `confirm` salían de poner el reductor inglés en todo el índice y en la consulta.

Cambio: la consulta usa solo el reductor de su idioma detectado (97 % de las preguntas inglesas se reconocen); si no se reconoce, usa la unión. Los documentos no cambian (el 99,6 % de los fragmentos ingleses se reconocen).

Prueba nueva, una sola lectura, 1.500 preguntas de inglés (`reserve2`), 30 candidatos: base frente a `BM25_EXTRA_LANGUAGES=english`. Puerta: hit@5 sube al menos 0,7 puntos y McNemar p < 0,05. Después, con el mismo índice, 100 candidatos para la cifra final.
