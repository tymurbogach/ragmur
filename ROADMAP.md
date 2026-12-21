# Roadmap

## Reglas de ejecución

1. Las fases son secuenciales. No se abre la fase 2 hasta que la 1 cumple todos sus criterios de cierre, evaluación incluida.
2. Dentro de cada fase las tareas siguen orden de dependencia. Cada una debe ejecutarse y verificarse antes de pasar a la siguiente.
3. Al completar una tarea, se marca su casilla en este documento.

## Estado y siguiente paso

- [x] Revisar contratos, dependencias y criterios de evaluación antes de continuar. Ver [REVIEW.md](REVIEW.md).
- [x] Cerrar las correcciones del esqueleto indicadas en la revisión, con tests de recursos y configuración.
- [x] Unificar la regla 8: solo `create_client()` y `ping()` quedan exentas de `tenant_id`, sin acceso a documentos o fragmentos.

Las tareas 1.1 a 1.8 están completadas. La tarea **1.7** tiene línea base en desarrollo, prueba reservada y comparación BM25 con 35 documentos y 27 consultas. La tarea **1.8** cerró el 2026-11-18 con 303 etiquetas NLI revisadas (dev 233 + test 70), umbrales calibrados 0.75/0.5/0.75 y matriz reservada publicada. La tarea **1.9** tiene despliegue endurecido en Skynet con el tenant de corpus público (10 documentos, 1395 puntos, imagen no-root, medición GPU 2026-11-19 en `benchmarks/load-gpu-2026-11-19.md`); la restauración aislada de una copia de Skynet se verificó el 2026-11-16 (`eval/skynet_reverify_2026-11-16.md`, runbook `docs/runbook-backup-restore.md`); la demo pública está descartada a petición del usuario (2026-11-19, `DECISIONS.md` 3.33).
Las dependencias previstas en el diseño todavía requieren la aprobación de la regla 9 antes de incorporarse.

2026-12-21: Ragmur es de uso personal y no se persigue producción. El ciclo A añadió un servidor MCP de solo lectura para Claude Code, OpenCode y T3 Code (`docs/mcp.md`) y un corpus público de 368 documentos (`docs/corpus.md`). El mismo día, `tymur` pasó a guardar solo los datos de Tymur, y el examen vivo mide Ragmur con el tenant `test` (`docs/examen-vivo.md`).

Fase 2 (revisado el 2026-12-17): `/v1/answer` está desplegado con verificación, aviso de respuesta sin base, autorrevisión en inglés, tiempo máximo total y modelo de reserva configurable (`TASKS.md`, «Ciclo F»). Las casillas abiertas de la fase 2 llevan escrito por qué siguen abiertas: descartadas con su medida, o trabajo por tenant que este uso de una sola persona no necesita.

## Estado final del sistema

Para evitar malentendidos durante la construcción: **el destino del proyecto es un servicio que recibe una pregunta y devuelve una respuesta redactada, citada y verificada, con el LLM ejecutándose dentro de Ragmur.**

La fase 1 se construye sin LLM porque es la única forma de medir la calidad de recuperación de forma aislada. Es una etapa intermedia deliberada, no una decisión de diseño permanente. Los endpoints que devuelven solo fragmentos (`/search`, `/query`) se conservan después como interfaz de bajo nivel y como base de la evaluación.

---

## Qué se hace y qué se obtiene en cada fase

Resumen en lenguaje llano, antes del detalle técnico. Cada fase termina con algo que funciona y que se puede enseñar.

### Fase 0 — El esqueleto

**Qué se hace.** Montar el proyecto vacío: dependencias, contenedores de Qdrant y PostgreSQL, una aplicación FastAPI que arranca, migraciones de base de datos, linter, tests y CI.

**Qué se obtiene.** Un repositorio donde `docker compose up` y `uvicorn` levantan un servicio que responde en `/health` diciendo si la base de datos y la base vectorial están vivas. Todavía no hace nada útil, pero a partir de aquí todo lo que se escriba tiene tests, tipos y CI detrás.

**Qué no hay todavía.** Nada relacionado con documentos ni con búsqueda.

**Se termina cuando.** `/health` devuelve 200 con las dos dependencias conectadas.

### Fase 1 — El buscador

Es la fase larga, y la que da su valor al proyecto.

**Qué se hace.**

1. Tenants y claves de API, para que cada aplicación tenga su espacio aislado *(1.1)*.
2. Subir documentos y extraerles el texto: PDF, DOCX, TXT y Markdown *(1.2)*.
3. Partir ese texto en fragmentos manejables, cada uno sabiendo de qué página o sección viene *(1.3)*.
4. Convertir cada fragmento en dos representaciones —una que captura el significado, otra que captura las palabras exactas— y guardarlas en Qdrant *(1.4)*.
5. Buscar por las dos vías a la vez y fusionar los dos rankings en uno *(1.5)*.
6. Coger los mejores candidatos y reordenarlos con un modelo más preciso y más lento *(1.6)*.
7. Medir cuánto aporta cada capa, con un conjunto fijo de preguntas de referencia *(1.7)*.
8. Verificar afirmaciones: dado un texto y unos fragmentos, decir si esos fragmentos lo respaldan *(1.8)*.

**Qué se obtiene.**

- Subes un PDF por HTTP y, unos segundos después, puedes preguntar por su contenido.
- Preguntas por "condiciones de entrega" y recibes **los párrafos concretos** donde se trata, con el nombre del fichero y la página. Encuentra también los que usan otras palabras —"plazo máximo de suministro"—, que es exactamente lo que un buscador por palabras clave no hace.
- Aislamiento real y probado con tests: cada aplicación ve solo sus documentos, y cada usuario final solo los suyos dentro de su aplicación.
- Un endpoint al que le pasas una frase y unos fragmentos y te responde si esos fragmentos la respaldan, la contradicen o no dicen nada al respecto.
- **Una tabla con números.** Cuánto recupera la búsqueda por significado sola, cuánto la de palabras sola, cuánto las dos combinadas y cuánto añade el reordenado. Reproducible, con fecha y hardware. Es lo que separa este proyecto de una demo.
- Todo desplegado en el homelab sobre documentos reales, con una demo accesible públicamente (objetivo original; F05e descartada 2026-11-19, ver `DECISIONS.md` 3.33).

**Qué no hay todavía.**

**No hay respuesta redactada.** Preguntas "¿cuál es el plazo de entrega?" y recibes el párrafo donde lo pone, no la frase "el plazo es de 48 horas". La demo pública de esta fase es un buscador con citas, no un chatbot (objetivo original; F05e descartada 2026-11-19, ver `DECISIONS.md` 3.33).

Y la verificación funciona al revés de lo que parece: como todavía no hay nada que redacte, el texto a verificar lo envía quien llama a la API. Sirve para demostrar el mecanismo —pegas una afirmación y ves si el corpus la sostiene— pero aún no está enganchada a una generación propia.

**Por qué se hace así.** Con el LLM presente desde el principio, una respuesta mala no permite saber si falló la búsqueda o el modelo. Midiendo primero la búsqueda sola queda una línea base contra la que comparar todo lo que venga después.

**Se termina cuando.** Hay una cifra reproducible de recall@10 para las cuatro configuraciones, la demo está en pie y los tests de aislamiento pasan (objetivo original; F05e descartada 2026-11-19, ver `DECISIONS.md` 3.33).

### Fase 2 — El que responde

**Qué se hace.**

1. Una capa que habla con cualquier proveedor de LLM —Ollama en local, o OpenAI, Anthropic y Gemini— y que se cambia sin reiniciar el servicio *(2.1)*.
2. Un router que, cuando la búsqueda devuelve poco, reformula la pregunta con el LLM y lo reintenta *(2.2)*.
3. `/answer`: busca, redacta la respuesta, la verifica frase a frase y la devuelve con sus citas *(2.3)*.

**Qué se obtiene.**

- Preguntas en lenguaje natural y recibes **una respuesta escrita**, con las citas de dónde sale cada afirmación y un veredicto por frase que dice si la fuente la respalda.
- Cambiar de un modelo local en la GPU propia a Claude o GPT con una sola petición HTTP, sin tocar el servicio ni reiniciarlo.
- Segunda tanda de números: cuánto mejora la recuperación al dejar que el LLM reformule la pregunta, y cuánto coinciden el verificador NLI y un verificador LLM sobre las mismas afirmaciones.

**Qué no hay todavía.** Los documentos escaneados o fotografiados siguen rechazándose con estado `unsupported`.

**Se termina cuando.** `/answer` responde con citas verificadas, el cambio de proveedor funciona en caliente y las dos cifras comparadas están publicadas.

### Fase 3 — Los documentos que hoy se rechazan

Solo se aborda si aparece un corpus real que lo exija.

**Qué se hace.** OCR para escaneados limpios, extracción de tablas y estructura, y un LLM de visión para los documentos degradados. Cada documento sale con una puntuación de confianza, y los que quedan por debajo del umbral pasan por una cola de revisión manual.

**Qué se obtiene.** Que la foto de una factura deje de dar `unsupported` y pase a ser consultable como cualquier otro documento.

**Qué no cambia.** Ni la búsqueda ni la generación. Esta fase solo produce texto, y ese texto entra por el mismo sitio que el de un PDF normal.

### Resumen

| Al terminar | Qué tienes en la mano |
|---|---|
| Fase 0 | Un repositorio limpio, con CI en verde y un servicio que arranca |
| Fase 1 | Un buscador sobre documentos propios, con citas exactas, aislamiento multi-tenant y una tabla de cifras que justifica cada capa |
| Fase 2 | Un servicio que responde preguntas redactando y citando la fuente, con el proveedor de LLM intercambiable en caliente |
| Fase 3 | Lo mismo, aceptando además documentos escaneados y fotografiados |

---

## Fase 0 — Esqueleto

- [x] `pyproject.toml` con `uv`, Python 3.12
- [x] Estructura de paquetes según `ARCHITECTURE.md`
- [x] `docker-compose.yml` con Qdrant y PostgreSQL
- [x] Configuración con `pydantic-settings` y `.env.example`
- [x] SQLAlchemy 2.0 + `asyncpg`, y Alembic configurado con la primera migración
- [x] App FastAPI con `GET /health` que reporta estado de Qdrant y PostgreSQL
- [x] Logging estructurado en JSON
- [x] `ruff` y `mypy` configurados
- [x] `pytest` con test de humo sobre `/health`
- [x] GitHub Actions: lint y tests en cada push

**Cierre:** `docker compose up` levanta el conjunto, `alembic upgrade head` aplica la migración inicial y `/health` devuelve 200 con ambas dependencias conectadas.

---

## Fase 1 — Núcleo de recuperación

Sin LLM en ninguna tarea de esta fase.

Cada tarea se valida mediante su interfaz disponible antes de iniciar la siguiente.
La ingesta de 1.2 valida persistencia y extracción; 1.3 añade troceado; 1.4 completa el indexado.
No se adelantan endpoints de búsqueda para cerrar tareas anteriores ni se marca `indexed` antes de implementar 1.4.
La extracción completada usa `extracted`; el indexado vuelve a leer el original y publica `indexed`.

### 1.1 Multi-tenancy y autenticación

- [x] Tabla `tenants` (id, nombre, timestamps)
- [x] Tabla `api_keys` (tenant_id, key_id, key_hash, nombre, revoked_at, last_used_at)
- [x] Formato de clave `rgm_<key_id>_<secret>`: búsqueda por `key_id` indexado, comparación del secreto en tiempo constante
- [x] Hash con HMAC-SHA256 y clave de servidor; secreto aleatorio, sin hash lento de contraseñas humanas
- [x] Secretos de API key con al menos 256 bits aleatorios; parser con dos separaciones máximas y comparación constante
- [x] `api_key_hmac_secret` en `Settings` y en `.env.example`, sin valor por defecto: sin él el servicio no debe arrancar
- [x] Dependencia FastAPI que resuelve el tenant desde `X-API-Key` y rechaza claves revocadas
- [x] `last_used_at` amortiguado: se actualiza como mucho una vez por minuto y clave, no en cada petición
- [x] CLI para crear tenant, emitir API key y revocarla, con `argparse` de la biblioteca estándar
- [x] Clave completa solo en la salida de emisión; secretos ausentes de logs, errores y representaciones de configuración
- [x] Documentar que rotar la clave HMAC exige reemitir las API keys; actualizar también las variables de CI
- [x] Test: sin clave → 401; clave revocada → 401; cada clave resuelve su tenant. El acceso a datos se prueba en 1.2 y 1.5

**Nota sobre `last_used_at`.** Escribirlo en cada petición añade un `UPDATE` por petición a un servicio cuyo camino de lectura es, por lo demás, una consulta indexada y una búsqueda vectorial. El dato sirve para saber si una clave sigue en uso, y para eso basta una resolución de minutos.

**Nota sobre la CLI.** Tres comandos sobre una sesión de base de datos no justifican `typer` ni `click` bajo la regla 9. `argparse` está en la biblioteca estándar y cubre el caso; si la CLI creciera hasta hacerlo incómodo, se reabre.

El aislamiento se implementa aquí. Añadirlo después obliga a reindexar todo el corpus.

**Cierre:** la CLI crea dos tenants, emite claves y revoca una sin afectar a la otra.
Una ruta protegida de prueba recibe el tenant correcto y rechaza claves inválidas, ausentes o revocadas.
El aislamiento sobre documentos y puntos se verifica cuando existan esas interfaces, en 1.2 y 1.5.

### 1.2 Ingesta

- [x] Tabla `documents` según arquitectura, con `mime_type`, estados restringidos y migración Alembic
- [x] Unicidad `(tenant_id, owner_id, content_sha256)` declarada con **`nulls not distinct`** (`postgresql_nulls_not_distinct=True`)
- [x] Almacenamiento del fichero original en disco bajo `STORAGE_DIR`, con `storage_path` en la fila y borrado en cascada al eliminar el documento
- [x] `POST /v1/documents` — multipart con `file` y `owner_id` opcional, responde 202 con `document_id`
- [x] Deduplicación por `content_sha256`: subida repetida en el mismo espacio devuelve 200 con el documento existente, sin reindexar
- [x] Subidas concurrentes resueltas mediante la unicidad SQL; duplicados devuelven el estado real y limpian sus temporales
- [x] `202` solo después de persistir fichero y fila; `Location` permite consultar el estado
- [x] Extractor PDF (`pypdfium2`) con localizador de tipo `page`, con `start` y `end` porque un chunk puede cruzar la frontera de página
- [x] Extractor DOCX (python-docx) con localizador de tipo `section` u `offset`
- [x] Rechazar DOCX con texto en tablas u otros bloques del cuerpo que el extractor no procesa, también si contienen párrafos extraíbles
- [x] Limitar `owner_id` en todas las rutas y PostgreSQL, y acotar el cuerpo JSON antes de analizarlo
- [x] Validar rutas antes del borrado de tenant y conservar limpiezas pendientes tras un fallo de Qdrant
- [x] Extractor TXT y Markdown con localizador `offset` y `section` respectivamente
- [x] PDF sin capa de texto → estado `unsupported` con mensaje explícito. Definir el umbral de detección (caracteres extraídos por página)
- [x] Límites de subida: tamaño máximo en bytes, número máximo de páginas y timeout de extracción
- [x] Validación por firma, estructura y decodificación; límite de expansión de DOCX y texto extraído
- [x] PDF en proceso aislado y terminable; timeout comprobado y ninguna llamada concurrente a PDFium desde hilos
- [x] Límite de trabajos aceptados y activos; instancia única; trabajo con sesión propia e identificadores persistidos
- [x] Recuperación al arrancar de `pending`, `processing` y `deleting`, según el contrato de arquitectura
- [x] Listado con cursor y límite; detalle y borrado con filtro por tenant y `owner_id` opcional
- [x] Borrado reintentable: `deleting`, limpieza externa y eliminación final de fila; `409` si hay una ingesta activa
- [x] Tests de `404` indistinguible, aislamiento en PostgreSQL, fallo de disco y limpieza de temporales

**Nota.** `python-docx` no puede dar número de página: la paginación la calcula el renderizador al maquetar y no existe en el fichero. TXT y Markdown tampoco tienen páginas. Por eso el localizador tiene tipo y cada extractor rellena el que su formato sostiene.

**Nota sobre `nulls not distinct`.** PostgreSQL no considera iguales dos `NULL` dentro de una restricción de unicidad. Sin la cláusula, dos subidas del mismo fichero **sin `owner_id`** —el caso del corpus del tenant, que es el del portfolio— no colisionan y el documento se duplica, contaminando el `top_k` y las cifras de evaluación. Requiere PostgreSQL 15 o superior; el proyecto usa 17.

**Nota sobre el fichero original.** La tarea 1.4 incluye un comando de reindexado que reaplica troceado e indexado desde el fichero original, y la tarea 1.7 termina reajustando los parámetros de troceado. Si el fichero no se conserva, ese reajuste obliga a volver a subir todo el corpus a mano.

**Nota sobre el extractor de PDF.** Se mantiene `pypdfium2` por su licencia permisiva y extracción por página.
La calidad se comprueba con documentos reales, incluidos PDF mixtos, vacíos y con columnas. Ver `DECISIONS.md` §3.13.

**Cierre:** los extractores conservan el localizador y los límites de entrada funcionan.
Dos subidas iguales, incluso concurrentes, generan una sola fila y un solo original por espacio.
El borrado de puntos y la transición completa a `indexed` se verifican en 1.4, cuando exista el índice.

### 1.3 Troceado

- [x] Troceador recursivo por caracteres, tamaño y solape configurables
- [x] Cada chunk conserva `document_id`, `tenant_id`, `owner_id`, localizador, posición ordinal y texto
- [x] Valores iniciales 800 / 120, ajustados posteriormente con resultados de 1.7
- [x] Tests: sin pérdida de texto, sin chunks vacíos, localizador coherente con el texto del chunk
- [x] Spans sobre texto normalizado; páginas desde 1; offsets Unicode desde 0 con extremo final excluido
- [x] Markdown sin encabezados usa offsets; las secciones repetidas se distinguen por ruta y ordinal

**Nota.** Cambiar los parámetros de troceado tras 1.7 regenera todos los chunks con `chunk_id` nuevos y obliga a reindexar el corpus. Está previsto, y por eso 1.4 incluye un comando de reindexado.

**Cierre:** reconstruir por spans, sin duplicar solapes, reproduce el texto normalizado y conserva sus localizadores.

### 1.4 Indexado

La inferencia y el reindexado están verificados en CPU. RTX 5080 validada: inferencia aislada sobre Windows y evaluación completa en WSL2 (torch cu130, `sm_120`, revisiones fijadas, calidad idéntica a CPU, reranking ×97 más rápido).
El filtro del corpus IDF se implementa y prueba con la búsqueda de 1.5.

- [x] Fijar PyTorch, rueda CUDA y controlador compatibles con `sm_120`; variante CPU para CI y prueba real de inferencia
- [x] Servicio de embeddings bge-m3, cargado en el `lifespan` y reutilizado entre peticiones
- [x] Generación de vectores dispersos BM25 con FastEmbed, con `language` **declarado explícitamente**
- [x] Separar `embed` documental de `query_embed`; registrar versión, idioma, stopwords, stemmer, `k`, `b` y `avg_len`
- [x] Colección `ragmur_chunks` con vectores nombrados `dense` y `sparse`
- [x] **El vector `sparse` se declara con `modifier=IDF`** — ver nota, es el fallo silencioso más probable de toda la fase
- [x] Comprobar que el cliente y el servidor admiten el corpus IDF acotado
- [x] Índice de payload sobre `tenant_id` con `is_tenant=True`
- [x] Índice de payload sobre `owner_id`
- [x] Índice de payload sobre `document_id` (borrado por documento y filtro `document_ids` de `/v1/search`)
- [x] Escritura por lotes
- [x] Transición del documento a estado `indexed`
- [x] Confirmación de todos los lotes antes de `indexed`; compensación de fallos parciales y exclusión de documentos incompletos
- [x] Completar pruebas de borrado de puntos, reintentos y recuperación tras reinicios con Qdrant real
- [x] Reindexado desde originales, con la API detenida: documento, tenant o corpus; limpieza previa y nuevas identidades de chunks

**Nota sobre `modifier=IDF`.** FastEmbed emite frecuencias de término; el componente IDF —el que da más peso a los términos raros del corpus— lo aplica Qdrant en el servidor, y solo si el vector disperso se declaró con ese modificador. Sin él, la rama léxica puntúa por pura repetición y pierde exactamente aquello que justifica tenerla junto a la búsqueda densa. No lanza ningún error: el sistema funciona y recupera peor. Solo se detecta con evaluación.

**Nota sobre el corpus del IDF.** Las estadísticas por defecto abarcan cada shard, no cada tenant.
Se acotan al espacio autorizado, incluido `owner_id` cuando existe; `document_ids` no cambia ese corpus.
La falta de esta capacidad impide el arranque, no autoriza omitirla. Ver `DECISIONS.md` §3.14.

**Nota sobre el idioma del BM25.** El `language` de FastEmbed vale `english` si no se indica: sobre corpus en español, el stemming y las palabras vacías son los del idioma equivocado. **No lanza ningún error**, exactamente igual que el modificador IDF. Con corpus mixto hay que comparar en 1.7 `language="spanish"` contra `disable_stemmer=True`, porque un stemmer del idioma equivocado puede ser peor que ninguno.

**Cierre:** los chunks de un documento ingerido existen en Qdrant con ambos vectores, su `tenant_id` y su `owner_id`.

### 1.5 Búsqueda híbrida

- [x] `POST /v1/search` con `query`, `top_k`, `candidates`, `rerank`, `owner_id` y filtro por documento; `rerank=true` se activa en 1.6
- [x] Rama densa: embedding de consulta + búsqueda vectorial
- [x] Rama léxica: vector disperso BM25
- [x] Aplicar el corpus IDF por tenant y `owner_id` en el prefetch disperso
- [x] Fusión RRF mediante la Query API de Qdrant
- [x] Registrar constante RRF y límites por rama; conservar la misma configuración durante cada comparación
- [x] `candidates` definido como el tamaño de la lista **tras la fusión** y antes del reranking; cada rama recupera internamente lo necesario para alimentarla
- [x] Filtro por `tenant_id` obligatorio en toda consulta, con test que lo garantice
- [x] Filtro adicional por `owner_id` cuando la petición lo incluye, con test de aislamiento entre dos `owner_id` del mismo tenant
- [x] Test de arquitectura: solo `retrieval/store.py` importa `qdrant_client`; sus funciones públicas reciben `tenant_id` primero, excepto `create_client()` y `ping()`
- [x] Respuesta con `chunk_id`, `document_id`, filename, localizador, texto, score y rango por rama
- [x] `1 <= top_k <= candidates`; límites de consulta y listas; `document_ids=[]` devuelve `422`
- [x] Filtro completo en ambas ramas y fusión; resolución por IDs con el mismo alcance
- [x] Validación de documentos `indexed` en PostgreSQL antes de devolver fragmentos o citas
- [x] `score_type` explícito; rangos desde listas de rama y coste de consultas adicionales incluido en `timings_ms`
- [x] Tests con corpus vacío, términos sin coincidencias, IDs ajenos, owner omitido y documentos compartidos

**Nota.** El filtro por tenant se aplica en la capa de aplicación: una consulta que lo olvide devuelve datos ajenos sin dar ningún error. De ahí el punto de estrangulamiento en `store.py`, que es la misma idea que la regla del `llm/provider.py` aplicada a Qdrant.

**Cierre:** una consulta con sinónimos recupera fragmentos que la rama léxica no encuentra, y un término exacto poco frecuente recupera lo que la rama densa no prioriza.

### 1.6 Reranking

Objetivo inicial de prueba: p95 de `/search` ≤ 10 s en CPU Intel Core Ultra 9 285H,
con 16 núcleos, 62 GiB de RAM, dos hilos de inferencia y concurrencia uno.
La prueba usa 30 candidatos sintéticos, `top_k=5` y el servicio ya calentado.

- [x] Cross-encoder bge-reranker-v2-m3 sobre los candidatos de la fusión
- [x] `candidates` por defecto 30 → `top_k` por defecto 5
- [x] Candidatos puntuados por lotes acotados, sin una llamada por candidato; registrar memoria y latencia
- [x] Activable y desactivable por petición
- [x] Latencia añadida registrada en `timings_ms`
- [x] Objetivo de latencia p95 de `/search` con reranking activo, fijado y medido, indicando el hardware

**Nota.** El reranking es el coste dominante de una consulta. Sin un objetivo de latencia declarado, la capa entra en el sistema sin presupuesto y no hay forma de decidir si compensa.

**Cierre:** el reranker conserva el conjunto completo de candidatos antes del corte y puede cambiar el `top_k` final.
La diferencia de latencia queda registrada; no se exige una mejora de calidad antes de evaluarla.

### 1.7 Evaluación

- [x] `eval/golden_set.yaml` con 25–30 consultas reales y sus fuentes esperadas
- [x] `expected` es una **lista** de fuentes, no una sola: una consulta puede tener varios fragmentos válidos, y tratarla como única convierte recall@k en un simple hit-rate
- [x] Incluir **consultas negativas** (`expected: []`), sin respuesta en el corpus
- [x] Manifiesto del corpus con claves estables y hashes; evidencias por localizador y cita, independientes de `chunk_id`
- [x] Separar desarrollo y prueba reservada antes de ajustar; documentar límites de la muestra
- [x] `eval/run.py` con recall@candidates, recall@10, hit-rate@10, MRR@10, nDCG@10 y latencias p50/p95
- [x] Negativas fuera del denominador de métricas positivas; evidencia repetida sin ganancia adicional
- [x] Añadir `eval` a `files` en la configuración de `mypy` (se excluyó mientras el directorio estuvo vacío)
- [x] Ejecución sobre cuatro configuraciones: densa, BM25, híbrida, híbrida + reranking
- [x] Desglose de victorias, derrotas y empates por consulta entre configuraciones
- [x] Resúmenes con fecha, commit, corpus, partición, revisiones de modelos, configuración, hardware y concurrencia
- [x] Inferencia real en evaluación; modelos simulados solo en unitarios
- [x] Fijar objetivos tras la línea base de desarrollo, antes de ejecutar la prueba reservada
- [x] Reajuste de troceado, `top_k` y umbrales con los resultados obtenidos, reindexado y segunda medición
- [x] Tabla del README rellenada con cifras reales

Línea base 2026-11-10 en CPU (16 núcleos, sin GPU, `top_k=10`, `candidates=30`, 35 documentos, 20 positivas y 7 negativas; `OMP/MKL_NUM_THREADS=2`): recall@10 1.0 en las cuatro configuraciones; MRR densa 0.975, híbrida 0.975, BM25 0.858; nDCG densa 0.982, híbrida 0.982, BM25 0.895; híbrida + reranking MRR y nDCG 1.0 con p50 16.4 s frente a ~0.1 s sin reranking. La latencia BM25 pura es ~8 ms (antes medía el embedding denso además del suyo). El orden híbrido varía entre ejecuciones por desempates RRF (0.925↔0.975 en nuestras mediciones y en GPU); no leer diferencias <0.05 como mejoras. Comparación BM25 en desarrollo: `spanish` MRR 0.833 contra `disable_stemmer=True` MRR 0.85; diferencia mínima en muestra pequeña, se mantiene `spanish`. Se conservan 800/120 y `top_k` 5 en API (10 en evaluación); la segunda medición es la partición reservada con parámetros congelados.

**Qué métrica mide qué etapa.** El reranking conserva recall sobre todos los candidatos, pero puede cambiar recall@10 tras el corte.
MRR@10 y nDCG@10 miden además el orden. Las cuatro configuraciones usan `top_k=10` y el mismo presupuesto de candidatos.
Las consultas negativas no prueban abstención mientras no exista una política calibrada de rechazo.

**Sobre el tamaño de la muestra.** Reportar el número efectivo de consultas positivas, negativas y reservadas junto con los resultados.
Con pocas consultas, una diferencia agregada no demuestra una mejora general; el informe incluye victorias, derrotas y empates por consulta.

Esta tarea no es opcional ni se pospone. Es la que permite ajustar troceado, `top_k` y umbrales con datos en lugar de intuición.

**Cierre:** existen cifras reproducibles de recall@10 para las cuatro configuraciones, y de nDCG@10 y MRR para híbrida con y sin reranking.

### 1.8 Verificación de citas

- [x] Segmentador de respuesta en frases, sin LLM
- [x] Servicio NLI con `MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7` (identificador completo: «mDeBERTa-v3-base-xnli» a secas no existe como repositorio)
- [x] Pares puntuados por lotes acotados; límites de frases, chunks y ventanas por petición
- [x] Ventanas con presupuesto para hipótesis y tokens especiales; etiquetas leídas desde la configuración del modelo
- [x] Máximos separados de entailment y contradiction; precedencia y significado de score según arquitectura
- [x] Cuatro veredictos: `supported`, `weak`, `unsupported`, `contradicted`
- [x] `POST /v1/verify` — entrada: texto redactado + `chunk_ids` + `owner_id` opcional; salida: veredicto por frase con score
- [x] Los `chunk_ids` se resuelven filtrando por `tenant_id` y, si se envía, por `owner_id`. Un `chunk_id` fuera del espacio del solicitante se ignora, no se puntúa
- [x] Umbrales configurables, calibrados en desarrollo (0.75/0.5/0.75, único con recall ≥50%) y evaluados en partición reservada 2026-11-18
- [x] Evaluar correferencia con y sin frase anterior antes de activar la mitigación
- [x] Set de prueba con afirmaciones deliberadamente falsas y afirmaciones deliberadamente contradichas
- [x] Tests sin evidencia accesible, chunks borrados, fuentes contradictorias, negaciones, cifras, fechas e hipótesis demasiado largas
- [x] Matriz de confusión por veredicto y tasa de respaldo falso sobre afirmaciones no respaldadas (dev + test 2026-11-18)

Las pruebas funcionales anteriores no constituyen la evaluación reservada; la calibración se completó el 2026-11-18 y publicó sus resultados (ver abajo).
Los umbrales quedaron fijados en 0.75/0.5/0.75 tras la calibración en desarrollo y la apertura única de la reserva.
El [manifiesto español](eval/eu_manifest.yaml) fija 24 PDF públicos, con 18 documentos de desarrollo y seis reservados.
Se verificaron huellas, permisos de reutilización y extracción; el 2026-11-18 se cerraron las 303 etiquetas revisadas (dev 233 + test 70) y la inferencia reservada con umbrales 0.75/0.5/0.75.
El selector de umbral y la comprobación numérica están implementados, pero no justifican cambiar los umbrales vigentes.
Una prueba inicial reproducible del 11 de noviembre de 2026 usa nueve ejemplos manuales reservados.
Con CPU Intel Core Ultra 9 285H, detectó dos de tres contradicciones y clasificó una como no respaldada.
No hubo falsos respaldos entre seis afirmaciones no respaldadas o contradictorias; la muestra es insuficiente para generalizar.
Los resultados están en `eval/results/nli-test-2026-11-11.json` y la muestra en `eval/nli_cases.yaml`.

**Por qué `contradicted` va separado.** El modelo NLI ya distingue tres clases. Que la fuente no diga nada sobre una afirmación (`unsupported`) y que la fuente afirme lo contrario (`contradicted`) son fallos de gravedad muy distinta, y el segundo es la mejor demostración de lo que hace el verificador. Colapsarlos tira la señal más valiosa.

**Por qué los umbrales se calibran y no se copian.** Los modelos XNLI se entrenaron con premisas de una sola frase. Un chunk de 800 caracteres como premisa es un régimen distinto al de entrenamiento, y los umbrales publicados en la literatura no se transfieren.

**Errores esperados.** Una referencia como "este plazo" puede causar un falso `unsupported`.
Añadir contexto anterior también puede cambiar la afirmación evaluada; su beneficio debe medirse.

**Cierre:** una afirmación inventada sobre un documento real se clasifica como `unsupported`, y una afirmación que contradice al documento se clasifica como `contradicted`.

### 1.9 Cierre de fase

- [x] Tests sobre ingesta, búsqueda, aislamiento entre tenants y aislamiento por `owner_id`
- [x] `/health` (proceso vivo) separado de `/ready` (modelos cargados y dependencias conectadas)
- [x] Rate limiting por API key
- [x] Límites de capacidad global para inferencia e ingesta; `429` y `503` diferenciados
- [x] Borrado completo de un tenant, incluidos sus puntos en Qdrant y sus ficheros en `STORAGE_DIR`
- [x] Contenedor compatible con la rueda PyTorch elegida; GPU expuesta; volúmenes para caché de modelos y `STORAGE_DIR`
- [x] README con arquitectura, arranque y cifras de evaluación
- [x] Desplegado en el homelab con un corpus real como primer tenant
- [x] Servicio privado verificado en Skynet (sin demo pública, descartada 2026-11-19)
- [x] Clave solo en servidor, tenant de corpus público y rutas permitidas; sin subida ni borrado públicos
- [x] PostgreSQL y Qdrant sin exposición pública; secretos propios del despliegue; logs sin contenido privado
- [x] Copia y restauración comprobadas de PostgreSQL y originales; reconstrucción de Qdrant documentada
- [x] Añadir `LICENSE` con titular confirmado y revisar avisos de dependencias y modelos antes de publicar

Skynet tiene el tenant de corpus público (10 documentos, 1395 puntos).
La restauración aislada de una copia de Skynet se verificó el 2026-11-16 (`eval/skynet_reverify_2026-11-16.md`, runbook `docs/runbook-backup-restore.md`).
La evaluación NLI cerró el 2026-11-18; el endurecimiento y la medición GPU en Skynet cerraron el 2026-11-19; la demo pública está descartada.

**Nota sobre el contenedor.** La combinación de rueda, bibliotecas y controlador se valida con inferencia dentro del contenedor.
Los modelos se conservan en caché y los originales en `STORAGE_DIR`; ambos directorios requieren volúmenes persistentes.

**Nota sobre `/ready`.** Los modelos tardan decenas de segundos en cargar. Si el health check devuelve 200 antes de que estén listos, el orquestador manda tráfico y las primeras peticiones expiran.

**Nota sobre el borrado de tenant.** `documents` cascadea desde `tenants` por clave foránea, pero los puntos de Qdrant no: hay que borrarlos explícitamente. Con usuarios finales subiendo facturas, el borrado a petición es un requisito, no un extra.

**Cierre de la fase 1.** Se cumplen a la vez: los criterios de cierre de 1.1 a 1.8; la suite de tests pasa incluyendo aislamiento por tenant y por `owner_id`; el servicio está desplegado en el homelab con un corpus real; el despliegue privado está verificado y medido (la demo pública está descartada, ver 3.33 de `DECISIONS.md`); y el README publica las cifras de evaluación con su fecha y su hardware. Hasta entonces no se abre la fase 2.

---

## Fase 2 — LLM dentro del servicio

### 2.1a Proveedor mínimo (G02)

- [x] LiteLLM como interfaz única sobre Ollama, OpenAI, Anthropic y Gemini
- [x] `Settings` con `llm_model`, `llm_api_key`, `llm_api_base`, `llm_extra_headers`, `llm_timeout_seconds`, `llm_max_tokens` y `llm_max_retries`; sin valores de proveedor hardcodeados (solo el valor por defecto; ver 2.1c)
- [x] `llm/provider.py` como única puerta a cualquier LLM (regla 7), con errores propios y reintentos acotados. Desde el ciclo W vive en `services/answer/src/ragmur_answer/llm/provider.py`
- [x] Tests: ningún import de SDK fuera de `llm/provider.py`; unitarios con LiteLLM simulado; smoke real marcado `llm_live`

**Nota.** Versión fijada `litellm==1.108.2` en `uv.lock`; justificación en `DECISIONS.md` 3.34.
Esa versión no trae `opencode_go/`: OpenCode Go va por `openai/` con `api_base` y
cabecera de sesión. El banco usa modelo local fijo; Go solo para humo puntual.

### 2.1b Banco de pruebas con lectores (G03–G05)

- [ ] XQuAD-es primero: EM y F1 del lector sobre la caché de recuperación fijada. Hecho: piloto de 100 preguntas `dev` (G04) y comparación de 4 modelos sobre 100 preguntas `dev` (`eval/results/answer-compare-2026-12-07.md`). Falta: la mitad `dev` completa (G05a). Sin prioridad: el acierto se mide ya con 1.500 preguntas de MLQA por idioma (`eval/results/f-2026-12-17/before.json`)
- [x] NoMIRACL-es: mide abstención, no EM (ciclo U, `eval/results/u-2026-12-16/informe.md`; en inglés también, `eval/results/f-2026-12-17/before.json`)
- [ ] SciFact como lector NLI sobre etiquetas humanas. No hecho: ninguna decisión pendiente depende de esta cifra
- [x] Modelo local fijado (LM Studio u Ollama en la 5080): `ollama_chat/qwen3.5:4b` en Skynet (`DECISIONS.md` §3.55)

### 2.1c Configuración por tenant y operación (pendiente)

Estado a 2026-12-17: lo que es por tenant (tablas, uso, presupuestos) no está hecho. `answer` no tiene base de datos propia (regla 10) y el uso actual es una persona con un modelo local, sin coste por llamada. Se retoma si Ragmur pasa a tener clientes o un proveedor de pago.

- [ ] Tabla `llm_configs`: proveedor y modelo por tenant
- [ ] Lista permitida de `provider/model`: llegan desde la API y determinan a quién se factura. Hecho: lista global (`LLM_MODEL` más `LLM_ALLOWED_MODELS`). Falta: por tenant
- [ ] Tabla de uso: tokens y coste por petición y por tenant
- [ ] Definir esquema y migración de uso y presupuestos al abrir la fase; reservar presupuesto antes de llamadas concurrentes
- [ ] Presupuesto por tenant con corte al superarlo
- [x] `PUT /v1/config/llm` — cambio de proveedor y modelo sin reiniciar el servicio. Global; por tenant depende de `llm_configs`
- [x] Fallback configurable ante fallo del proveedor primario (`LLM_FALLBACK_MODEL`, mismo proveedor y dirección; apagado en Skynet)
- [ ] Fallback remoto solo si la política del tenant autoriza enviar documentos fuera del servicio. No hay política por tenant, así que el fallback remoto está prohibido por validación
- [x] Timeout total, cancelación y límites de tokens aplicados también a reintentos y fallback (`ANSWER_GENERATION_TIMEOUT_SECONDS`, 120 s)
- [x] Test con Ollama local y con un proveedor remoto (`eval/results/answer-compare-2026-12-07.md`)

**Nota.** `Settings` es solo el valor por defecto; la tabla por tenant lo sobrescribe dentro de la lista permitida. `llm_configs` no guarda credenciales del proveedor. Si un tenant configura `provider: openai`, se gasta la cuenta del operador. De ahí la lista permitida y el presupuesto; si en algún momento hacen falta credenciales por tenant, se cifran en reposo.

### 2.2 Router de recuperación

Medido el 2026-12-16 y no construido: reescribir la consulta gana +1,3 puntos como máximo y su techo es +2,1, por debajo de los +3 fijados antes de medir (`DECISIONS.md` §3.73). Las casillas quedan sin marcar.

- [x] Detección de recuperación pobre calibrada con datos; ni el número de resultados ni RRF garantizan relevancia (`weak_evidence`, §3.76; autorrevisión en inglés, §3.82)
- [ ] Reescritura de la consulta en 2–4 sub-consultas mediante el LLM
- [ ] Reintento contra la búsqueda híbrida y fusión RRF de los resultados de todas las sub-consultas
- [ ] Límites de reintentos y de latencia total
- [ ] `POST /v1/query` — recuperación agéntica; devuelve las sub-consultas empleadas
- [ ] Trazas de decisión en la respuesta

### 2.3 Generación y verificación integradas

- [x] `POST /v1/answer` — recupera, redacta con el LLM configurado, verifica y devuelve respuesta con citas (servicio `answer`, ciclo W)
- [x] Toda afirmación clasificada `unsupported` o `contradicted` se marca o se elimina según política configurable (`ANSWER_UNSUPPORTED_POLICY`)
- [x] Modo `verifier=nli|llm` (`services/answer`, `verification/`; medido en el ciclo H: no mejora a B1 y no se adopta, `DECISIONS.md` §3.72)
- [x] Métrica de acuerdo entre verificador NLI y verificador LLM sobre el golden set (25 frases: 92 % de acuerdo; kappa sin valor porque casi todas salen apoyadas. En MEMERAG-es, mitad A: kappa 0,47; `DECISIONS.md` §3.72)
- [x] Delimitación explícita del contexto recuperado en el prompt (`<fragmento>`, `generation/prompt.py`)
- [ ] Validar que cada cita referencia evidencia autorizada del contexto enviado; declarar conflicto y ausencia de evidencia. Hecho: un `[n]` que no existe se descarta y sin evidencia la respuesta se abstiene. Declarar el conflicto entre fuentes se midió con una regla en el prompt y no entra: baja 6 puntos el acierto en inglés (§3.81)

**Nota sobre inyección de prompt.** El contenido ingerido llega al LLM, así que un documento con instrucciones incrustadas puede manipular la redacción. **La verificación NLI no protege de esto:** una respuesta manipulada puede ser enteramente `supported` por los chunks citados. Se documenta como riesgo asumido y se mitiga parcialmente delimitando el contexto en el prompt.

`/answer` es el endpoint principal del servicio a partir de esta fase.

### 2.4 Métricas complementarias

- [ ] Integración de RAGAS. No prevista: la regla 2 ya admite un LLM como juez (§3.98), pero RAGAS depende de LangChain (reglas 6 y 9)

**Nota.** RAGAS va aquí y no en la fase 1 porque sus métricas principales (`faithfulness`, `answer_relevancy`, `context_precision`, `context_recall`) usan un LLM como juez, lo que chocaba con la regla de fase 1 sin LLM. Con la fase 1 cerrada (decisión del usuario del 2026-11-21), esa regla ya no lo bloquea; pero RAGAS sigue exigiendo justificación por la regla 6 y la regla 9 por su dependencia de LangChain antes de incorporarse. Si en algún momento interesa adelantarlas, solo son admisibles las variantes no-LLM (`NonLLMContextRecall`, `NonLLMContextPrecisionWithReference`).

### 2.5 Cierre de fase

- [ ] Subconjunto del golden set marcado como **consultas difíciles**: aquellas en las que la búsqueda directa recupera poco y el router debe dispararse
- [ ] Evaluación comparada: recall@10 de `/search` frente a `/query`, sobre el golden set completo y sobre el subconjunto difícil
- [x] Cifra de acuerdo NLI vs LLM documentada (ciclo H, §3.72)
- [ ] README actualizado con ambas mejoras medidas

**Nota.** El conjunto de 1.7 incluye aciertos, fallos y negativas.
El subconjunto difícil se fija antes de ajustar el router; se reportan también sus regresiones y coste adicional.
El acuerdo entre verificadores no sustituye la comparación con etiquetas humanas: ambos pueden coincidir en un error.

**Cierre de la fase 2.** `/answer` devuelve respuesta redactada, citas y veredicto de verificación; el proveedor de LLM se cambia sin reiniciar y el fallback funciona; y están publicadas las dos cifras: mejora del router sobre el subconjunto difícil, y grado de acuerdo entre verificador NLI y verificador LLM.

---

## Fase 3 — Ingesta multimodal

Se aborda únicamente cuando exista un corpus real que lo exija.

- [ ] Enrutado de los documentos ya marcados `unsupported` en 1.2 hacia el pipeline de OCR
- [ ] OCR con Tesseract para documentos limpios
- [ ] Extracción de tablas y estructura con docling
- [ ] Extracción con LLM de visión vía LiteLLM para documentos degradados
- [ ] Puntuación de confianza por documento
- [ ] Cola de revisión humana bajo umbral de confianza
- [ ] Endpoints de revisión: listar pendientes, aprobar, corregir

El output de esta fase es texto que entra en el pipeline de ingesta existente. No modifica la búsqueda ni la generación.

**Cierre de la fase 3.** Un PDF escaneado y una fotografía de un documento se ingieren, se indexan y son recuperables con la misma calidad de cita que un PDF con capa de texto, o quedan en la cola de revisión con su puntuación de confianza.

---

## Posteriores

- Servidor MCP sobre Ragmur para clientes compatibles. Hecho el 2026-12-21: `clients/mcp`, solo lectura (`DECISIONS.md` §3.95)
- Ingesta incremental y reindexado sin downtime
- Cache de embeddings de consultas frecuentes
- Panel de administración de tenants y documentos
