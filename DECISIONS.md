# Contexto de diseño

Registro de las decisiones tomadas durante el diseño de Ragmur, con sus alternativas descartadas y el motivo. Sirve para que quien retome el proyecto —persona o agente— entienda **por qué** el sistema es como es y no vuelva a abrir discusiones ya cerradas.

Este documento no sustituye a `ARCHITECTURE.md` (qué se construye) ni a `ROADMAP.md` (en qué orden). Explica el razonamiento detrás de ambos.

---

## 1. Objetivo del proyecto

Ragmur es un proyecto de portfolio con un objetivo doble:

- **Técnico:** un servicio RAG reutilizable, consumido por varias aplicaciones propias (portfolio personal, lazytripz, chatbot con datos personales) desde una única instancia multi-tenant.
- **Profesional:** demostrar competencia en RAG con capas de calidad medibles, en un mercado donde abundan las demos superficiales.

La segunda condiciona el diseño más de lo que parece: **el proyecto debe producir cifras, no impresiones.** De ahí que la evaluación sea una tarea de primer nivel y no un extra.

## 2. Origen del alcance

El punto de partida fueron tres "proyectos RAG" presentados como opciones alternativas:

1. RAG con búsqueda híbrida, reranking y verificación de citas.
2. RAG multimodal con OCR y extracción de documentos degradados.
3. RAG agéntico con router de recuperación y reescritura de consultas.

**Decisión: no son tres proyectos alternativos, sino tres capas del mismo sistema con dependencia entre sí.** La opción 3 opera sobre los resultados de la 1; la opción 2 alimenta el índice del que bebe la 1. De ahí el orden de fases: núcleo → agéntico → multimodal.

Motivo del orden: construir lógica agéntica sobre una recuperación deficiente produce resultados igual de malos pero más caros y más difíciles de depurar.

## 3. Decisiones y alternativas descartadas

### 3.1 Orden de fases

**Decidido:** núcleo de recuperación → capa agéntica → ingesta multimodal. Estrictamente secuencial, sin solapamiento.

**Descartado:** empezar por lo agéntico (más vistoso) o por la ingesta multimodal (más aparatoso). La ingesta multimodal es ingeniería de datos, no RAG, y absorbe semanas peleando con parseo de PDF sin aportar aprendizaje de recuperación.

### 3.2 Momento de integrar el LLM

**Decidido:** el sistema final ejecuta el LLM **dentro** de Ragmur (endpoint `/answer`). La fase 1 se construye sin LLM como etapa intermedia deliberada.

**Motivo:** con generación activa desde el principio, un resultado incorrecto no permite distinguir si falló la recuperación o el modelo. Midiendo primero la recuperación aislada se obtiene una línea base sobre la que atribuir cualquier cambio posterior.

**Punto que causó confusión durante el diseño y conviene dejar fijado:** "sin LLM en fase 1" describe una etapa, no un principio del proyecto. Los endpoints sin generación (`/search`, `/query`) permanecen tras la fase 2 como interfaz de bajo nivel y como base de la suite de evaluación, no como modo de uso principal.

### 3.3 Verificación de citas sin LLM

La verificación de citas requiere una afirmación redactada que contrastar. Al no generar texto en fase 1, se resolvió exponiendo `POST /v1/verify`: el cliente envía un texto redactado más los `chunk_ids` citados, y Ragmur devuelve un veredicto por frase.

**Decidido:** verificador basado en un modelo NLI (`MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7`, ver §7), que clasifica pares (premisa, hipótesis) como entailment / neutral / contradiction.

**Descartado:** usar un LLM como verificador por defecto. Un LLM verificando a otro LLM introduce el mismo riesgo de alucinación que se pretende eliminar, además de coste y dependencia externa.

**Limitaciones asumidas y documentadas:**
- La segmentación en frases aproxima la descomposición en afirmaciones atómicas, que un LLM haría mejor.
- El contexto del modelo NLI es limitado (~512 tokens); los fragmentos largos se recorren por ventanas conservando la puntuación máxima.
- Los chunks difieren de las premisas de entrenamiento NLI; los umbrales se calibran en desarrollo y se evalúan con datos reservados.
- Una referencia anafórica puede causar falsos `unsupported`. Añadir la frase anterior es una hipótesis que debe evaluarse antes de activarla.

La fase 2 añade `verifier=llm` como modo alternativo y **mide el grado de acuerdo entre ambos verificadores**. Esa comparación es un resultado del proyecto, no un detalle de implementación.

### 3.4 Multi-tenancy desde el primer día

**Decidido:** `tenant_id` propagado desde la API key hasta el filtro de Qdrant, implementado en la fase 1.

**Motivo:** el requisito real es servir a varios proyectos propios con corpus separados desde una única instancia. Añadir aislamiento a posteriori obliga a reindexar todo el corpus.

**Descartado:** una colección de Qdrant por tenant. Multiplica el consumo de memoria y complica el mantenimiento sin aportar aislamiento efectivo adicional frente a una colección única con índice de payload sobre `tenant_id`.

Ver también 3.8: el tenant por sí solo no cubre el aislamiento entre usuarios finales.

### 3.5 Sin frameworks RAG de alto nivel

**Decidido:** pipeline escrito a mano. Única excepción, `langchain-text-splitters` como utilidad aislada de troceado.

**Motivo:** el pipeline es corto, y escribirlo directamente mantiene cada paso explícito, depurable y explicable. Para el objetivo profesional del proyecto, "implementado sin framework" pesa más que "invocada una función de librería".

### 3.6 Fusión RRF

**Decidido:** Reciprocal Rank Fusion para combinar la rama densa y la léxica.

**Descartado:** normalizar y sumar scores. Los valores de similitud coseno y BM25 no son comparables, y su calibración es frágil y dependiente del corpus. RRF combina posiciones, no puntuaciones, y funciona sin ajuste.

### 3.7 Lenguaje y stack

**Decidido:** Python 3.12 con FastAPI.

**Motivo:** es el ecosistema de la IA, y FastAPI es el estándar actual para APIs nuevas de este tipo. Complementa la experiencia previa en PHP/Laravel en lugar de sustituirla; el perfil resultante (backend + IA + infraestructura propia) es menos común que el de especialista en un solo lenguaje.

**Contrapartida asumida:** Python concentra una gran oferta de perfiles junior. La diferenciación no viene del lenguaje sino de la especialización: capas de calidad medidas y arquitectura multi-tenant.

---

Las decisiones siguientes se incorporaron tras una revisión del diseño, antes de escribir código.

### 3.8 Segundo nivel de aislamiento: `owner_id`

**Problema detectado.** El requisito de que el usuario final suba sus propios documentos (por ejemplo, facturas) y los consulte "dentro de su propio espacio" no se cumple con `tenant_id` solo. El tenant se deriva de la API key, y la API key la tiene la **aplicación cliente**, no la persona. Si lazytripz tiene N usuarios con facturas privadas, los N comparten `tenant_id` y cualquiera recupera los documentos del resto.

**Descartado:** un tenant por usuario final. Obligaría a un endpoint de aprovisionamiento de tenants, a que la aplicación cliente gestionase N API keys y a custodiar una credencial por usuario. Desproporcionado.

**Decidido:** un campo opcional `owner_id` —texto opaco, definido por la aplicación cliente, típicamente su propio identificador de usuario— que subdivide el espacio del tenant.

- Se acepta en la ingesta y en la búsqueda.
- Si la consulta lo incluye, el filtro de Qdrant es `tenant_id AND owner_id`.
- Si no lo incluye, el filtro es solo `tenant_id`: el tenant ve todo su espacio, que es lo que necesita una aplicación con corpus compartido como el portfolio.

**Asunción explícita:** Ragmur confía en que la aplicación cliente envía el `owner_id` correcto, igual que confía en su API key. La autenticación del usuario final es responsabilidad de la aplicación cliente, no de Ragmur. Este límite es deliberado: llevar la identidad del usuario final dentro de Ragmur exigiría OAuth o JWT propios, y convierte el servicio en un proveedor de identidad, que no es lo que es.

**Motivo de resolverlo ahora y no después:** el mismo que en 3.4. `owner_id` va en el payload de Qdrant, y añadirlo a posteriori obliga a reindexar todo el corpus.

### 3.9 Localizador genérico en lugar de `page`

**Problema detectado.** El diseño original guardaba un número de página por chunk. No es representable fuera del PDF:

- `python-docx` no puede dar número de página: la paginación la calcula el renderizador al maquetar, no está en el XML del documento.
- TXT y Markdown no tienen páginas en absoluto.
- Con chunks de 800 caracteres, un chunk cruza frontera de página con frecuencia, así que un único número de página por chunk es incorrecto incluso en PDF.

**Decidido:** un localizador con tipo, que cada extractor rellena con lo que su formato puede sostener.

```json
{ "locator": { "type": "page",    "start": 4, "end": 5 } }
{ "locator": { "type": "section", "value": "3.2 Plazos", "path": ["3.2 Plazos"], "ordinal": 3 } }
{ "locator": { "type": "offset",  "start": 12040, "end": 12840 } }
```

El consumidor siempre recibe algo con lo que señalar la fuente; qué precisión tenga depende del formato de origen. `documents.page_count` pasa a nullable por el mismo motivo.

### 3.10 Deduplicación por hash de contenido

**Problema detectado.** Subir dos veces el mismo fichero duplica sus chunks en el índice. Los duplicados copan el `top_k`, degradan la recuperación real e **inflan artificialmente el recall del golden set**. Dado que el valor del proyecto son sus cifras, contaminar las cifras es un fallo de primer orden.

**Decidido:** `content_sha256` calculado sobre los bytes del fichero, con unicidad por `(tenant_id, owner_id, content_sha256)`. Una segunda subida idéntica devuelve `200` con el `document_id` existente, en lugar de `202` y un documento nuevo.

### 3.11 Claves de API en tabla propia

**Problema detectado.** El diseño original guardaba `api_key_hash` en la tabla `tenants`, con restricción de unicidad: una clave por tenant, para siempre. Sin rotación, sin claves distintas por entorno, y sin poder revocar una clave filtrada salvo cortando el servicio a esa aplicación.

**Decidido:** tabla `api_keys` separada, con el modelo habitual de token con prefijo público (equivalente a Laravel Sanctum). La clave tiene forma `rgm_<key_id>_<secret>`: se localiza el registro por `key_id`, que está indexado, y se compara el secreto en tiempo constante.

**Decidido también:** el hash es **HMAC-SHA256 con una clave de servidor, no bcrypt ni argon2.** Los algoritmos de hash de contraseñas están diseñados para ser lentos a propósito, porque defienden secretos de baja entropía elegidos por humanos. Una API key es un secreto aleatorio de alta entropía generado por el servidor: no hay ataque de diccionario que frenar, y el coste deliberado (~100 ms) se pagaría en **cada petición** al servicio.

### 3.12 Capa de acceso a PostgreSQL

**Decidido:** SQLAlchemy 2.0 en estilo declarativo tipado, con `asyncpg` como driver y Alembic para migraciones.

**Motivo:** SQLAlchemy 2.0 tiene soporte de tipos real, que es lo que permite que `mypy` cubra también la capa de datos. Alembic es el equivalente directo a las migraciones de Laravel. La decisión estaba implícita en el árbol de directorios (`db/models.py`, `db/migrations/`) y en los comandos documentados, pero sin fijar; se fija aquí.

**Descartado:** `asyncpg` en crudo con SQL manual. Permite migraciones, pero exige mantener más mapeo y contratos de tipos por cuenta propia.

---

Las decisiones siguientes se incorporaron tras una revisión completa del plan contra el estado real de las bibliotecas, antes de abrir la tarea 1.1.

### 3.13 Extractor de PDF: `pypdfium2`, no PyMuPDF

**Problema detectado.** PyMuPDF ofrece AGPL o licencia comercial; el proyecto busca dependencias permisivas y mantiene MIT como licencia prevista.
La [documentación de PyMuPDF](https://pymupdf.readthedocs.io/en/latest/about.html#license-and-copyright) describe ambas opciones.
La redacción anterior confundía esta preferencia con una incompatibilidad absoluta entre cualquier uso de AGPL y código propio bajo MIT.

**Decidido:** mantener `pypdfium2`, con licencia permisiva y extracción por página.
La calidad y velocidad sobre el corpus propio se verifican; no se presupone equivalencia con otro extractor.

**Descartado:**
- *Comprar licencia comercial de PyMuPDF a Artifex.* Desproporcionado para un proyecto de portfolio.
- *Cambiar la licencia del proyecto a AGPL.* Resolvería el conflicto legal, pero un proyecto de portfolio bajo AGPL es notablemente menos reutilizable por quien lo lea, que es justo el objetivo profesional del punto 1.
- *`pypdf`.* Alternativa permisiva disponible; no se sustituye el extractor elegido sin evidencia sobre el corpus.

**Reversible con datos.** Si la extracción falla, se comparan alternativas y sus licencias antes de acordar un cambio.
Cambiar la licencia del proyecto no es la única opción posible.

### 3.14 El corpus del IDF se acota al tenant

**Decisión anterior, ahora obsoleta.** El diseño aceptaba como asunción que, con colección única, el IDF sería global sobre todos los tenants y el corpus de uno influiría en la puntuación léxica de otro.

**Ya no hace falta asumirlo.** Qdrant 1.19 —la versión fijada en `docker-compose.yml`— añade un parámetro `idf` en `SearchParams` que acepta un filtro de payload para acotar la población sobre la que se calculan las estadísticas. Se pasa el mismo filtro de tenant que ya lleva la consulta:

```python
models.SearchParams(idf=models.IdfCorpusParams(corpus=tenant_filter))
```

**Consecuencia:** el suelo de `qdrant-client` es `>=1.19` y se comprueba también la capacidad del servidor.
Omitir el parámetro mantiene estadísticas globales; un cliente antiguo no garantiza aceptar un parámetro desconocido sin error.
La implementación debe fallar si no puede aplicar el corpus requerido, no retirar el parámetro para continuar.

**Precisión de alcance:** el corpus incluye también `owner_id` cuando existe, para evitar influencia léxica de otros usuarios del tenant.
El filtro `document_ids` restringe los resultados, pero mantiene las estadísticas del espacio autorizado.
[Referencia de Qdrant 1.19](https://qdrant.tech/blog/qdrant-1.19.x/#per-tenant-idf-statistics).

### 3.15 El fichero original se conserva en disco

**Problema detectado.** El reindexado de 1.4 necesita releer el original y el modelo de datos no indicaba dónde conservarlo.
La deduplicación, por sí sola, requiere el hash y la fila existente; no necesita releer el original.

**Decidido:** los bytes se guardan bajo un `STORAGE_DIR` configurable y la fila de `documents` lleva `storage_path`. El borrado de un documento —y el de un tenant completo— elimina también sus ficheros.

**Descartado:** guardar los bytes en la propia tabla. Simplifica el borrado en cascada, pero infla la base de datos y sus copias de seguridad con contenido que nunca se consulta por SQL.

**Por qué importa ahora:** la tarea 1.7 termina reajustando los parámetros de troceado con los datos de evaluación, lo que regenera todos los chunks. Sin el fichero original, ese reajuste —que está previsto y es el objetivo de la fase— obligaría a volver a subir el corpus entero a mano.

### 3.16 Unicidad de la deduplicación con `owner_id` nulo

**Problema detectado.** La restricción `unique (tenant_id, owner_id, content_sha256)` no detecta duplicados cuando `owner_id` es nulo, porque PostgreSQL no considera iguales dos `NULL` dentro de una restricción de unicidad. `owner_id` es nulo precisamente en los documentos del propio tenant, que es el caso del portfolio: la deduplicación habría fallado en su escenario principal, en silencio, y contaminando las cifras de 1.7 tal como advierte §3.10.

**Decidido:** declarar la restricción con `NULLS NOT DISTINCT` (`postgresql_nulls_not_distinct=True` en SQLAlchemy). Requiere PostgreSQL 15 o superior; el proyecto usa 17.

**Descartado:** una columna generada que sustituya el nulo por una cadena centinela, o dos índices parciales. Ambas funcionan y las dos añaden un artefacto que hay que recordar al leer el esquema, cuando el motor ya ofrece la cláusula exacta.

**Consecuencia asumida.** La unicidad incluye `owner_id`, así que el mismo fichero subido por N usuarios de un tenant produce N copias de sus chunks. Es el precio del aislamiento por usuario final; implica que una consulta a nivel de tenant puede recibir fragmentos idénticos repetidos en el `top_k`.

### 3.17 El idioma de la rama léxica es una decisión, no un valor por omisión

**Problema detectado.** El BM25 de FastEmbed aplica stemming y eliminación de palabras vacías antes de emitir el vector disperso, y su parámetro `language` vale `english` si no se indica. Sobre corpus en español, eso trocea mal las palabras y filtra las vacías del idioma equivocado. Como con `modifier=IDF`, **no lanza ningún error**: recupera peor y solo se detecta midiendo.

**Decidido:** el idioma se declara explícitamente y la elección entra en el alcance de la evaluación de 1.7, comparando `language="spanish"` contra `disable_stemmer=True` sobre el corpus real. Con corpus mixto español/inglés no hay respuesta evidente: un stemmer del idioma equivocado puede ser peor que ninguno.

### 3.18 Los modelos se cargan al arrancar

**Ambigüedad detectada.** «Carga perezosa» aparecía en las convenciones y en la tarea 1.4, mientras 1.9 define `/ready` como «modelos cargados». Son incompatibles: si la carga se difiere a la primera petición, `/ready` no puede decir la verdad, y el orquestador manda tráfico a un proceso cuyas primeras peticiones expirarán esperando decenas de segundos.

**Fijado:** «carga perezosa» significa *una sola vez por proceso y reutilizada entre peticiones*, no *diferida hasta que alguien la pida*. Los modelos se instancian en el `lifespan` y viven en `Resources`. La contrapartida —arranque lento— es exactamente lo que `/ready` existe para comunicar.

### 3.19 Consistencia de la ingesta en una instancia

**Refinamiento:** se mantienen `BackgroundTasks`, PostgreSQL, Qdrant y disco, con una sola instancia escritora en fase 1.
No existe una transacción entre esos tres almacenes; la recuperación tras fallos debe ser explícita.

PostgreSQL determina la disponibilidad mediante `indexed`. Búsqueda y verificación comprueban ese estado antes de exponer texto.
El borrado usa `deleting` y conserva la fila hasta confirmar la limpieza externa; la tarea 1.2 incorpora el estado mediante migración.
Los trabajos interrumpidos, incluidos `pending`, se reconcilian al arrancar; los reintentos son explícitos.

**Alternativas:** una cola durable facilita reintentos automáticos, pero añade infraestructura y una dependencia aún no aprobada.
Versionar generaciones activas permite reindexar sin interrupción, pero esa capacidad sigue fuera de la fase 1.
El reindexado y el borrado de tenant usan mantenimiento con la API detenida.

### 3.20 Métricas sobre evidencias y datos reservados

**Corrección:** recall mide la fracción de evidencias relevantes recuperadas; hit-rate mide si aparece al menos una.
Reordenar conserva recall sobre todos los candidatos, pero puede cambiar recall@10 tras el corte final.

El corpus usa identificadores estables, hashes y evidencias localizadas; los chunks repetidos no generan ganancia adicional.
Las negativas se reportan por separado. Los parámetros se ajustan en desarrollo y se evalúan sobre una partición reservada.
El mismo principio se aplica a los umbrales NLI; el acuerdo de dos modelos no demuestra que sus respuestas sean correctas.

### 3.21 Coste de los rangos por rama

Se conserva RRF nativo y el contrato que expone rangos de las ramas.
`store.py` consulta también cada rama para obtener esos rangos y contabiliza ese coste en la latencia.
Durante escrituras concurrentes, esos diagnósticos no representan una instantánea transaccional; la evaluación usa un corpus inmóvil.

Fusionar en la aplicación evitaría repetir búsquedas, pero cambiaría la decisión de usar RRF nativo.
Eliminar los rangos reduciría el coste y también la observabilidad prevista; ninguna alternativa se introduce de forma implícita.

### 3.22 Veredictos NLI definidos y acotados

Los máximos de entailment y contradiction se conservan por separado; una contradicción sobre umbral tiene precedencia (refinado en §3.36: el apoyo fuerte con margen gana a la contradicción aislada).
Esta política evita declarar respaldo sin advertencia cuando dos fuentes discrepan, aunque puede aumentar falsos negativos.
La evaluación mide ese compromiso y la tasa de respaldo falso.

La entrada tiene límites de tamaño y pares; las ventanas reservan espacio para la hipótesis y los tokens especiales.
Una hipótesis demasiado larga se rechaza, en lugar de comprobar solo una parte sin indicarlo.

### 3.23 Dependencias por tarea

La lista de tecnologías del diseño no autoriza instalar paquetes nuevos. Cada tarea justifica y solicita sus dependencias antes de incorporarlas.
La tarea 1.1 usa la biblioteca estándar y las dependencias actuales; `argparse`, `secrets`, `hmac` y `hashlib` cubren su necesidad.

La tarea 1.2 debe proponer `python-multipart`, `pypdfium2` y `python-docx`, con versiones y licencias verificadas.
Las tareas 1.4, 1.6 y 1.8 proponen su runtime ML y fijan revisiones de modelos; no se instalan en esta revisión.
El troceado y la lectura del conjunto YAML también deben resolver su dependencia concreta antes de implementarse.

### 3.24 Excepciones de conexión y salud en `store.py`

La regla 8 exceptúa únicamente `create_client()` y `ping()` del argumento obligatorio `tenant_id`.
Estas funciones preparan una conexión compartida y comprueban el servidor, sin leer ni escribir documentos o fragmentos.
Exigirles un tenant introduciría un identificador sin función de aislamiento.

Las operaciones de datos mantienen `tenant_id` como primer argumento obligatorio y sus filtros de autorización.
La tarea 1.5 verifica los imports y las firmas; las excepciones no permiten acceso a datos sin tenant.

### 3.25 Estado tras la extracción

La fase 1.2 añade `extracted` para una extracción completada sin índice.
La fase 1.4 vuelve a leer el original y publica `indexed` después de indexar.
Mantener `processing` indicaría un trabajo activo que ya terminó.

La ingesta usa `python-multipart` 0.0.33 para formularios y `pypdfium2` 5.15.2 para PDF.
Usa `python-docx` 1.2.0 para DOCX. Sus licencias son Apache 2.0, BSD-3-Clause y Apache 2.0,
y MIT, respectivamente. `pypdfium2` incluye también las licencias de sus componentes.

### 3.26 Runtime de embeddings

El modo predeterminado usa PyTorch 2.12.0 para CPU, Sentence Transformers 6.2.0 y FastEmbed 0.9.1.
PyTorch ejecuta BGE-M3; Sentence Transformers aplica el modelo denso y su tokenizador.
FastEmbed implementa BM25 y distingue los pesos de documentos y consultas.
Hugging Face Hub descarga revisiones concretas; las dependencias anteriores no ofrecen estas funciones.
La instalación opcional prepara PyTorch 2.12.0 con CUDA 13.0 sin cambiar el controlador del equipo.
La resolución de dependencias se comprobó para ambos modos. La inferencia real solo se ha probado en CPU.
CUDA 13.0 GA requiere el [controlador Linux 580.65.06 o posterior](https://docs.nvidia.com/cuda/archive/13.0.0/cuda-toolkit-release-notes/index.html).
La prueba en RTX 5080 y la combinación efectiva de controlador quedan pendientes.
Cierre: GPU validada en Skynet el 2026-11-19; demo pública descartada (ver 3.33).

### 3.27 Búsqueda previa al reranking

La tarea 1.5 usa RRF con `k=2`, el valor predeterminado de Qdrant.
La configuración se registra en la respuesta. No se ajusta sin evaluación.
Desde 1.6, `rerank=true` es el valor inicial; `false` conserva el orden RRF.

### 3.28 Reranking en CPU y CUDA

El reranker usa `BAAI/bge-reranker-v2-m3` con revisión `953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e`.
Sentence Transformers lo ejecuta como cross-encoder con puntuaciones sin sigmoid.
El modelo tiene licencia Apache 2.0. Las puntuaciones no son probabilidades calibradas.
La medición preliminar en CPU está en `benchmarks/reranking-cpu-2026-11-10.md`.

### 3.29 Evaluación 1.7 con corpus mixto

El golden set usa 35 documentos y 27 consultas de SQuAD 2.0 y XQuAD en inglés y español.
El [resumen de CPU](eval/results/summary-2026-11-10T141148917615Z-all.json) registra parámetros y resultados por etapa.
La línea base es poco discriminativa: las cuatro configuraciones alcanzan recall@10 1.0 en 20 consultas positivas.
Se conservan troceado 800/120 y `top_k` 5 en API. Esta muestra no demuestra una mejora general.

### 3.30 Verificación NLI y umbrales

El verificador usa `MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7` con revisión `b5113eb38ab63efdd7f280f8c144ea8b13f978ce`.
Los umbrales 0.75/0.5/0.75 son provisionales. La [prueba funcional](eval/results/nli-test-2026-11-11.json) contiene nueve afirmaciones manuales y no justifica una calibración.
Falta evaluar fragmentos reales, incluidas negaciones, cifras, fechas y correferencias, con particiones por documento.
Cierre: umbrales 0.75/0.5/0.75 calibrados en desarrollo y evaluados en reserva el 2026-11-18 (ver `ROADMAP.md` 1.8).

### 3.31 Cierre operativo de la fase 1

`/health` indica proceso vivo y `/ready` comprueba PostgreSQL, Qdrant y modelos cargados. El límite por clave devuelve 429 con `Retry-After`; la capacidad de ingesta y las dependencias caídas devuelven 503. El borrado de tenant exige API detenida y elimina puntos, ficheros y filas. El contenedor instala la rueda CPU por defecto y la variante CUDA con `INSTALL_CUDA=true`, con volúmenes para modelos y `STORAGE_DIR`. Licencia MIT con titular confirmado.

### 3.32 Exposición pública de la demo

**Decidido:** tenant público dedicado (D1) con solo documentos del manifiesto y `owner_id=ue-publico`, más proxy inverso simple con lista permitida (D2 nginx).
La clave de demo es dedicada y se verifica contra `api_keys` (`key_id`, `tenant_id`, `revoked_at`); la clave de ingesta nunca la usa el proxy.
Sin alcances por clave, sin migración, sin BFF en Python.
Rutas públicas: `GET /health`, `POST /v1/search`, `POST /v1/verify`.
Todo lo demás devuelve 404 en el proxy, incluidos `/ready`, `/docs`, `/redoc`, `/openapi.json` y `/v1/documents*` (D5).
Túnel de salida sin puerto entrante; el proveedor se confirma al aprobar el diseño (D3).
Con Cloudflare Tunnel, el proxy recupera la IP del visitante con `CF-Connecting-IP` y `set_real_ip_from` acotado a la dirección única del conector; con Tailscale Funnel en HTTP no hay IP de cliente y el límite por IP exige TCP con `--proxy-protocol` o no existe.
Redes separadas `edge` e `internal`; la clave viaja en un fichero incluido fuera de Git, sin `envsubst`.
Demo solo API con ejemplos `curl`, sin página y sin CORS (D4).
Objetivo p95 provisional para `/search` con rerank en RTX 5080, a medir en F05d (D6).

**Motivo:** el tenant dedicado es el control principal; el proxy solo filtra y limita.
Fijar la versión de nginx y del conector deja el despliegue reproducible.

**Descartado:**
- *Alcances por clave.* Exigiría migración y lógica nueva para un beneficio que ya da el tenant dedicado.
- *BFF en Python.* Añade código propio y reescritura JSON sin control nuevo frente al proxy simple.
- *Caddy.* Alternativa válida, pero con menos evidencia operativa reunida para este despliegue.
- *Reenvío de puertos.* Abre entrada y exige firewall, DNS y TLS propios frente al túnel saliente.

### 3.33 Cierre privado de 1.9 sin demo pública

**Decidido (usuario, 2026-11-19):** la demo pública no es necesaria; 1.9 cierra
en privado. F05e queda descartada. F05d desplegó la imagen endurecida en
Skynet (usuario `ragmur` UID 10000, CUDA) y midió en RTX 5080: `/search` con
rerank p50 251 ms / p95 293 ms (conc=1), p95 859 ms (conc=4), saturación con
cola ordenada desde conc=16 sin 500; `/verify` 143 ms. Límites finales sin
cambiar código: `INFERENCE_MAX_REQUESTS=16`, cuota 60/min por clave, tasas
nginx 5r/s como valor de diseño para una hipotética exposición. Sin plazo de
retención de logs por días (rotación por tamaño). Detalle en
`benchmarks/load-gpu-2026-11-19.md`.

**Motivo:** el uso previsto es privado; exponer no aporta y añade superficie
(GPU, DNS/TLS, túnel). El proxy de F05b queda validado en local por si se
reabre la exposición en el futuro.

### 3.34 Banco de pruebas con agentes lectores

**Decidido (usuario, 2026-11-21):** la fase 1 está cerrada y la fase 2 queda abierta.
`/search` y `/verify` siguen funcionando sin ningún LLM.
En `eval/`, el LLM actúa solo como lector bajo prueba: recibe fragmentos
recuperados y responde sobre ellos. La respuesta correcta sale del dataset o
de la construcción del caso, nunca del LLM. Ningún LLM juzga la aceptación.
Las cifras obtenidas con LLM se publican aparte de las cifras de fase 1.

**Motivo:** la línea base de fase 1 mide solo recuperación. Para medir cuánto
aporta el LLM como lector hace falta un banco donde el contexto esté fijado
de antemano y la puntuación sea contra etiquetas humanas. XQuAD-es abre el
banco; después siguen NoMIRACL-es (abstención) y SciFact como lector NLI.
El modelo local queda fijado para reproducibilidad.

**Contrafactual emparejado.** El control contrafactual usa los mismos
fragmentos de la caché, con la respuesta sustituida por la de otra pregunta
del mismo artículo. No usa un tenant aparte: el IDF se acota por tenant
(ver §3.14), así que otro tenant cambiaría las estadísticas léxicas y el
par dejaría de estar emparejado.

**Descartado:**
- *Generador de conjuntos de prueba de RAGAS.* Depende de LangChain como
  framework, lo que choca con la regla 6. Sirve como métrica en 2.4, no como
  fuente de casos.
- *Agentes de código (Claude, OpenCode) como lectores.* No escalan a miles de
  llamadas y su comportamiento no es reproducible entre versiones. El lector
  es un modelo fijado por identificador, con prompt y semilla congelados.
- *LLM como fuente de etiquetas o como juez de aceptación.* Las etiquetas
  propuestas por IA nunca son verdad: precedente F01 en `eval/NLI.md`, donde
  dos reservas generadas por IA quedaron quemadas y excluidas como oro.
  El acuerdo entre dos modelos tampoco demuestra corrección.

**Dependencia nueva (regla 9): `litellm==1.108.2`.**
Frente a `httpx` directo, LiteLLM ofrece una sola interfaz para
`lm_studio/`, `ollama/` y los proveedores remotos previstos
en 2.1, más el recuento de tokens de uso por petición. Licencia MIT.
Corrección: la versión 1.108.2 no trae ruta `opencode_go/`. OpenCode Go se
usa con prefijo `openai/`, `api_base` de Go y cabecera `x-opencode-session`.
El banco de pruebas usa un modelo local fijo o un proveedor que permita
evaluación por lotes. OpenCode Go solo sirve para humo puntual, salvo que
el usuario decida otra cosa. Go está diseñado para tráfico de agentes de
código. Su uso está monitorizado y el cupo de 5 horas y el semanal son
compartidos.
Peso transitivo: `openai`, `tiktoken`, `tokenizers`, `huggingface-hub`,
`aiohttp`, `boto3` y otros. La versión 1.107.0 quedó marcada como
comprometida por el propio proveedor el 2026-10-21, así que la versión queda
fijada en `uv.lock` y no se acepta un rango abierto.
Medido en `uv.lock`: `filelock` baja de 4.2.10 a 3.32.7, `certifi` sube de
2026.7.22 a 2026.11.20, y `openai` 3.57.0 trae `httpx2`/`httpcore2` (nombres
renombrados por el propio `openai`, conviven con `httpx`/`httpcore`) más
`truststore`.
Arranque sin red: `provider.py` fija `LITELLM_LOCAL_MODEL_COST_MAP=True`
antes de importar `litellm`, así no descarga el mapa de costes de modelos al
importar (verificado en `litellm/__init__.py`: `get_model_cost_map(url=...)`
corre en el import; el propio `get_model_cost_map.py` documenta la variable
como interruptor). Sin `noqa E402`: ruff 0.16.2 exime `os.environ.setdefault`
previo a imports (comprobado: `print()` sí dispara E402, `setdefault` no);
añadir el `noqa` rompería `RUF100` y con él `ruff check`.

## 4. Aclaraciones conceptuales fijadas

Puntos que se aclararon durante el diseño y que conviene no volver a confundir:

| Confusión | Aclaración |
|---|---|
| "Entrenar los embeddings" | Los modelos de embeddings **no se entrenan**. Se usa un modelo preentrenado (bge-m3) para convertir texto en vectores. |
| "La búsqueda vectorial busca palabras literales" | La búsqueda densa opera por **significado**; BM25 es la que opera por coincidencia literal. La búsqueda híbrida combina ambas porque cubren fallos distintos. |
| "La fase 1 no usa IA" | La búsqueda de la fase 1 no usa **LLM**. Sí usa modelos: embeddings, cross-encoder de reranking y NLI de verificación. Ninguno requiere GPU; todos funcionan en CPU. Un LLM como verificador se midió en `eval/` (§3.41) y no se adopta en la fase 1. |
| "La fase 3 hace falta para subir PDFs" | Ingerir PDF con capa de texto es extracción programática y pertenece a la fase 1. La fase 3 solo resuelve documentos **escaneados o fotografiados**, que carecen de texto extraíble. |
| "Cliente" en la documentación | Significa **aplicación cliente** (la que consume la API), no cliente de pago. |
| "La redacción la hace el cliente" | Cierto **solo en fase 1**. En el estado final, `/answer` redacta dentro de Ragmur. |
| "El tenant aísla a cada usuario" | El tenant aísla a cada **aplicación cliente**. El aislamiento entre usuarios finales de una misma aplicación lo da `owner_id` (ver 3.8). |
| "El reranking no cambia recall@10" | Conserva los candidatos, pero puede cambiar los diez primeros. Se comparan cobertura antes del corte y métricas de salida. |

## 5. Requisitos explícitos

- Desarrollo modular y estrictamente secuencial: no se abre una fase hasta cerrar la anterior por completo, evaluación incluida.
- Proveedor de LLM intercambiable **en caliente**, sin reinicio: modelos locales (Ollama sobre RTX 5080) y remotos (OpenAI, Anthropic, Gemini). Implementado con LiteLLM y configuración por tenant.
- Varios proyectos propios consumiendo la misma instancia con corpus completamente aislados.
- Ingesta de documentos por parte del usuario final (por ejemplo, facturas) consultables dentro de su propio espacio. Resuelto mediante `owner_id` (ver 3.8).

## 6. Criterios de calidad no negociables

1. Ninguna afirmación sobre la calidad de recuperación sin una cifra que la respalde, procedente de `eval/`.
2. Parámetros de troceado, `top_k` y umbrales ajustados con datos de evaluación, nunca por intuición.
3. Todo test de recuperación comprueba el aislamiento entre tenants, y entre `owner_id` dentro de un mismo tenant.
4. Las limitaciones conocidas se documentan en lugar de ocultarse; son parte del resultado del proyecto.
5. Cada cifra identifica su etapa: recall@candidates antes del reranking; recall@10, MRR@10 y nDCG@10 sobre la salida final.
6. Toda cifra de latencia se publica indicando el hardware sobre el que se midió.

## 7. Hardware de referencia

Las mediciones del proyecto se toman sobre el homelab propio: **RTX 5080**, que aloja además Ollama para la fase 2.

Los modelos previstos conservan un modo CPU para reproducibilidad. No hay mediciones propias que demuestren una relación concreta entre latencias CPU y GPU.
El informe registra hardware, precisión, lote y concurrencia, además de versiones.

**Corrección de compatibilidad.** CUDA 12.8 fue una opción inicial para Blackwell, no una restricción permanente.
[PyTorch 2.12](https://pytorch.org/blog/pytorch-2-12-release-blog/) retira esa rueda y recomienda CUDA 13 para Blackwell, con controlador compatible.
La tarea 1.4 fija la combinación validada y una variante CPU para CI; no cambia el controlador del equipo como efecto secundario.

**Modelo NLI.** Se mantiene `MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7` como candidato inicial.
Su [ficha](https://huggingface.co/MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7) no demuestra superioridad sobre otras variantes en el corpus de Ragmur.

### 3.35 Umbral de respaldo 0.90 (U02-VER iteración 1)

**Decidido:** el umbral de respaldo (`verify_supported_threshold`) sube de 0.75 a 0.90.
Los 125 falsos apoyos de práctica son errores seguros del modelo (respaldo alto, contradicción casi nula, margen mínimo 0,60), así que ningún margen ni rasgo barato los separa de los apoyos correctos; solo el umbral los recorta. Medido en práctica (Skynet, 3124 pares): respaldo falso 0,0702 → 0,0472, recall de apoyo 0,5763 → 0,5048 (suelo 0,50). Las celdas esperadas de `nli_data.py` se recalibran a la nueva conducta en el mismo cambio.

### 3.36 El respaldo fuerte con margen gana a una contradicción aislada (D7)

**Decidido (usuario, 2026-11-24):** en `/verify`, una contradicción sobre su umbral ya no vence siempre. Si el entailment supera el umbral de respaldo (0,90) y aventaja a la contradicción en el margen de conflicto (`verify_conflict_margin`, 0,15 por defecto), el veredicto es `supported`.

**Motivo:** con la precedencia absoluta, una sola fuente ruidosa con contradicción sobre 0,75 envenenaba la frase aunque otra la respaldase con 0,95. Medido en práctica (InferES, matrices de distractores): verdades marcadas como contradichas 5,1 % con un texto, 11,1 % con tres y 14,1 % con cinco. En la fase 2, `/answer` cita varios fragmentos, así que el coste crecía con cada cita añadida.

**Alcance exacto:** con un solo fragmento el margen nunca cambia nada: entailment y contradiction salen de la misma distribución y suman como mucho 1, así que entailment alto obliga a contradicción casi nula. La regla solo actúa con máximos de fragmentos distintos. La cifra principal del arnés (respaldo falso y recall de apoyo sobre la matriz de un texto) queda intacta por construcción; lo que se mide son las matrices de 3 y 5 textos.

**Medido (Skynet, RTX 5080):** suite 493 pasados, 0 fallos y 11 saltos conocidos sobre `4642727` (20261124T025240-5af7e162). Verdades contradichas con 3 textos: 149→138; con 5 textos: 189→174. Respaldo falso y recall de apoyo sin cambio. Celdas de 3 y 5 textos recalibradas al valor medido y verificadas en verde sobre `ac6b273` (20261124T025744-1508a4ad, salida 0); las de 1 texto quedan iguales.

**Coste asumido:** un conflicto real donde el respaldo domina en margen se declara `supported` en lugar de `contradicted`. La contradicción conserva la precedencia cuando el margen no se alcanza.

**Réplicas:** la ruta del servicio y `eval/phase1/nli_data.py` (réplica declarada de la ruta) aplican la misma regla y el test D7 pasa de `xfail` a normal. `eval/nli_run.py` conserva la cadena histórica: es el instrumento del protocolo F01, puntúa cada hipótesis contra una premisa única y allí el margen no puede dispararse.

### 3.37 Las continuaciones empiezan en frontera de palabra (D5)

**Decidido (usuario, 2026-11-24):** el troceador adelanta el inicio de cada continuación hasta la frontera de palabra más cercana dentro del solape, en lugar de cortar en `fin - solape` sin más.

**Motivo:** el 64 % de las continuaciones medidas (4.236 de 6.562, prototipo del 2026-11-22) empezaba a mitad de palabra. Ese prefijo truncado ensucia el embedding denso del fragmento y la premisa que recibe el verificador NLI.

**Límite asumido:** si el solape no contiene ninguna frontera (palabra más larga que la ventana), el inicio queda al final del fragmento anterior. La cobertura del texto normalizado prevalece sobre la frontera de palabra, y la reconstrucción sin pérdida no cambia. El solape efectivo puede quedar por debajo del configurado; es un máximo, no una garantía.

### 3.38 Los extractores leen tablas, títulos en español y código cercado (D2, D3, D4)

**Decidido (autonomía delegada por el usuario, 2026-11-24, dentro de U02):** tres arreglos en `extractors/core.py`.

- **D2.** El DOCX ya no se rechaza entero por texto en tablas, cabeceras o pies. El texto de las tablas de primer nivel se extrae en orden de documento (las celdas combinadas, en horizontal o en vertical, se leen una vez: se recorren los elementos `<w:tc>` reales, porque `row.cells` repite la celda de origen). Lo que el lector no extrae (cabeceras, pies, notas, contenido anidado y tablas dentro de tablas) deja un aviso en `warnings`, que acaba en `diagnostic` del documento. Si no queda ningún texto, el rechazo se mantiene.
- **D3.** El estilo `Ttulo1`, `Ttulo2`, etc. (Word en español pierde la tilde al crear el identificador) abre sección como `Heading1`.
- **D4.** Una línea `#` dentro de un bloque cercado con tres o más `` ` `` o `~` no abre sección. Un cierre exige el mismo carácter, al menos la misma longitud y nada detrás. Una línea con acentos graves en su texto de apertura es código en línea, no un bloque. Un bloque sin cierre llega hasta el final, como en CommonMark.

**Motivo:** el rechazo total perdía documentos legibles por un pie de página. Un título mal detectado deja fragmentos sin su sección y un `#` de código inventa secciones falsas.

**Alternativa descartada:** extraer solo el cuerpo y avisar también de las tablas. Una tabla es contenido, no decoración, y omitirla en silencio empeora la recuperación.

**Coste asumido:** un DOCX con texto solo en cabecera o pie sigue rechazado. Un DOCX con texto en cabecera, pie o notas más cuerpo se indexa sin ese texto y lo avisa.

### 3.39 El divisor de frases respeta abreviaturas, citas y listas (D6)

**Decidido (autonomía delegada por el usuario, 2026-11-24, dentro de U02):** `split_claims` ya no corta en tres casos. Tras una abreviatura de una lista corta y fija en español (Dr., Sra., Prof., Art., etc.). Tras el número de una lista (`1.` o `1)`). Antes de una cita numérica (`[1]`, `[1, 2]`, `[1][2]`), que se queda con la frase que cita.

**Motivo:** cada frase pasa al verificador NLI como una afirmación. Una frase cortada en «El Dr.» o un fragmento «[1]» suelto se puntúa como `unsupported` por falta de contexto.

**Alternativa descartada:** una librería de segmentación o un modelo (regla 9 y principio de la fase 1: sin LLM ni dependencias nuevas). «etc.» no figura entre las abreviaturas porque suele cerrar frase.

**Límite asumido:** las iniciales sueltas («J. R. Tolkien») y las abreviaturas fuera de la lista siguen cortando. La lista se amplía solo con casos medidos.

### 3.40 El número de candidatos queda en 30 (U02-SEARCH)

**Decidido (autonomía delegada por el usuario, 2026-11-24):** el valor por defecto de `candidates` no cambia. Más candidatos mejoran la recuperación, pero poco y a un coste de latencia alto.

**Medido (Skynet, RTX 5080, 15.944 consultas de práctica, ejecución `20261124T051257-7b81029e`):** cobertura del documento entre los candidatos híbridos 94,12 % con 30, 95,56 % con 50 y 97,08 % con 100. Tras el reranker, sobre una de cada diez consultas (1.595): doc@5 90,91 %, 91,54 % y 91,85 %; ans@5 89,65 %, 90,09 % y 90,09 %. En pares, 50 candidatos arreglan 11 consultas y rompen 3; 100 arreglan 18 y rompen 4. La mediana del reranker sube de 154 ms a 251 ms y a 485 ms.

**Lectura:** la cobertura sube 3 puntos con 100 candidatos, pero el reranker solo convierte uno de ellos en acierto en el top 5. Las consultas que faltan son sobre todo preguntas que no se entienden solas («¿Quién dirige la compañía?») o con varios documentos casi iguales. Más candidatos no las resuelve.

**Alternativa disponible sin cambio de código:** la API admite `candidates` hasta `search_max_candidates` (100) por petición. Un cliente que valore más la cobertura que la latencia puede pedir 50 o 100.

**Límite:** el barrido usa solo datos de práctica y el corpus de noticias de XQuAD y SQAC. No predice el comportamiento sobre otros corpus. La medida con los 88 PDF reales queda fuera de este ciclo.

### 3.41 Un LLM como verificador se mide en `eval/`, no se adopta en la fase 1 (corregida el 2026-12-03)

**Corrección del usuario (2026-12-03):** el 2026-11-25 esta entrada decía que el LLM podía ser el verificador de la fase 1 «si ganaba». Esa no era la intención. El usuario quería usar la IA como ayudante en pruebas largas con respuesta conocida, para afinar el margen del NLI o elegir el mejor NLI. La fase 1 sigue siendo cómputo sin LLM. La regla 2 de `AGENTS.md` vuelve a prohibir el LLM en `/verify` durante la fase 1.

**Qué se conserva:** el experimento. En `eval/`, un LLM puede actuar como candidato a verificador, como sistema bajo prueba. Ningún LLM crea etiquetas de referencia ni decide una aceptación: la nota la calcula un programa. Las cifras con LLM se publican aparte de las cifras de fase 1. Toda llamada a un LLM pasa por `llm/provider.py` (regla 7). La prohibición de etiquetas y notas puestas por un LLM queda sustituida por §3.98.

**Motivo original de la medición:** el NLI queda en respaldo falso 0,0472 con recall de apoyo 0,5048 y sin margen de umbral (§3.35). En el examen ciego de 150 pares del prototipo del 2026-11-22, dos LLM acertaron más que el NLI (73,3 % y 77,3 % frente a 56,0 %).

**Consecuencias:** un verificador LLM añade latencia (unos 0,5 s por frase frente a unos pocos ms), memoria de GPU y un servicio más del que depende `/verify`. Esos costes se discuten en la fase 2, donde el roadmap ya prevé el modo `verifier=nli|llm` (tarea 2.3).

### 3.42 Veredicto del ciclo vigilante (2026-11-26)

**Decidido:** el ganador del ciclo V es **AND(base, L1)** (el apoyo solo vale si la base y `gemma4:12b` apoyan a la vez; base a umbral 0,75, L1 discreto).

**Medido (Skynet, RTX 5080):** confirmación FS 0,0164 / recall 0,5000 (n=1.621, Wilson [0,0100, 0,0269]); global 0,0202/0,5056 (n=3.124); EU dev 0,0063/0,5541 (n=233). Elegibles que cumplen R1 y R2: AND(base,C3) (0,0350/0,5226), L1 (0,0361/0,7147) y AND(base,L1) (0,0164/0,5000). Gana el menor FS en confirmación: AND(base,L1).

**Bloqueadas con motivo:** L2 (`gpt-oss:20b`) sin cifras: pide 15 GB libres de VRAM y solo había 13,2 GB con el despliegue parado (12,9 GB tras dos esperas de 15 min, regla G4). C1, C3 y C4 solos, AND(base,C1) y AND(base,C4): no cumplen R1. C4 solo, además, no es elegible por diseño: es binario y nunca contradice. Detalle en `eval/results/vigilante-2026-11-26.md`; cifras en `nli-candidates-2026-11-26.md/.json` y `llm-verifier-2026-11-26.md/.json`.

**No se adopta nada:** la adopción era N04 y exigía orden del usuario (dos modelos en `/verify`, cascada con Ollama, VRAM conjunta, latencia suma de ~0,5 s por frase).

**Cierre (2026-12-03):** N04 se cierra sin adoptar. Con la corrección de §3.41, el LLM no entra en la fase 1. El NLI actual (umbral 0,90) sigue siendo el verificador. Entre los candidatos sin LLM, AND(base, C3) mejora poco (confirmación 0,0350/0,5226) y sus márgenes de error se solapan con los del NLI actual: queda como mejora posible, sin adoptar. AND(base, L1) es el punto de partida de la fase 2.

### 3.43 Las herramientas de test no piden permiso (decisión del usuario, 2026-12-04)

**Decidido:** la regla 9 de `AGENTS.md` solo exige confirmación para dependencias de ejecución. Una herramienta de test o desarrollo se añade al grupo `dev`, o se lanza con `uvx` sin tocar `pyproject.toml`, y se anota aquí el motivo.

**Motivo:** el usuario escribió la regla sin conocer el coste. Pedir permiso para cada herramienta de pruebas frena el refuerzo de la fase 1 y no protege al servicio, porque esas herramientas no se instalan en la imagen de despliegue.

**Herramientas del ciclo R:** Hypothesis (pruebas de propiedades), Schemathesis (pruebas generadas desde el esquema OpenAPI, por `uvx`), Locust (carga, por `uvx`) y `pyarrow` en el grupo `dev` (R00b: leer los parquet de UniDoc-Bench y LLM-AggreFact; no viaja en la imagen del servicio). Toxiproxy se descartó el 2026-12-04: exige descargar una imagen de Docker, que las reglas de Skynet prohíben; los cortes se hacen con `docker pause` y `docker stop`.

**Hypothesis (R01):** pruebas de propiedades del troceado (`tests/ingestion/test_chunker_properties.py`) y del divisor de frases (`tests/verification/test_splitter_properties.py`). Motivo: los tests escritos a mano no prevén casos raros (acentos y ñ, caracteres combinantes, CRLF y CR, tabuladores, líneas en blanco, bloques de código cercados, listas, palabras sin espacios, emoji, cadenas vacías). Cada propiedad usa 1000 ejemplos con semilla fija (`derandomize=True`) y 0 fallos. No viaja en la imagen del servicio.

**Schemathesis (R02):** pruebas generadas desde `/openapi.json` contra la API real desechable de Skynet, lanzadas con `uvx schemathesis@4.33.4` (la última estable con al menos 2 semanas el 2026-12-04: publicada el 2026-11-12; la 4.34.0 es del 2026-11-22 y aún no cumple). Motivo: ningún test escrito a mano cubre la combinatoria de entradas inválidas (cuerpos, consultas, cabeceras, ficheros) en las 8 operaciones; la etapa `fuzz` del runner la ejecuta con semilla fija (`20261204`), 200 ejemplos por operación y reenlaces del túnel ante cortes. Las desviaciones ya aceptadas (F10, A5, A8) viven en `eval/phase1/fuzz_known.yaml`. No viaja en la imagen del servicio.

**Locust (R09b):** carga contra la API real desechable de Skynet, lanzada con `uvx locust@2.47.0` (la última estable con al menos 2 semanas el 2026-12-04: publicada el 2026-10-21; la 2.48.0 es del 2026-12-02 y aún no cumple). Motivo: medir cuánta carga aguanta la API exige usuarios a la vez con mezcla realista (buscar, verificar, listar, subir), que ningún test escrito a mano produce; la etapa `load` la ejecuta sin cabeza con semilla fija (`20261204`), tres peldaños (5, 25 y 50 usuarios) y reenlaces del túnel ante cortes. La API desechable sube las dos cuotas (por clave a 6000/min y por IP a 60000/min; el producto sigue en 60 y 120): sin ellas, los limitadores tapan la capacidad de inferencia e ingesta. Ojo medido en R09b: todo el tráfico del túnel sale con la misma IP, así que el limitador por IP (120/min) frena a todos los tenants juntos; es comportamiento documentado (429 con `Retry-After`), no defecto. No viaja en la imagen del servicio.

**Se mantiene:** una dependencia que viaje dentro del servicio sigue necesitando propuesta y confirmación.

### 3.44 Reintento automático del indexado y límite por IP solo para fallos (decisión del ciclo R, 2026-12-05)

**Decidido 1:** si el indexado falla, el servicio repite el intento hasta `INGESTION_INDEX_RETRIES` veces (3) con espera doble cada vez desde `INGESTION_RETRY_BACKOFF_SECONDS` (10 s: 10, 20 y 40 s). Solo después marca el documento `failed`. Un documento sin texto indexable (`ValueError`) no se repite.

**Motivo 1:** R09a mostró que una pausa de Qdrant de 20 s dejaba 4 de 5 documentos en `failed` y pedía reintento manual. Cada intento limpia los puntos parciales antes de escribir, así que repetir es seguro. Total de espera 70 s: cubre cortes cortos sin ocupar la cola con cortes largos.

**Alternativa descartada 1:** una cola durable con reintentos tras reinicio. Pide una dependencia nueva y la fase 1 usa una sola instancia.

**Decidido 2:** el límite por IP (`AUTH_RATE_LIMIT_*`) cuenta solo las autenticaciones fallidas. Las peticiones con clave válida no gastan ese cupo; ya tienen el límite por clave (60 por minuto).

**Motivo 2:** R09b midió que todo el tráfico de un túnel sale con una IP y que el límite por IP frenaba a todos los tenants juntos. El fin del límite por IP es frenar el adivinado de claves, y eso solo exige contar los fallos.

**Alternativa descartada 2:** un límite nuevo por tenant. El límite por clave ya acota a cada cliente y no hay evidencia de que haga falta otro.

### 3.45 Ciclo S: inglés, PDF en español y candidatos (decisión del orquestador, 2026-12-05)

**E01 antes que U03.** U03 gasta los sellados una sola vez y debe medir el verificador ya congelado. Mientras el verificador en inglés siga abierto, U03 espera. El español no cambia en ningún caso del ciclo S.

**E01, hallazgo:** el 19 % de falso apoyo en inglés no se arregla con el umbral. Con el modelo actual, FS 0,05 exige umbral 0,996 y deja el recall en 0,11 (AUC 0,67). MiniCheck-RoBERTa-Large (MIT, `lytang/MiniCheck-RoBERTa-Large`) separa mucho mejor (AUC 0,83): umbral 0,957 elegido en selección, FS 0,049 y recall 0,356 en `test` (el actual: FS 0,043 y recall 0,125). Detalle en `eval/results/nli-en-2026-12-05.md`.

**E01, decisión:** no se adopta en el servicio esta noche. Adoptarlo exige un segundo modelo en memoria, detectar el idioma y decidir qué significan `weak` y `contradicted` en inglés (MiniCheck solo da apoyo). Eso cambia el contrato de `/verify` y pide la confirmación del usuario (regla 9). El código de medida queda en `eval/phase1/nli_en_compute.py` y `nli_en_select.py`.

**S02:** sustituye a S01 (los 88 PDF personales ya no existen). 201 preguntas humanas de RAGQuAS sobre PDF generados desde sus páginas web (`reportlab==5.1.0`, herramienta de desarrollo, §3.43) y las 20 preguntas de oro de BOE sobre PDF reales de boe.es. La parte `generated` de BOE queda fuera porque la hizo un LLM. Resultado en `eval/results/search-es-pdf-2026-12-05.md`.

**C01:** con 50 y 100 candidatos la ganancia en confirmación es 0,000 en hit@5 y MRR@10. Se mantienen 30 (§3.40).

## 8. Trabajo posterior contemplado

Solo tras cerrar las tres fases: servidor MCP sobre Ragmur, ingesta incremental sin downtime, cache de embeddings de consultas frecuentes, panel de administración.

---

## Glosario

- **RAG** — Retrieval-Augmented Generation. Recuperar fragmentos relevantes de un corpus propio y aportarlos como contexto al generar una respuesta.
- **Embedding** — Representación numérica de un texto que permite comparar significados por proximidad vectorial.
- **BM25** — Algoritmo clásico de recuperación léxica, por coincidencia de términos. Sin modelo de por medio.
- **IDF** — *Inverse Document Frequency*. Componente de BM25 que da más peso a los términos raros del corpus que a los frecuentes. Sin él, BM25 puntúa solo por repetición y pierde precisamente lo que aporta frente a la búsqueda densa.
- **Búsqueda híbrida** — Combinación de recuperación densa (semántica) y léxica (BM25).
- **RRF** — Reciprocal Rank Fusion. Fusión de varios rankings por posición en lugar de por puntuación.
- **Cross-encoder** — Modelo que procesa consulta y fragmento conjuntamente para puntuar relevancia con mayor precisión que la comparación de vectores. Se aplica solo a un conjunto reducido de candidatos por su coste.
- **Reranking** — Reordenación de los candidatos recuperados mediante un cross-encoder.
- **NLI** — Natural Language Inference. Clasificación de un par (premisa, hipótesis) como entailment, neutral o contradiction. Base de la verificación de citas.
- **Chunk** — Fragmento en que se divide un documento antes de indexarlo.
- **Tenant** — Espacio aislado dentro del servicio, correspondiente a una aplicación cliente: sus documentos, su índice y su configuración.
- **`owner_id`** — Subdivisión opcional del espacio de un tenant, correspondiente a un usuario final de la aplicación cliente.
- **Localizador** — Referencia a la posición de un chunk dentro de su documento de origen: página, sección o desplazamiento, según lo que el formato permita.
- **recall@k**: fracción de evidencias relevantes distintas recuperadas entre las esperadas, promediada sobre consultas positivas.
- **hit-rate@k**: proporción de consultas positivas con al menos una evidencia relevante entre los primeros k resultados.
- **MRR** — Mean Reciprocal Rank. Media del inverso de la posición del primer resultado correcto. Sensible al orden, no solo a la presencia.
- **nDCG@k** — Normalized Discounted Cumulative Gain. Mide la calidad del orden de los k primeros resultados. Es la métrica adecuada para el reranking, que reordena sin añadir.
- **Golden set** — Conjunto versionado de consultas con su fuente esperada, usado para medir la recuperación de forma reproducible.

### 3.46 Segundo verificador para el inglés (decisión del usuario, 2026-12-05)

El usuario pide servir español e inglés y no dejar nada para después. Se adopta `lytang/MiniCheck-RoBERTa-Large` (MIT, revisión fijada) como segunda dependencia de ejecución (regla 9: propuesta en E01, confirmada por el usuario).

- Enrutado por afirmación: inglés solo si la afirmación no está en español y los fragmentos no están en español y alguno está en inglés. Cualquier duda va al modelo multilingüe, con su umbral 0,90 sin cambios.
- Detector sin dependencia nueva (palabras funcionales). Peor error de idioma 0,015 % (`eval/results/language-2026-12-05.md`).
- MiniCheck no contradice: en inglés no se emite `contradicted`. Un modelo NLI en inglés sí lo haría; se descarta por ahora porque no hay medida que lo justifique y el coste es un tercer modelo.
- Umbrales (T02, selección y confirmación, `test` solo informado): `supported` 0,9582 (FS 0,047 en `test`), `weak` 0,3076 (FS 0,24).
- Alternativas descartadas: subir el umbral del modelo actual (recall 0,11 con FS 0,05); un LLM como verificador (§3.41).
- Límite conocido: en AttributionBench/AttributedQA el FS es 0,37, y el recall en ExpertQA es 0,08. Son conjuntos de resúmenes y respuestas de LLM, no documentos de usuario.

### 3.47 Texto roto de PDF y hash del original (decisión del orquestador, 2026-12-05)

- El extractor de PDF quita controles C0/C1, no caracteres y U+FFFD, que las fuentes sin mapa de texto dejan en la salida. Si superan el 2 % del texto, `diagnostic` avisa. No se rechaza el documento: el resto del texto es válido.
- `content_sha256` se expone en `DocumentView`. Era el hash que ya se guardaba para detectar duplicados.

### 3.48 La puerta de inferencia pasa de 16 a 32 (decisión del orquestador, T07, 2026-12-05)

R09b con 50 usuarios y puerta 16: 2,7 % de 503, p95 552 ms. Misma prueba con puerta 32 (`eval/results/load-gate32-2026-12-05.json`): 0 respuestas 503, 0 errores, 0 fugas, p95 482 ms y 46,7 peticiones por segundo (antes 45,0). La puerta 16 rechazaba peticiones que la GPU habría atendido a tiempo; con 32 la cola sigue acotada (el peor caso es esperar unos 32 turnos de una búsqueda) y el exceso sigue recibiendo `503` con `Retry-After`.

Límite medido de una instancia (RTX 5080): sin saturar hasta 25 usuarios (p95 158 ms); con 50 usuarios, p95 de búsqueda 547 ms. Más capacidad exige más GPU o más instancias; el servicio hoy corre una sola instancia por cierre de escritura (candado de instancia).

### 3.49 Pre-registro del examen final U03 (decisión del orquestador, 2026-12-06)

El usuario ordenó el examen final cuando el ciclo T cerrase (2026-12-06). Se congela antes de abrir nada: el código (`eval/phase1/final_exam.py`), los conjuntos, los comandos y el criterio. Detalle en `TASKS.md` (U03).

- `test.csv` de InferES se descarga de Hugging Face en la revisión fijada y se comprueba por SHA-256 antes de leerlo. Su partición de test nunca se ha puntuado; el generador de casos de la fase F necesita el fichero, pero el resultado `nli-inferes-dev` solo usa la partición de desarrollo.
- `eval/eu_nli_test.yaml` ya se abrió el 2026-11-18 (umbrales 0,75/0,5/0,75, FS 2/45). El umbral 0,90 salió de 3.124 pares de práctica (§3.35), no de esas cifras. El examen actual es una segunda lectura y se informa aparte, no como independiente.
- Criterio de tres niveles (`PASS`, `COMPATIBLE`, `FAIL`). El criterio estricto antiguo (Wilson superior del FS <= 0,10) no se cumple ni en práctica con 120 negativas: se informa, pero no decide. Ensayo en dev con el mismo código: InferES FS 0,0625 y EU recall 0,473, es decir, `FAIL` o `COMPATIBLE` ya en datos vistos. El criterio de tres niveles se fijó después de ese ensayo y antes de abrir los sellados.
- Sin ajuste posterior: el resultado se publica tal cual. Un arreglo posterior invalida la independencia de estos sellados.

**Resultado (2026-12-06, commit `c557444`):** InferES test: FS 4/120 = 0,033, recall de apoyo 19/60 = 0,317 (Wilson 0,213 a 0,442), `FAIL` por el recall. EU test (segunda lectura): FS 1/45 = 0,022, recall 19/25 = 0,760, `PASS`. Se publican sin ajustar ningún umbral. `eval/results/final-exam-2026-12-06/resumen.md`.

### 3.50 Dos servicios en un repositorio: `core` y `answer` (decisión del usuario, 2026-12-07)

**Decidido (opción 1 de dos presentadas):** la fase 1 pasa a `services/core` y la fase 2 vive en `services/answer`. Cada servicio tiene su Dockerfile, su `pyproject.toml` y sus tests; el repositorio es un espacio de trabajo de `uv` con un solo `uv.lock`. `eval/`, `training/` y `deploy/` quedan en la raíz.

**Motivo:** el usuario quiere mejorar cada fase sin romper la otra. Con un solo servicio un fallo del LLM puede tumbar la búsqueda y el verificador, y cualquier cambio reconstruye todo. Con dos, `core` queda congelado, probado con Z01, y se versiona con etiqueta de imagen para volver atrás.

**Cómo se mantiene la separación:**
- `answer` solo usa el contrato público de `core` (`/v1/search`, `/v1/verify`). No toca PostgreSQL ni Qdrant. La API key del cliente viaja hasta `core`, que deriva el tenant (regla 4 intacta).
- Tests de imports en los dos sentidos: `answer` no importa `ragmur`; `core` no importa ningún SDK de LLM. La instalación de `answer` no trae torch.
- Un endpoint nuevo en `core` es un cambio de contrato y exige Z01.

**Descartado:**
- *Un solo servicio con carpetas separadas (opción 2).* Más simple, pero un fallo de la fase 2 puede tumbar la 1 y no hay vuelta atrás independiente.
- *LLM dentro de `core`.* Es lo que decía la regla 2 anterior; se sustituye porque rompe la independencia que busca el usuario.

**Límites aceptados:**
- Cada `/answer` cuesta como mínimo dos llamadas a `core` (búsqueda y verificación); con el router, más. El límite de 60 peticiones por minuto y clave de `core` se reparte entre ellas.
- La configuración del LLM es global y con lista permitida al empezar. La configuración por tenant exige un endpoint de identidad en `core` (cambio de contrato) y queda como tarea propia.
- La mudanza va en dos pasos para poder atribuir fallos: primero la estructura (W02), después el movimiento de `llm/` y `litellm` a `answer` (W05).

### 3.51 `answer` quita los marcadores `[n]` antes de verificar (decisión del orquestador, W06, 2026-12-07)

**Hallazgo:** el humo de `answer` contra el `core` real dio `weak` a una frase copiada tal cual del documento («El plazo de entrega estándar es de 48 horas [1].»). Con el verificador local, la misma frase puntúa apoyo 0,997 sin marcador y 0,826 con él, por debajo del umbral 0,90. `core` conserva la cita con su frase a propósito (§3.39), pero la deja dentro del texto que puntúa el NLI.

**Decidido:** `answer` manda a `/v1/verify` el texto sin marcadores (`strip_citations`). El usuario recibe la respuesta con sus citas. Si el texto queda vacío, no se verifica.

**Motivo:** el arreglo vive en la fase 2 y no toca la fase 1, que está cerrada y medida. No hay cambio de contrato.

**Descartado:** quitar los marcadores dentro de `core`. Beneficiaría a todo cliente de `/v1/verify`, pero cambia la fase 1 después del examen final y exige Z01 completo y una medida con respuestas reales.

**Límite aceptado:** un cliente que llame a `/v1/verify` con marcadores pegados verá veredictos más débiles. Queda anotado en `ARCHITECTURE.md`. Si el usuario quiere el arreglo en `core`, es una tarea propia.

### 3.52 El verificador en español se queda como está (resultado de P3 y P4, 2026-12-07)

**Resultado:** el ajuste fino con 1.571 pares de InferES subió el recall de apoyo en confirmación de 54,1 % a 63,0 % con el mismo falso apoyo (4,94 %). En EU dev, que son fragmentos de documentos reales, el falso apoyo del candidato fue 9,43 % (Wilson 5,80 % a 14,98 %), frente a 4,40 % del modelo actual. El máximo del plan es 5 %.

**Decidido:** el candidato se descarta y el modelo actual se queda, como fija `training/PLAN.md` al fallar la puerta. El examen nuevo (temas 6 y 10 de `train.csv`) no se abre y sigue sin usar. El límite documentado en U03 (recall 0,317 en frases cortas en español, FS 0,033) vale para este modelo.

**Causa probable, sin comprobar:** el entrenamiento tenía solo un 7 % de pares neutrales (108 de 1.571), así que el modelo pudo aprender a dar por apoyadas afirmaciones que el documento no dice.

**Opción que decide el usuario:** repetir el entrenamiento ponderando la clase neutral (el remedio anotado en P2). Cuesta menos de una hora. Sería la segunda mirada a EU dev como puerta, así que su resultado pesa menos y habría que declararlo; el examen nuevo seguiría siendo independiente.


**Segundo intento, hecho el 2026-12-07 por orden del usuario:** con la clase neutral ponderada, el recall en confirmación sube a 64,25 %, pero el falso apoyo en EU dev llega a 13,21 % (20 de 80 afirmaciones neutrales aceptadas, frente a 7 del modelo actual). Se descarta. La causa propuesta arriba no basta para explicarlo. El ajuste fino con InferES queda cerrado: para mejorar el verificador haría falta otro tipo de datos, con fragmentos largos como los reales. Informe en `eval/results/w-2026-12-07/p3b-training.md`.

### 3.53 Muse Spark 1.3 Contributor como LLM de `answer`: solo para pruebas (2026-12-07)

**Orden del usuario:** conectar `opencode-go/muse-spark-1.3-contributor` a `answer`.

**Configuración:** `openai/muse-spark-1.3-contributor`, `https://opencode.ai/inference/go/openai/v1`, cabecera `x-opencode-session` y `User-Agent` propio. La documentación recomienda la API *responses*; usamos *chat completions*, que OpenCode traduce. No hace falta código nuevo en `answer`: `deploy/connect_llm.py` escribe los ajustes en `.env.answer`.

**Límite de privacidad:** el modelo no tiene retención cero y Meta puede entrenar con preguntas y respuestas. `answer` envía fragmentos de documentos, así que con este modelo solo se usan documentos de prueba o públicos. Nunca documentos de un cliente. Tampoco ningún conjunto de evaluación (EU dev y test, InferES, sellados): quedaría dentro de un modelo futuro.

**Límite de uso:** OpenCode Go está pensado para agentes de programación y vigila el tráfico. Un servicio RAG no es ese tráfico. Sirve para humo puntual, como ya fijaba la decisión de `litellm`, y no como proveedor estable del producto. El cupo se comparte con los agentes del usuario.

**Requisitos que solo cumple el usuario:** una clave de API de Go y activar "Allow paid endpoints that train on request data" en la consola.

### 3.54 Comparación de modelos para `answer`: medida, sin adoptar (2026-12-07)

**Orden del usuario:** comparar las opciones y decidir después. Informe: `eval/results/answer-compare-2026-12-07.md`.

**Resultado:** los tres modelos locales caben junto a `core` y ninguno queda por detrás de `gemini-2.5-flash` de forma clara en esta prueba. En acierto los intervalos se solapan. `qwen3.5:9b` es el que más se abstiene cuando falta la respuesta, y también cuando no falta. `qwen3.5:4b` es el que menos memoria usa.

**Recomendado, pendiente del usuario:** `ollama_chat/qwen3.5:4b` con `LLM_THINK=false`, porque deja más memoria libre para `core` y no se abstuvo nunca teniendo la respuesta. El coste es que contesta en cerca de 1 de cada 5 casos sin respuesta, y el verificador no lo detecta si la frase está en el documento. Si pesa más no contestar de más, la opción es `qwen3.5:9b`.

**Para conectarlo falta:** reconstruir la imagen de `answer` (la desplegada no conoce `LLM_THINK` y lo ignoraría en silencio), un Ollama permanente con los ajustes medidos y alcanzable desde la red de Compose, comprobar que el ajuste llega y el humo.

**Se añadió** `LLM_THINK` a `answer`: los modelos locales que razonan necesitan apagarlo.

### 3.55 `answer` usa `qwen3.5:4b` en local (decisión del usuario, 2026-12-07)

**Decisión:** conectar `ollama_chat/qwen3.5:4b` con `LLM_THINK=false` y `LLM_MAX_TOKENS=1024`. Sigue en pie el coste anotado en §3.54: contesta en cerca de 1 de cada 5 casos sin respuesta.

**Cómo:** overlay `docker-compose.llm.yml` con Ollama sin puertos publicados y los ajustes medidos (contexto 8.192, una petición a la vez). En Skynet reutiliza el volumen de la medición, así los pesos son los mismos.

**Comprobado en Skynet:** el modelo va entero en la GPU; el razonamiento está apagado (8 tokens en la llamada de prueba); el humo de punta a punta pasa con la respuesta citada y apoyada según `core`.

**Medido al conectar, con un videojuego usando la misma GPU:** la primera carga tardó 59 s y la siguiente 3,5 s. Por eso `LLM_TIMEOUT_SECONDS=120`. Memoria: 11,1 GB sin el modelo cargado y 14,9 con él, de 16,3.

**Límite:** la GPU de Skynet se comparte con el uso diario del PC. Para jugar se para el proyecto; `ollama-general` con `gpt-oss:20b` no cabe a la vez que Ragmur.

### 3.56 La segunda opinión con `qwen3.5:4b` no pasa (2026-12-07)

**Medido:** con reglas fijadas antes (`eval/results/second-opinion-2026-12-07.md`), sumar el apoyo de `4b` al del verificador sube el recall de confirmación de 49,7 % a 79,9 %, pero el falso apoyo pasa de 4,6 % a 9,6 %. El máximo era 5 %.

**Decidido:** no se adopta nada. `/v1/verify` y `answer` no cambian.

**Referencia con las filas antiguas:** `gemma4:12b` como segunda opinión tampoco pasa (falso apoyo 6,7 % y 6,9 %). Solo cumpliría si sustituyera al verificador. Eso es otro diseño, no estaba fijado antes y la fase 1 no admite un LLM (§3.41).


### 3.57 Datos no comerciales para el verificador en español (decisión del usuario, 2026-12-08)

El usuario declara que Ragmur es un desarrollo personal y no comercial, y ordena usar SEAHORSE, MEMERAG y los demás conjuntos encontrados.

- Sustituye la regla de licencias de `training/PLAN.md` (solo CC BY). Un modelo entrenado con estos datos es **de uso no comercial**: si el proyecto cambia de fin, hay que volver al modelo base `b5113eb`.
- Ni los datos ni los pesos entran en Git ni se publican: el repositorio es público.
- MEMERAG solo se usa como examen: sus autores piden no entrenar con él.
- RAGTruth-es sigue fuera: una IA recolocó sus etiquetas.
- Los temas 6 y 10 de InferES siguen sellados.
- El trabajo no pasa por los agentes de OpenCode: todos usan `muse-spark-1.3-contributor`, que entrena con lo que lee. La crítica del plan la hace el revisor `advisor` de la sesión.

### 3.58 Ciclo X sin adopción, y un riesgo de la fase 2 (2026-12-08)

**Riesgo.** En respuestas en español escritas por una IA (MEMERAG-es, 555 frases juzgadas por expertos), el verificador actual da por apoyadas el 39,5 % de las frases que no lo están. `answer` confía en `/verify`: hoy su marca `supported` no garantiza respaldo. Las prácticas anteriores (2 a 5 %) no medían este caso. En inglés, MiniCheck da 19,0 % en el mismo examen.

**Ciclo X.** Reentrenar con SEAHORSE baja ese 39,5 % a 30,3 %, sin subir el recall y marcando más frases ciertas como contradichas. No pasa la regla preinscrita y no se adopta. Detalle en `eval/results/x-2026-12-08/x04-exam.md`.

Alternativas para un ciclo nuevo, sin decidir:

- Corregir la pérdida para no inflar la contradicción y añadir fragmentos de relleno a la práctica. Necesita un examen nuevo; el único limpio y sin leer es SEAHORSE-es `test`, que mide resúmenes y no respuestas de RAG.
- Revisar cómo `/verify` combina varias fuentes: hoy la contradicción de una sola puede anular el apoyo de otra.

### 3.59 Ciclo Y: RAGTruth `train` entra en el entrenamiento

**Decidido (2026-12-08):** la segunda ronda del verificador entrena también con RAGTruth `train` en inglés (`training/PLAN.md`, «Ciclo Y»).

**Motivo:** son respuestas de una IA sobre documentos, con errores marcados por personas y separados en «contradice» e «inventado». Es la forma de dato más parecida al producto y la que SEAHORSE no tiene.

**Efecto en cifras ya publicadas:** la mitad `dev` de LLM-AggreFact/RAGTruth sale de RAGTruth `train`. Para el modelo reentrenado, la cifra conjunta de `nli-ext-2026-12-04` (31.711 filas) deja de ser limpia; solo vale la mitad `test` (16.371), que sale de RAGTruth `test`. El verificador en inglés (MiniCheck) no cambia.

**Licencia:** RAGTruth es MIT, pero sus textos de origen (MS MARCO, noticias) tienen condiciones propias. Se usan solo por el carácter no comercial de §3.57 y no entran en Git.

### 3.60 Ciclo Y: no se adopta y el examen queda sin leer

**Decidido (2026-12-08):** el finalista del ciclo Y no se adopta y SEAHORSE-es `test` no se lee.

**Motivo:** la regla del umbral (el más estricto de tres conjuntos de práctica) hacía imposible la condición de recall del examen. La práctica lo predecía con claridad. Leerlo habría gastado el último examen limpio para un suspenso seguro.

**Lo que se sabe (informativo):** en MEMERAG-es el falso apoyo baja de 39,5 % a 27,0 % con casi el mismo recall (53,2 % → 52,7 %) y las mismas verdades contradichas. En la práctica de resúmenes, en cambio, el recall cae de 40,2 % a 17,7 % con ese umbral (y el falso apoyo, de 33,8 % a 5,2 %). Sigue siendo el riesgo de §3.58: más de una de cada cuatro frases sin respaldo se da por buena.

**Queda en manos del usuario:** quedarse con el modelo actual; adoptar el nuevo como decisión propia, sabiendo que no pasó la regla; o abrir un ciclo Z que arregle antes el umbral. La regla R1 de `/verify` (§3.36) es otra decisión aparte.

### 3.61 D3 del ciclo M: si gana B1, el español deja de emitir `contradicted`

**Decidido (2026-12-10, antes de leer ningún examen de M06):** el sistema que se examina en español es B1 época 1 solo, con dos veredictos («apoyada» o «no apoyada»). No se mantiene mDeBERTa cargado para marcar contradicciones. Es la misma salida que ya da el inglés con MiniCheck.

**Motivo, con cifras de práctica (`eval/results/m-2026-12-10/`):**

| Sistema | Resúmenes: marcas `contradicted` / sobre frases verdaderas | Frases: contradicciones reales detectadas / verdades marcadas |
|---|---|---|
| Actual (mDeBERTa, `d7`) | 421 / 232 (55 % de error) | 488 de 772 / 86 |
| B1 decide y mDeBERTa marca entre lo rechazado | 381 / 199 (52 % de error) | 479 de 772 / 53 |

- En textos largos, la marca `contradicted` se equivoca más veces de las que acierta, con o sin B1. Solo sirve en frases cortas.
- Los dos modelos juntos suman una latencia de unas 3,5 veces la actual. La regla de coste preinscrita en M02 fija el límite en 3 veces.
- Con un solo modelo, la condición 4 de adopción (verdades marcadas como contradichas) se cumple sin esfuerzo: no hay marcas.

**Coste:** se pierde la señal de contradicción en español, que acierta el 62 % de las contradicciones de frases sueltas. Esto contradice el motivo de `ARCHITECTURE.md` («colapsarlos tiraría la señal más valiosa»). Las cifras de práctica muestran que esa señal no es fiable en resúmenes.

**Queda en manos del usuario (M07):** es un cambio visible del contrato de `/verify`. El campo `contradicted` sigue en el esquema, pero el español deja de emitirlo. No se integra ni se despliega sin su visto bueno. Licencia: `bge-m3-zeroshot-v2.0` es MIT, pero su autor lo entrenó con datos de licencias mezcladas (la variante `-c` solo usa datos comerciales). El usuario debe aceptarlo también en M07.

### 3.62 Ciclo M, examen: el español pasa con B1 y el inglés se queda como está

**Resultado (2026-12-10, una lectura, `eval/results/m-2026-12-10/m06-exam.md`):**

- Español: B1 época 1 (bge-m3-zeroshot ajustado, umbral 0,80116, dos veredictos) cumple las cinco condiciones de M02. El falso apoyo en resúmenes baja del 35,4 % al 7,1 %. La PE media sube de 60,5 a 65,5 ([+3,5, +6,5]).
- Inglés: MiniCheck con fragmentos unidos no pasa. En MEMERAG-en el falso apoyo sube del 19 % al 46 %. Se queda MiniCheck 0,9582.

**Pendiente del usuario (M07):** adoptar B1 en español cambia el modelo, el umbral y el contrato (§3.61: sin `contradicted` en español). También hay que aceptar la licencia de los datos de bge-m3. Nada se integra ni se despliega sin su visto bueno.

**Límite conocido:** el recall de resúmenes del español queda en 25 %. Tres de cada cuatro frases verdaderas de un resumen no se confirman. La meta de 40 % de `TASKS.md` M.2 no se cumple con ningún modelo probado.

### 3.63 El usuario adopta B1 en español (2026-12-10)

**Decidido por el usuario (2026-12-10, «Si» a las cuatro preguntas de M07):**

1. El verificador en español pasa a B1 época 1, con umbral de apoyo 0,80116.
2. El español deja de emitir `contradicted` (§3.61).
3. Se acepta la licencia de `bge-m3-zeroshot-v2.0` (MIT, datos de entrenamiento con licencias mezcladas).
4. Se suben a GitHub los commits del ciclo M.

**Sigue pendiente:** el despliegue en Skynet necesita otro visto bueno, después de Z01.

### 3.64 B1 se carga desde una carpeta con huella, y su franja `weak`

**Decidido (2026-12-10; carpeta local elegida por el usuario frente a publicar en Hugging Face):**

- `NLI_MODEL` admite una carpeta del disco si empieza por `/`, `./` o `../`. Ningún nombre de Hugging Face empieza así, de modo que una carpeta que falta nunca se convierte en una descarga.
- Con una carpeta, `NLI_REVISION` es la huella SHA-256 de `model.safetensors`. El servicio la comprueba al arrancar y falla si no coincide. El tokenizador sale de la misma carpeta, sin red.
- La imagen fija `NLI_MODEL=/app/models/verifiers/es-b1-epoch1`, dentro del volumen de modelos. El despliegue copia ahí los pesos. Copia de seguridad: el portátil (`~/.local/share/ragmur/models/verifier-b1-epoch1`).
- Umbral `weak`: 0,52055. Es el más bajo con FS <= 25 % en los dos conjuntos de práctica del español, la misma regla que fijó `weak` en inglés (T02). Redondeado hacia arriba, así que no sube el FS.
- Umbral de apoyo: 0,80116, el de la práctica redondeado hacia arriba. Reproduce exactamente todas las cifras de práctica y examen.

**Descartado:** publicar B1 en Hugging Face. Sería una publicación pública e irreversible de pesos entrenados con SEAHORSE e InferES.

### 3.65 Z01 con B1: qué se recalibra y qué cifras no valen como nota

**Decidido (2026-12-10):**

- La etapa `nli` guarda una foto de los veredictos del modelo por defecto (celdas ±5). Con B1 la foto cambia por construcción. Se fija la nueva, medida en Skynet `20261210T171413-d89dbb63`. La columna `contradicted` vale 0.
- Las cifras de calidad de esa etapa (FS 3,9 %, recall 76 %) **no son una nota de B1**: sus pares son los temas 1 a 5 de InferES, y B1 se entrenó con parte de ellos. La nota de B1 es el examen M06 (§3.62).
- `nli_ext` exigía umbral 0,90 para no publicar cifras con un umbral sin medir. Ahora exige el umbral por defecto del servicio, que está medido (§3.64).
- El registro de candidatos llama `base` a B1; el modelo anterior queda como `mdeberta`.
- Las etapas de Skynet suben B1 a un volumen propio de cada ejecución (`eval/phase1/weights.py`), de solo lectura. El volumen de `ragmur_deploy` no se toca hasta desplegar.
- `verify_e2e` construye sus casos con los mismos temas 1 a 5 de InferES. Su mejora con B1 (FS del 4,9 % al 1,6 %, recall del 49 % al 76 %) tampoco es una nota de B1: solo prueba que la cadena completa funciona. El recall de `contradicted` pasa a 0 por diseño (§3.61).
- Z01 en verde: 15 de 16 etapas en `20261210T193507-9c9d3203` (commit 39a82d9). `search_unidoc` falló porque la caché de PDF ya existía; se borró y pasó en `20261211T020519-f0c9331b` (commit fd835de), con rerank página hit@5 75,2 % y 0 fugas.

### 3.66 Despliegue de B1 en Skynet (2026-12-11)

**Hecho con el visto bueno del usuario («adelante», 2026-12-11):**

- Antes de tocar nada: imágenes `ragmur_deploy-api:pre-m07` y `ragmur_deploy-answer:pre-m07`, y copia del código anterior en `C:\Users\Timur\ragmur-deploy-20261207-pre-m07.tar` (sin `.env`).
- La carpeta de despliegue recibe el código del commit 3e616c8 (`git archive`); `.env` y `.env.answer` no cambian y no fijan modelo ni umbrales.
- B1 se copia a `ragmur_deploy_model_data` en `verifiers/es-b1-epoch1`. La huella SHA-256 se comprueba como usuario del servicio.
- Docker Desktop no lee sus credenciales por SSH. La construcción corre como tarea programada de un solo uso en la sesión abierta de Skynet, y la tarea se borra al terminar.
- Prueba rápida con clave temporal (ya revocada): documento indexado, búsqueda con un resultado, «El hotel tiene piscina» `supported` 0,991 y «El hotel está en Barcelona» `unsupported` 0,003, sin `contradicted`. El documento se borró. Queda un tenant vacío `m07-check`, porque borrar un tenant exige parar la API.

### 3.67 Precisión del verificador fijada por configuración (ciclo Q, 2026-12-12)

**Decidido:** `NLI_DTYPE` fija la precisión del verificador multilingüe: `float32` por defecto, `float16` solo con CUDA. Las puntuaciones pasan a `float32` antes del softmax.

**Consecuencia:** B1 no cambia (su `config.json` ya dice `float32`). mDeBERTa (`b5113eb`) declara `float16` y hasta ahora cargaba así, también en CPU: sus cifras antiguas (umbral 0,90, R07, R08) son de `float16`. Desde Q02 carga en `float32`. Para reproducir aquellas cifras exactas hace falta `NLI_DTYPE=float16` en CUDA. En Q06 mDeBERTa solo da contexto y se marca como `float32`.

**Descartado:** dejar que el `config.json` decida la precisión. Ese fichero no entra en la huella SHA-256 y permitía `float16` en CPU.

### 3.68 B1 en `float16` en el despliegue con GPU (ciclo Q, 2026-12-12)

**Decidido (visto bueno del usuario, 2026-12-12):**

- `docker-compose.cuda.yml` fija `NLI_DTYPE=float16`. El valor por defecto del código sigue en `float32`, porque `float16` falla al arrancar sin CUDA.
- Motivo: la regla preinscrita de Q03 se cumple en los cinco conjuntos de práctica. Mismos falsos apoyos, entre 99,8 % y 100 % de veredictos iguales, p99 de |Δ| ≤ 0,003 y p95 entre un 50 % y un 63 % más bajo (`eval/results/q-2026-12-12/q04-practica.md`).
- El examen Q06 lo confirma solo como información: entre 99,9 % y 100 % de veredictos iguales, y las mismas cifras.
- Z01 mide lo desplegado: el servicio completo y la etapa `nli` sin candidato llevan `NLI_DTYPE=float16` (`eval/phase1/weights.DEPLOY_NLI_DTYPE`). Los candidatos se siguen midiendo en `float32`.
- Umbrales sin cambios: 0,80116 y `weak` 0,52055.

**Descartado:** cambiar el valor por defecto del código a `float16`. Rompería el arranque en CPU (portátil, tests e imagen sin CUDA).

**Despliegue (2026-12-13):**

- Z01 en verde sobre 36ac845: 16 de 17 etapas en `20261212T234629-885559f0` y `search_unidoc` en `20261213T063422-66cb9927`. `search_unidoc` falló antes por una muestra de PDF a medias; se borró y pasó.
- Durante Z01 se paró `ragmur_deploy-api-1` (y `answer`) con `docker stop`: el servicio desplegado y el de prueba no caben juntos en la GPU.
- Antes de construir: imágenes `ragmur_deploy-api:pre-q07` y `ragmur_deploy-answer:pre-q07`, y copia del código en `C:\Users\Timur\ragmur-deploy-20261207-pre-q07.tar` (sin `.env`).
- Construcción con tarea programada de un solo uso, como en §3.66. El registro de arranque dice `nli_dtype: float16`.
- Prueba rápida con clave temporal (revocada): «El hotel tiene piscina» `supported` 0,994; «El hotel está en Barcelona» `unsupported` 0,004. El documento se borró.

### 3.69 El falso apoyo en respuestas de IA queda como límite conocido de la fase 1 (decisión del usuario, 2026-12-13)

**Decidido:** antes de cerrar la fase 1 se ataca solo el punto débil de las frases neutrales (ciclo L, doble llave con mDeBERTa). El falso apoyo del 36,8 % en MEMERAG-es (respuestas de IA) queda documentado como límite (`ARCHITECTURE.md`, «Verificación por NLI», limitación 6).

**Motivo:** no hay examen limpio en español para ese caso. MEMERAG-es ya se usó como veto en M y como práctica en Q. PsiloQA, la traducción de RAGTruth de LettuceDetect y MultiWikiQHalluA tienen etiquetas puestas por una IA (regla 2 y §3.57). Mu-SHROOM parece no traer documento fuente (sin confirmar en sus ficheros). El usuario no marcará frases a mano para crear uno.

**Opciones medidas en la búsqueda del 2026-12-13 y descartadas:** HHEM-2.1-open (solo inglés; la versión multilingüe es de pago), Bespoke-MiniCheck-7B (inglés y LLM), Granite Guardian (LLM), comprobar que la cifra aparece en el texto (los fallos de cifras ya la tienen en el fragmento) y ponderar la clase neutral (empeoró en §3.52). Quedan para el futuro: un detector de alucinaciones en español (LettuceDetect EuroBERT; los mmBERT de Alexandra Institute, con español y licencia sin confirmar) y un verificador LLM en `answer` (tarea 2.3), los dos con un examen propio.

**Consecuencia:** en `/v1/answer`, `supported` es una señal y no una garantía.

### 3.70 Cierre de la mejora de la fase 1 (decisión del usuario, 2026-12-13)

**Decidido:** la mejora de la fase 1, abierta el 2026-12-07, queda cerrada. El verificador en español es B1 en `float16` (§3.63 y §3.68). La fase 2 sigue en `services/answer`.

**Límites documentados** (`ARCHITECTURE.md`, «Verificación por NLI»):

- Frases neutrales: B1 da por apoyadas un 13 % (esXNLI A). La doble llave con mDeBERTa no lo arregla (ciclo L, `eval/results/l-2026-12-13/l06-informe.md`).
- Respuestas de IA: un 37 % de falso apoyo en MEMERAG-es (§3.69).

**Para el futuro:** la mitad B de esXNLI y el cuarto cubo de Wikipedia siguen sellados y sin leer. Un detector de alucinaciones en español (opción B del ciclo L) es el siguiente candidato si se reabre. Antes de un Z01 lanzado desde WSL hay que copiar allí sus datos (~30 GB) y probar una etapa.

### 3.71 El verificador LLM sí tiene examen en español: la mitad B de MEMERAG-es (decisión del usuario, 2026-12-15)

**Decidido:** para la tarea 2.3, MEMERAG-es se parte en dos mitades por `query_id`. La mitad A es práctica y elige modelo. La mitad B se lee una sola vez.

**Corrige §3.69 solo en parte:** MEMERAG-es sigue sin servir de examen para el NLI, porque fue veto en M y práctica en Q. Ningún LLM lo ha puntuado en este proyecto.

**Límites:** las cifras de B1 en MEMERAG-es ya se conocen, así que el lado NLI de la comparación no es ciego. Los LLM pudieron ver MEMERAG en su entrenamiento. Cada mitad tiene unas 92 frases sin respaldo: el intervalo de Wilson al 95 % mide unos ±10 puntos.

**Datos por proveedor:** MEMERAG solo va a proveedores cuya política diga que no entrenan con lo que reciben por la API. Los niveles gratuitos que entrenan solo reciben datos sintéticos o del propio repositorio. La verificación de cada política está en `TASKS.md` (ciclo H).

**Dónde corre:** desde cyberdyne contra proveedores remotos gratuitos o baratos. La GPU de Skynet queda libre.

### 3.72 El verificador LLM local no sustituye a B1: inutilidad en la práctica (2026-12-15)

**Medido** en la mitad A de MEMERAG-es (291 frases, 93 sin respaldo), con las reglas de `training/PLAN.md`, «Ciclo H», fijadas en `abf0a84`. FS es el falso apoyo: frases sin respaldo que el verificador da por apoyadas.

| Verificador | FS | Recall | Probabilidad de aprobar el examen |
|---|---:|---:|---:|
| B1 (hoy) | 31,2 % | 70,2 % | — |
| `qwen3.5:4b` | 44,1 % | 79,8 % | 0 % |
| `qwen3.5:9b` | 49,5 % | 83,3 % | 0 % |
| `gemma4:e4b` | 57,0 % | 88,9 % | 0 % |
| B1 y `qwen3.5:4b` | 21,5 % | 64,1 % | 2 % |
| B1 y `qwen3.5:9b` | 24,7 % | 65,7 % | 7 % |
| B1 y `gemma4:e4b` | 22,6 % | 68,2 % | 65 % |

**Decidido:** inutilidad. Nadie llega al 80 %. El modo `verifier=llm` queda construido y no se adopta. La mitad B de MEMERAG-es **no se ha leído** y sigue sellada. No se cambia el prompt ni ningún umbral después de ver estas cifras.

**Referencias remotas** (mitad A, solo informativas, nunca elegibles por D7):

| Modelo | FS | Recall | Valor p frente a B1 |
|---|---:|---:|---:|
| `qwen3.8-flash` (OpenCode Go) | 19,4 % | 69,7 % | 0,013 |
| `deepseek-v4.1-flash` (OpenCode Go) | 19,4 % | 69,7 % | 0,021 |
| `glm-5.3-flash` (OpenCode Go) | 34,4 % | 81,8 % | 0,76 |
| `gpt-oss-120b` (Groq) | incompleto: 104 de 291 frases por cuota | | |
| `qwen3.8-27b` (Groq) | sin puntuar: la cuota diaria no llegó | | |
| `gemini-3.8-flash` | incompleto: 12 de 291 frases (86 s por llamada) | | |

Los dos primeros bajan el falso apoyo 12 puntos con una baja de 0,5 puntos de recall frente a B1. Son cifras de práctica, sin examen, con latencia de 15 a 45 s en el percentil 95 por la red, y esos modelos pudieron ver MEMERAG al entrenar. La mitad B sigue sellada: si el usuario cambia D7, un examen limpio de uno de ellos sigue siendo posible, con reglas fijadas antes.

**Qué se aprende:** con este prompt, los modelos pequeños solos son más indulgentes que B1. «B1 y `gemma4:e4b`» baja el falso apoyo unos 9 puntos, pero estos datos no bastan para darlo por probado. Es la hipótesis de partida de un ciclo futuro, no un resultado.

**Acuerdo (tarea 2.5).** En la mitad A, B1 y `qwen3.5:4b` tienen un kappa de 0,47. En respuestas reales del golden set (27 preguntas, 3 abstenciones, 25 frases) coinciden en 23 (92 %). El kappa de ese conjunto es cercano a 0 porque casi todas las frases salen apoyadas, así que no informa. Coincidir no significa acertar: esas respuestas no tienen etiquetas humanas.

**D7 (decidida bajo delegación del usuario, 2026-12-15):** ningún verificador remoto entra en producción, porque los fragmentos de los documentos saldrían de sus máquinas. El usuario puede cambiarlo.

### 3.73 El router de reescritura no se construye: no alcanza su techo mínimo (2026-12-16)

**Pregunta:** si reescribir la consulta con el LLM local y fusionar resultados recupera documentos que la búsqueda híbrida no trae (roadmap 2.2). Plan y puertas fijados antes de medir en `TASKS.md`, «Ciclo J» (`6a193be`).

**Medido** en P1 de MessIRve-es: 750 consultas de `train`, una por artículo, sobre un índice enriquecido de 300.000 párrafos (128.568 de los artículos de oro de las tres particiones y 171.432 distractores), RTX 5080. Acierto: algún fragmento de los 5 primeros es del artículo de oro.

| Sistema | Rescata | Rompe | Ganancia neta | Párrafo hit@5 | Techo con disparo perfecto |
|---|---:|---:|---:|---:|---:|
| `qwen3.5:4b`, V1 (RRF) | 16 | 12 | +0,53 | −0,53 | +2,13 |
| `qwen3.5:4b`, V2 (original con peso 2) | 14 | 8 | +0,80 | −0,27 | +1,87 |
| `qwen3.5:4b`, V3 (3 primeros fijos) | 15 | 7 | +1,07 | +0,93 | +2,00 |
| `qwen3.5:9b`, V1 | 16 | 10 | +0,80 | +2,40 | +2,13 |
| `qwen3.5:9b`, V2 | 15 | 6 | +1,20 | +2,00 | +2,00 |
| `qwen3.5:9b`, V3 | 15 | 5 | +1,33 | +3,07 | +2,00 |
| Control sin LLM: 100 candidatos | 7 | 3 | +0,53 | +2,00 | — |

Ganancias en puntos porcentuales. Sistema actual: artículo hit@5 93,9 % (IC de Wilson al 95 %: 91,9-95,4), párrafo hit@5 80,4 %. De sus 46 fallos, 22 no tienen el artículo entre los 30 candidatos y 24 sí. Coste añadido p50: unos 0,9 s con el 4b y 1,1 s con el 9b (LLM más tres búsquedas en serie), frente a 0,21 s de la búsqueda actual. 0 puntos ajenos en las sondas de tenant y de `owner_id`.

**Decidido:** inutilidad en la puerta 2, que exigía un techo de +3 puntos. No se calibra el disparador, no se lee P2 ni el examen y no se construye `/v1/query`. El código del experimento queda en `eval/phase1/router_*.py`; `answer` no cambia.

**Lo que no se hizo a propósito:** cambiar la métrica principal a párrafo después de ver el +3,07, probar otro prompt después de medir P1 o bajar la puerta.

**Registro:** prompt `a22b55885646`, modelos Ollama `qwen3.5:4b` `d8b0f5e9760c` y `qwen3.5:9b` `56671c2ab938`, medición sobre `afb614c`, particiones y huellas en `eval/external/messirve_split.json`. El prompt se eligió entre dos versiones sobre 100 consultas de P1 que incluían los 46 fallos, lo que sesga el techo a favor del router.

**Criterio de 2.5.** El golden set propio está saturado (recall@10 1,0), así que un «subconjunto difícil» sacado de él estaría vacío. Una comparación futura de búsqueda debe usar MessIRve-es y dejar el golden set como prueba de no regresión.

**Hipótesis para un ciclo futuro, no resultados:** (1) preinscribir párrafo hit@5 como métrica principal de la reescritura y confirmarla en P2, que no se ha tocado; (2) medir si el redactor contesta mejor con 10 fragmentos que con 5: la búsqueda actual sube con 10 a 96,4 % de artículo y 86,4 % de párrafo en P1, sin LLM. `answer_top_k` no se cambia sin medir la respuesta. La (2) se midió después y no se cumple: §3.74.

### 3.74 `answer_top_k` se queda en 5: con 10 fragmentos el redactor no contesta mejor (2026-12-16)

**Pregunta:** la hipótesis (2) de §3.73. Puerta fijada antes de medir en `eval/results/k-2026-12-16/plan.md`: +2 puntos de acierto con p < 0,05, como mucho +3 puntos de respuestas inventadas y como mucho +1 s de mediana.

**Medido** con las 1.907 preguntas puntuables de SQAC `test` sobre un índice de sus 6.235 párrafos más 300.000 de Wikipedia, `qwen3.5:4b`, RTX 5080. Los dos brazos son el principio de la misma lista de resultados.

| | 5 fragmentos | 10 fragmentos |
|---|---:|---:|
| El fragmento con la respuesta llega al redactor | 77,0 % | 79,4 % |
| Acierto (la respuesta humana aparece) | 62,0 % | 61,4 % |
| Abstención con resultados | 6,7 % | 7,8 % |
| Abstención sin la respuesta (600 casos) | 44,2 % | 44,7 % |
| Redacción p50 / p95 | 0,50 s / 1,40 s | 0,62 s / 2,29 s |

84 aciertos ganados y 97 perdidos, McNemar exacto p = 0,37. Falla la puerta 1; pasan la 2 y la 3.

**Decidido:** no se cambia `answer_top_k`. Los puestos 6 a 10 rescatan 11 aciertos netos de 45 posibles y el texto adicional cuesta 20 cuando la respuesta ya estaba entre los 5.

**Alcance:** un examen, un modelo, sin medir la verificación posterior.

**Hipótesis para un ciclo futuro, no resultado:** cuando la respuesta no está, el redactor contesta a veces sobre una entidad parecida a la preguntada. Visto leyendo 25 respuestas, sin medir su frecuencia. NoMIRACL-es (etiquetas humanas, Apache 2.0) permite medirlo.

**Aislamiento:** las 1.907 búsquedas, de 30 candidatos cada una, se paran ante cualquier fragmento de otro tenant o de otro `owner_id`. Devolvieron 0.

**Registro:** generación sobre `b2a0cda`, Ollama 0.40.14 con contexto 8.192, `qwen3.5:4b` `d8b0f5e9760c`, `SYSTEM_PROMPT` sha256 `d3635bde23f0`, resumen en `eval/results/k-2026-12-16/summary.json`. SHA-256 de SQAC: `train` `1d5c76176646`, `dev` `ec748f222626`, `test` `af84d20d4afe`. SHA-256 de lo descargado y aún sin usar: MLQA es-es `dev` `e9f057ed81a6`, `test` `81a96296379f`; NoMIRACL-es `corpus` `909e67cb0ef2`, `topics/test.relevant` `cc947552267e`, `topics/test.non_relevant` `3f005be7e1d9`, `qrels/test.relevant` `4f83041ff6a3`, `qrels/test.non_relevant` `e6b4e588ca1c`.

### 3.75 El redactor contesta sin tener la respuesta y ningún arreglo barato pasa (2026-12-16)

**Pregunta:** con qué frecuencia contesta `answer` cuando ningún fragmento contiene la respuesta, y con qué veredicto sale. `/v1/verify` recibe respuesta y fragmentos, no la pregunta. Plan y puertas fijados antes de medir en `eval/results/u-2026-12-16/plan.md`.

**Medido** en NoMIRACL-es `dev` (pasajes juzgados por personas): troceador y reordenador reales eligen 5 fragmentos, `qwen3.5:4b` redacta con el prompt de producción y la función de la ruta `/v1/verify` califica con B1 en `float16`. De 245 preguntas sin respuesta contesta 87 (35,5 %, IC de Wilson al 95 %: 29,8-41,7), y 47 de esas 87 (54 %) salen con todas sus frases `supported`. En las 568 contestadas de 639 con respuesta, ese veredicto es del 60 %. El 35,5 % incluye respuestas que dicen con palabras que el dato no está: 15 de 45 leídas.

| Candidato | Contesta sin respuesta | Contesta citando un relevante | SQAC, acierto | Veredicto |
|---|---:|---:|---:|---|
| Producción | 35,5 % | 83,9 % | 62,0 % | — |
| Prompt v1 | 22,0 % | 76,1 % | no medido | falla puerta 2 |
| Prompt v2 | 24,9 % | 75,7 % | no medido | falla puerta 2 |
| Prompt v3 | 31,8 % | 81,8 % | no medido | falla puerta 1 |
| Abstención si la mejor nota del reordenador < 0,75 | 23,3 % | 80,3 % | 55,2 % | falla puerta 3 |

El cuarto candidato se añadió después de ver los tres primeros, con el corte elegido en `dev` y congelado antes de correr SQAC. Silencia 131 de 1.183 respuestas correctas: el corte no se traslada entre corpus.

**Decidido:** `answer` no cambia. NoMIRACL-es `test` sigue sellado. No se prueba otro corte ni otro prompt sobre estos mismos datos en este ciclo. (Superado en §3.76.)

**Hipótesis para un ciclo futuro, sin empezar:** (1) usar la nota del reordenador para avisar en la respuesta en lugar de abstenerse; (2) pasar la pregunta a `/v1/verify`, que es un cambio de contrato (regla 10, repetir Z01).

**Registro:** línea base en `90021f6`, corte congelado en `52c45ac`, Ollama 0.40.14, `qwen3.5:4b` `d8b0f5e9760c`, prompts v1 `facec305287c`, v2 `971d2fdb66db`, v3 `91effdf61f63` (SHA-256). Resúmenes en `eval/results/u-2026-12-16/*.json`; huellas de NoMIRACL-es en §3.74.

### 3.76 `/v1/answer` avisa cuando la mejor nota del reordenador es baja (2026-12-17)

**Pregunta:** el corte de 0,75 de §3.75 no sirve para abstenerse. ¿Sirve para avisar sin tocar la respuesta?

**Cambio:** `answer` devuelve `weak_evidence`, `true` si ningún fragmento de la búsqueda llega a `ANSWER_WEAK_EVIDENCE_SCORE` (0,75). Solo toca `answer`: la nota ya estaba en el contrato público de `/v1/search`.

**Medido** en NoMIRACL-es `test`, abierto una vez, con puertas escritas antes en `eval/results/u-2026-12-16/plan.md` y el corte sin reajustar:

| Respuestas | Con aviso | IC de Wilson 95 % | Puerta | `dev` |
|---|---:|---:|---:|---:|
| A preguntas trampa (109) | 36,7 % | 28,2-46,1 | 25 % o más | 34,5 % |
| Buenas, citando un fragmento relevante (1.224) | 4,0 % | 3,0-5,3 | 7 % o menos | 4,3 % |

**Decidido:** el aviso queda activado por defecto. Desplegarlo es decisión del usuario.

**Límites:** deja pasar sin aviso dos de cada tres respuestas trampa. La falsa alarma depende del corpus: con el mismo corte, en SQAC saltaría en el 11 % de las respuestas correctas (131 de 1.183). No está medida con documentos reales de usuarios.

**Registro:** reordenador `BAAI/bge-reranker-v2-m3`, revisión `953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e`. El 0,75 es una salida cruda de ese modelo: si cambia el reordenador, hay que volver a medir el umbral. Código en `eec0cc0`, resúmenes en `eval/results/u-2026-12-16/{dev,test}-base-warning.json`. `test` de NoMIRACL-es ya no está sellado para este corte ni para la línea base.

### 3.77 No se entrena el reordenador: la búsqueda en español está cerca de su techo (2026-12-17)

**Pregunta:** si entrenar el reordenador con SQAC `train` puede mejorar la fase 1. Un reordenador solo ordena los 30 candidatos, así que su techo es hit@30 de la fusión menos hit@5 tras reordenar. Se calculó con resultados ya medidos, sin GPU.

| Examen | hit@5 tras reordenar | hit@30 antes de reordenar | Techo |
|---|---:|---:|---:|
| MIRACL-es `dev` (648) | 99,4 % | 99,9 % | 0,5 |
| PDF en español, BOE y RagQuAS (221) | 99,6 % | 100 % | 0,4 |
| MLDR-es `test` (200) | 97,0 % | 98,0 % | 1,0 |
| SQAC `test` (1.907, índice de 306.000 párrafos) | 77,0 % | 80,9 % | 3,9 |
| UniDoc, inglés, página (1.600) | 75,3 % | 82,6 % | 7,3 |

**Decidido:** no se entrena. Ningún examen en español deja margen. UniDoc está en inglés y es la partición oficial de test.

**Sobre el 62 % de §3.74:** la contención literal subestima el acierto. Contando además las respuestas con F1 de tokens de 0,5 o más sube a 64,4 %. Una lectura de 30 fallos con el fragmento delante sugiere que alrededor de la mitad están bien contestados. Y muchas preguntas de SQAC no se entienden sin su párrafo («¿Qué aspecto tenía el taxista?»), así que ningún buscador las encuentra.

**Observado, sin actuar:** en UniDoc el reordenador suma solo 0,9 puntos a la fusión y resta en `crm` y `legal`. Es inglés.

### 3.78 El redactor sigue siendo `qwen3.5:4b`: el 9b contesta peor (2026-12-17)

**Medido** con puertas escritas antes (`eval/results/w9-2026-12-17/`). En SQAC `test` el 9b acierta el 58,9 % frente al 62,0 % del 4b (p = 0,0017) y su F1 de tokens baja de 0,257 a 0,214.

**Decidido:** no se cambia el redactor.

**Observado:** el 9b contesta 16 de las 245 trampas de NoMIRACL-es `dev`, frente a 87 del 4b. Distingue mucho mejor cuándo no hay respuesta. No cabe en la GPU de 16 GB junto a `core` y al 4b, así que como revisor se prueba antes el propio 4b con un prompt de revisión (ciclo F, F04).

### 3.79 La búsqueda en inglés no se toca: lo que falta está dentro de imágenes (2026-12-17)

**Pregunta:** cuánto puede ganar la búsqueda en inglés sobre PDF, por tipo de respuesta. Sale de UniDoc ya medido (`eval/results/search-unidoc-2026-12-10.md`), sin GPU. Página correcta, 400 preguntas por tipo.

| Dónde está la respuesta | Página correcta entre las 5 primeras | Está entre los 30 candidatos | Techo reordenando |
|---|---:|---:|---:|
| Solo texto | 89,5 % | 94,8 % | 5,3 |
| Texto e imagen | 84,5 % | 90,8 % | 6,3 |
| En una tabla | 80,5 % | 87,3 % | 6,8 |
| Solo en una imagen | 46,8 % | 57,8 % | 11,0 |

**Decidido:** no se construye nada de búsqueda en inglés. En texto y tablas el techo es de 5 a 7 puntos, repartido entre miles de páginas, y UniDoc es la partición oficial de test. El agujero grande son las respuestas que solo están en una imagen: el 42 % ni llega a candidata, porque no hay texto que leer. Eso lo arregla OCR o un modelo con visión, que es fase 3.

### 3.80 LettuceDetect no mejora el verificador en ninguno de los dos idiomas (2026-12-17)

**Medido** en las mitades de práctica de MEMERAG, con puertas escritas antes (`eval/results/f-2026-12-17/verifier-plan.md`). Era el candidato que §3.69 dejó para el futuro.

**Resultado:** en español, la mejor doble llave baja el falso apoyo de 31,2 % a 28,0 % (hacían falta 8 puntos). En inglés ningún detector sube el recall sin subir el falso apoyo; por sí solos tienen un AUC de 0,55 a 0,62.

**Decidido:** el verificador no cambia. Las mitades B de MEMERAG-es y MEMERAG-en siguen sin leer.

### 3.81 La regla de fuentes en conflicto se midió y no entra (2026-12-17)

**Qué era:** una regla más en el prompt del redactor: si dos fragmentos dan datos distintos, dar los dos con sus citas.

**Medido** (`eval/results/f-2026-12-17/`):

| | Sin la regla | Con la regla |
|---|---:|---:|
| Da los dos datos cuando se contradicen (119 casos en español) | 56,3 % | 90,8 % |
| Acierto en SQAC, español (1.907) | 62,0 % | 63,4 % |
| Acierto en MLQA, inglés (1.500) | 65,1 % | 58,9 % (p < 0,001) |
| Trampas contestadas, NoMIRACL-es `test` (311) | 109 | 132 (p = 0,0014) |
| Trampas contestadas, NoMIRACL-en `test` (342) | 178 | 205 (p = 0,0002) |

**Decidido:** no entra. Hace lo que promete, pero empeora dos cosas más importantes. Pasó sus puertas de `dev`, que no miraban el inglés y dejaban 10 trampas de margen: el daño se vio en los exámenes.

### 3.82 `/v1/answer` revisa sus respuestas en inglés antes de darlas; en español no (2026-12-17)

**Qué es:** después de redactar, el mismo modelo lee la pregunta y los fragmentos y da la probabilidad de que no la contesten. Si llega a un listón, la respuesta sale con `doubtful: true`. Puertas y rondas en `eval/results/f-2026-12-17/check-plan.md`.

| Examen | Trampas sin avisar | Falsas alarmas | Añade | ¿Pasa? |
|---|---:|---:|---:|---|
| Inglés, NoMIRACL `test`, redactor de siempre y corte de búsqueda 1,75 (lo desplegado) | 40,6 % a 30,4 % (p < 0,001) | 2,9 % a 6,4 % | 0,30 s | Sí |
| Español, NoMIRACL `test`, con la regla de §3.81 | 22,2 % a 19,3 % (p = 0,064) | 4,0 % a 10,0 % | 0,30 s | No |
| Español, examen nuevo en MLQA, sin la regla, corte 2,0 | 19,7 % a 11,3 % (p < 0,001) | 16,3 % a 28,7 % | 0,27 s | No: tope de falsas alarmas 13 % |

El inglés se leyó dos veces: la primera con la regla de §3.81 (también pasó, `check-exam.json`) y la segunda, con los mismos números congelados, con el redactor de siempre (`check-en-shipped.json`).

**Decidido:** se activa en inglés (`ANSWER_DOUBT_SIGNAL=blind`, `ANSWER_DOUBT_THRESHOLD_EN=0.929450034598652`, `ANSWER_WEAK_EVIDENCE_SCORE_EN=1.75`). En español queda construida y apagada.

**Para quien lo reabra:** en el examen de MLQA el aviso de hoy ya da un 16,3 % de falsas alarmas, así que el tope absoluto de 13 % no se podía cumplir allí. Aun así, el español no se activa: la puerta estaba escrita antes. Encenderlo es poner `ANSWER_DOUBT_THRESHOLD_ES=0.986439288369006`, y es una decisión de producto: caza más trampas a cambio de avisar en más respuestas buenas.

### 3.83 Las preguntas en inglés llevan la línea «Answer in English.» (2026-12-17)

**El fallo:** el prompt está en español y el redactor contestaba en español a 1 de cada 10 preguntas en inglés, aunque la regla 1 del prompt pide el idioma de la pregunta.

**Medido** con puertas escritas antes (`eval/results/f-2026-12-17/language-plan.md`, resultado en `language.json`):

| | Antes | Con la línea |
|---|---:|---:|
| Respuestas en español, MLQA-en | 10,2 % | 0,3 % |
| Acierto en MLQA-en (1.500) | 65,1 % | 69,1 % (p < 0,001) |
| Trampas sin aviso, NoMIRACL-en `test` (342) | 104 | 102 (p = 0,73) |
| Falsas alarmas, NoMIRACL-en `test` | 6,4 % | 6,1 % |

**Decidido:** entra. Solo se añade si la pregunta se detecta como inglesa; una pregunta en español recibe el mismo prompt de antes.

**Descartado:** traducir el prompt entero al inglés. Cambia mucho más de una vez y obliga a volver a medir todo; una línea ya resuelve el fallo.

### 3.84 Ciclo P: lo que se midió en la búsqueda de la fase 1 (2026-12-18)

**Pregunta:** si con herramientas y exámenes nuevos se puede subir la búsqueda en español y en inglés. Plan, puertas y adendas escritas antes de leer: `eval/results/p-2026-12-18/plan.md`. Exámenes: MLQA a nivel de párrafo, sin LLM, GPU RTX 5080 de Skynet. `dev` (es 500, en 1.148) se puede leer varias veces; `confirm` (1.500) y `reserve` (es 853, en 1.500) se leen una vez por palanca.

**Techo (P0).** En `dev`, el acierto entre los 5 primeros es 79,8 % en español y 84,8 % en inglés. El reordenador con 30 candidatos pierde 4,0 y 3,1 puntos respecto a lo que la fusión tiene entre sus 30. De 40 fallos en español leídos a mano (`p0-lectura-es.md`), 35 son preguntas sin contexto («¿Cuántos años tenía entonces?») que ninguna búsqueda puede encontrar. El techo real del español está cerca de +2 puntos.

| Palanca | Resultado | Decisión |
|---|---|---|
| Constante RRF (k = 10 y 60 en vez de 2) | Cero cambios en el top 5 en los dos idiomas | Cerrada |
| Español: sin reductor de palabras | +0,4 puntos (399 a 401, p = 0,77) | Cerrada, se queda el reductor español |
| Inglés: reductor inglés en todo el índice y la consulta | `dev` +1,1 (p = 0,017); `confirm` 83,1 a 84,2 (+1,1; 35 a favor y 18 en contra; p = 0,027) | Pasa. Ver §3.85 sobre cómo entra |
| Embedding: `harrier-oss-v1-0.6b` en vez de BGE-M3 | Solo denso, en inglés hit@30 80,1 a 84,9 (p < 0,001). En la tubería completa hit@5 84,8 a 84,7 | No pasa: el reordenador y BM25 ya cubren esos casos |
| Embedding: Qwen3-Embedding 0,6B y 4B, e5-large-instruct, arctic-embed-l-v2 | Ninguno supera a BGE-M3 en 2 puntos en los dos idiomas | Cerrada |
| Embedding en español | El mejor (`harrier-0.6b`) +1,8 en hit@30 denso, p = 0,26 | No llega a la puerta |

`harrier-oss-v1-270m` dio un acierto casi nulo con 640 dimensiones; no se investigó porque Qdrant exige 1.024. Los modelos Qwen3 y `harrier` son decodificadores entrenados como LLM: aunque se usen solo como codificadores, la regla 2 los pone en duda. No hizo falta decidirlo, ninguno entra.

**Registro:** cribado de embeddings en `eval/results/p-2026-12-18/embed-screen-{es,en}.json`, código en `eval/phase1/embed_screen.py`.

### 3.85 Cien candidatos para el reordenador suben el acierto; el reductor inglés por idioma no se activa (2026-12-18)

**Reabre §3.40 con un examen nuevo.** §3.40 midió documentos (no párrafos) en un examen de 1.595 consultas y vio +0,9 puntos con 100 candidatos. Aquí se mide el párrafo exacto en MLQA, con más consultas y tres lecturas separadas. El coste es la latencia: la mediana de `/v1/search` pasa de 200 a 465-485 ms (RTX 5080).

| Examen | Acierto entre los 5 primeros, 30 a 100 candidatos | A favor / en contra | p |
|---|---|---|---:|
| Español `dev` (500) | 80,0 a 81,8 | 13 / 4 | 0,049 |
| Español `confirm` (1.500) | 81,1 a 83,3 | 40 / 8 | < 0,001 |
| Español `reserve` (853) | 80,3 a 81,6 | 21 / 10 | 0,071 |
| Inglés `dev` (1.148) | 84,8 a 86,0 | 23 / 10 | 0,035 |
| Inglés `confirm` (1.500) | 82,9 a 84,9 | 44 / 15 | < 0,001 |
| Inglés `reserve2` (1.500, con el reductor inglés por idioma) | 86,0 a 87,1 | 47 / 21 | 0,002 |

La ganancia es de 1,2 a 2,2 puntos en las seis lecturas y nunca baja. Solo `reserve` en español no llega a p < 0,05 por tamaño. El MRR@10 sube en todas.

**Decidido:** `answer` puede pedir 100 candidatos con `ANSWER_SEARCH_CANDIDATES=100`. El valor por defecto de `core` y de `answer` sigue en 30. Ningún despliegue cambia con este commit. No se activa en producción todavía por dos motivos medibles que quedan pendientes:

1. Los cortes de `weak_evidence` (0,75 en español, 1,75 en inglés) salen de 30 candidatos. Con 100, la mejor nota de una pregunta sin respuesta puede subir y el aviso saltaría menos. Hay que medirlo en NoMIRACL antes de activarlo.
2. Cada búsqueda cuesta unos 260 ms más. `/v1/answer` tarda varios segundos por el redactor, así que la proporción es pequeña, pero se anota.

**Reductor inglés por idioma (`BM25_EXTRA_LANGUAGES=english`).** El reductor inglés en todo el índice dio +1,1 en dos exámenes (§3.84). Un índice real mezcla idiomas, así que se implementó un reductor por idioma detectado. Resultado:

| Diseño | Examen | Acierto hit@5 | p |
|---|---|---:|---:|
| Consulta con la unión de los dos reductores | `reserve` (1.500) | 84,5 a 83,7 | 0,16 |
| Consulta con el reductor de su idioma | `reserve2` (1.500) | 85,4 a 86,0 | 0,24 |

La puerta (al menos +0,7 y p < 0,05) no se cumple. **No se activa.** El código queda apagado por defecto. Hay una explicación posible que no se probó: un 3 % de las preguntas inglesas no se reconocen y caen en la unión, pero no explica la diferencia con el reductor global. Quien lo reabra necesita más preguntas o medir el reductor global sobre `reserve2`.

**Combinación final** (preguntas que no se usaron para elegir nada): inglés `reserve2`, 30 candidatos y reductor de siempre 85,4; 100 candidatos más reductor inglés por idioma 87,1 (+1,7; 47 a favor y 21 en contra; p = 0,002).

**Registro:** resúmenes en `eval/results/p-2026-12-18/ceiling-{es,en}-{dev,confirm,reserve,reserve2}.json`; código en `eval/phase1/ceiling.py`.

### 3.86 Ciclo G en selección: los 100 candidatos pasan; ningún redactor nuevo pasa (2026-12-19)

**Pregunta:** si los 100 candidatos de §3.85 mejoran la respuesta completa, y si un cambio de redactor en español deja de negarse con la respuesta delante. Plan, puertas y tres adendas escritas antes de leer: `eval/results/g-2026-12-18/plan.md`. Redactor `qwen3.5:4b` en Ollama, GPU RTX 5080 de Skynet. Nota con el corrector literal y el tolerante de G1 (`eval/phase1/lenient.py`), siempre por programa.

**Ruido de la GPU.** Con los mismos fragmentos y temperatura 0, repetir la base otro día cambia el 3 % de las respuestas, en los dos sentidos. Por eso cada palanca se compara con una base generada el mismo día (`fresh`), nunca con respuestas de un ciclo anterior.

| Palanca | Acierto literal en selección | Trampas sin aviso | Decisión |
|---|---|---|---|
| 100 candidatos, inglés (2.648) | 70,0 a 72,1 (p = 0,0002) | 9,2 a 9,4 | Pasa a G5 |
| 100 candidatos, español (2.000) | 57,5 a 57,2 (p = 0,76) | F04 19,6 a 20,0 | Pasa (no baja); no gana |
| Prompt con la regla 3 reescrita | 57,5 a 59,6 (p < 0,001) | F04 19,6 a 21,7; NoMIRACL-es 23,7 a 36,7 | No: contesta también a las trampas |
| Razonamiento (`LLM_THINK=true`) | sin medir entero | — | No: mediana de 19 s en 43 casos |
| `gemma4:e4b` como redactor | 57,5 a 58,0 (p = 0,52) | F04 19,6 a 18,2 | No: no sube el acierto |

**Límite:** el aviso medido es el corte de la nota del reordenador. En inglés falta medir la autorrevisión con 100 candidatos; la tercera adenda lo exige antes de desplegar.

**Siguiente:** G5 lee una vez `reserve` (español) y 1.500 preguntas inglesas nuevas con las puertas fijadas en la tercera adenda. Ningún despliegue cambia con esta entrada.

**Registro:** resúmenes en `eval/results/g-2026-12-18/gx-{es,en}-*.json` (base del mismo día). Los `g3a-*` y `g3c-*` comparan con la base del ciclo F y quedan como histórico. Código en `eval/phase1/writer_g.py`.

### 3.87 Los 100 candidatos pasan la prueba final de punta a punta (2026-12-20)

**Lectura única** con las puertas fijadas antes (tercera adenda de `eval/results/g-2026-12-18/plan.md`). Redactor de producción, base y candidato generados en la misma sesión de GPU (RTX 5080 de Skynet).

| Examen | 30 candidatos | 100 candidatos | p |
|---|---:|---:|---:|
| Inglés, 1.500 preguntas nuevas, acierto literal | 71,9 | 74,0 | 0,006 |
| Español, `reserve` (853), acierto literal | 58,1 | 60,4 | 0,03 |
| Trampas inglesas sin aviso, con la autorrevisión de producción | 9,1 % | 9,4 % | 0,73 |

En la selección el español no se movió; con `reserve` la ganancia real en español parece de alrededor de 1 punto. El inglés sube en las dos lecturas.

**Propuesto, sin desplegar:** `ANSWER_SEARCH_CANDIDATES=100` en `.env.answer`. Cuesta unos 270 ms por búsqueda (§3.85). El despliegue espera el visto bueno de Tymur, con etiqueta de vuelta atrás y copia de `.env.answer`.

**Registro:** `eval/results/g-2026-12-18/g5-{es-reserve,en-final}.json` y `g5-doubt-en-trap.json`.

### 3.88 El redactor es una pieza cambiable: Ragmur no se afina a un modelo (2026-12-20)

**Decisión del usuario:** el modelo que redacta hoy puede ser otro mañana. Lo importante es que Ragmur sea sólido con cualquiera, no afinarlo a uno.

**Consecuencias:**

1. No se reentrena ni se ajusta el prompt para un solo modelo.
2. Un cambio de la tubería se adopta si no empeora a ningún modelo de un panel de al menos dos familias, medido en la misma sesión, y mejora la media.
3. Toda calibración que depende del modelo, como el listón de la revisión de §3.82, se ata al modelo con el que se midió. Con otro modelo esa parte se apaga y lo registra. Recalibrar es una orden de `eval/`.
4. Las señales sin LLM tienen prioridad: corte del reordenador, verificador NLI y número de candidatos.

**Descartado por este principio:** reentrenar `qwen3.5:4b`, `gemma4:e4b` como revisor fijo (G4) y el prompt G3a.

**Plan:** ciclo B, `eval/results/b-2026-12-20/plan.md`.

### 3.89 Ciclo B: `answer` lee igual a cualquier redactor; producción sigue con `qwen3.5:4b` (2026-12-20)

**Hecho y desplegado (B1, B5):** 100 candidatos; citas agrupadas (`[1, 2]`, `[2-4]`); variantes de `NO_INFO`; bloques de razonamiento fuera; detector de negativas encendido; revisión atada a su modelo (`ANSWER_DOUBT_MODEL`). Vuelta atrás: imagen `ragmur_deploy-answer:pre-b5`, `.env.answer.pre-b5` y `ragmur-deploy-20261207-pre-b5.tar`.

**Panel de cuatro redactores** (`eval/phase1/panel.py`, misma sesión, 5.610 casos cada uno). Los cuatro cumplen el contrato mínimo. Los dos `gemma` citan con `[1, 2]` y, con la lectura anterior, perdían esas citas. Los listones de la revisión van de 0,932 a 0,999 según el modelo. Lo que más cambia entre modelos es cuánto se niegan con la respuesta delante (5 % a 30 % en español).

**No adoptado:**

| Cambio | Resultado | Motivo |
|---|---|---|
| `gemma3:12b` como redactor | Español 59,8 a 64,4 (p = 0,002); inglés sin bajar | Trampas sin aviso +2,2 (es) y +4,7 (en, p = 0,009) |
| Ocho fragmentos | Media +0,45 (es) y +0,35 (en) | Por debajo de +1 punto; el 12b baja un poco |
| Aviso por la nota del fragmento citado | Misma curva que subir el corte actual | No es mejor señal |

**Conclusión:** el techo actual no está en la lectura ni en el modelo, sino en el aviso de trampas. Un redactor que se niega menos acierta más, y el corte del reordenador no compensa las trampas que contesta. Hace falta un aviso que no dependa del redactor.

**Registro:** `eval/results/b-2026-12-20/{plan.md,panel.json,confirm-writer.json,wide-k8.json}`.

### 3.90 La forma de las notas del reordenador no sirve para avisar de trampas (2026-12-20)

**Probado (ciclo D, D1):** una regresión logística por idioma con cinco rasgos: mejor nota del reordenador, distancia a la segunda, nota media y palabras de la pregunta presentes en el primer fragmento y en el que más comparte. Ajustada en las trampas por construcción de MLQA y examinada en NoMIRACL.

**Resultado:** a la misma falsa alarma, caza 10 a 13 puntos **menos** trampas que la mejor nota sola. Con su listón, avisa en 7 a 15 puntos más de respuestas buenas. Aprendió cómo se fabrican las trampas de MLQA (varios fragmentos parecidos del mismo artículo, sin el párrafo bueno), no qué es una trampa.

**Para quien lo reabra:** no basta con cambiar los rasgos sobre estos mismos datos. Hace falta otra señal (siguiente: D6a, un lector entrenado con preguntas sin respuesta) o trampas de entrenamiento de otra forma. La herramienta de medida es `eval/phase1/answerability.py`, sin dependencias nuevas (`numpy` ya estaba).

**Registro:** `eval/results/d-2026-12-20/{plan.md,exam.json,model-es.json,model-en.json}`.

### 3.91 Ciclo D cerrado: ninguna señal sin redactor supera a la mejor nota del reordenador (2026-12-20)

**Probado (D6a):** `deepset/xlm-roberta-large-squad2`, un lector entrenado con preguntas sin respuesta (SQuAD 2.0). Nota del caso: la del fragmento que más contesta (mejor respuesta menos «sin respuesta»). Sustituye al corte, listón congelado en MLQA, examen en NoMIRACL. Solo en `eval/`: no añade nada a ningún servicio.

**Resultado:** a la misma falsa alarma no caza más trampas que la mejor nota del reordenador en ningún examen; en NoMIRACL-en `test` caza 12 puntos menos (p < 0,001). Con el listón congelado, avisa en el 23 al 41 % de las respuestas buenas.

**Lo que enseña el ciclo D:** (1) la mejor nota del reordenador sigue siendo el mejor aviso de trampas medido; (2) ningún listón se traslada de MLQA a NoMIRACL: el corte de hoy avisa en muchas más respuestas buenas en MLQA (22 % y 40 %) que en NoMIRACL (9 %), y el corte español se eligió en NoMIRACL (§3.75), así que la puerta 2 midió sobre todo ese traslado; (3) el lector falla en trampas distintas que el reordenador.

**Para quien lo reabra:** combinar lector y reordenador es la única pista viva. Necesita un examen de trampas que nadie haya leído: NoMIRACL `test` ya lo leyeron §3.76, §3.82, B7, D1 y D6a. La forma barata de conseguirlo son preguntas escritas a mano sobre documentos reales (tarea pendiente de Tymur). Medirla en un servicio pediría además acuerdo por las reglas 9 y 10.

**Registro:** `eval/phase1/{reader.py,reader_model.py}`, `eval/results/d-2026-12-20/{reader-fit.json,reader-exam.json}`. Pesos del lector y vocabulario (`FacebookAI/xlm-roberta-large`, revisión `c23d21b0620b`, mismo fichero de vocabulario) en la caché de Hugging Face, fuera del repositorio.

### 3.92 Lector y reordenador juntos no avisan mejor que el reordenador solo (2026-12-20)

**Examen nuevo:** MIRACL-es `train`, que nadie había leído como examen de trampas. Son 847 trampas hechas con pasajes que personas juzgaron no relevantes y 859 preguntas contestables. Plan en `eval/results/e-2026-12-20/plan.md`.

**Probado:** una regresión logística sobre la mejor nota del reordenador y la nota del lector de §3.91. Se ajustó en NoMIRACL-es `dev` y el listón se congeló antes del examen.

**Resultado:** a la misma falsa alarma (6,9 %), la combinación avisa del 27,6 % de las trampas y el corte de hoy, del 30,3 % (p = 0,01 en contra). Con su listón congelado tampoco gana: 29,5 % frente a 30,3 %.

**Lo que queda:** el corte de 0,75 se traslada bien entre corpus en español, con un 7,7 % de falsas alarmas en `dev` y un 6,9 % aquí. Con trampas difíciles solo avisa de 3 de cada 10. Ni la forma de las notas (§3.90), ni el lector (§3.91), ni su combinación lo mejoran.

**Para quien lo reabra:** el siguiente paso ya no es una señal barata. Sería entrenar un modelo propio para decir si un fragmento contesta, con datos como MIRACL `train`, que ahora ya está leído. Eso es trabajo de fase 1 con una dependencia nueva y pide acuerdo previo.

**Registro:** `eval/phase1/fresh_traps.py`, `eval/results/e-2026-12-20/{combo-fit.json,combo-exam.json}`.

### 3.93 Un modelo propio afinado con MIRACL-es no pasa la puerta previa (2026-12-20)

**Probado (ciclo N):** una copia del reordenador de producción, afinada con entropía cruzada binaria sobre 8.249 juicios humanos de MIRACL-es `train`. Solo puntúa los 5 fragmentos que ya elige producción. Plan, reparto en tres partes y puertas en `eval/results/n-2026-12-20/plan.md`, fijados en el commit `d96fb8e` antes de entrenar.

**Resultado:** el modelo acierta más el juicio humano por pasaje (área bajo la curva de 0,804 a 0,855). Como aviso, con la misma falsa alarma que el corte de 0,75, gana 8,2 puntos en NoMIRACL-es `dev` (p = 0,01) y pierde 1,5 en la validación de MIRACL-es `train` (15 a favor, 17 en contra). La puerta pedía +5 en los dos. No pasa y el examen no se abre.

**Lo que enseña:** la parte de validación sale de la misma población que el entrenamiento, y aun así el aviso no mejora allí. Con 130 trampas, es «sin prueba de mejora», no «prueba de que no mejora». Las dos poblaciones se construyen distinto: en NoMIRACL la trampa no tiene ningún pasaje relevante entre los juzgados; en el ciclo E se quitaron los relevantes de una pregunta contestable. Qué diferencia explica el resultado es una hipótesis. Los 358 pasajes de entrenamiento que también están en NoMIRACL-es, juzgados para otras preguntas, no explican la ganancia: sin los casos que los llevan, `dev` sigue en +7,7. El corte de 0,75 sigue siendo el aviso.

**Para quien lo reabra:** la ganancia en `dev` es una pista. El candidato natural para confirmarla es NoMIRACL-es `test`, con cuatro avisos:

1. Sus notas ya están calculadas en `eval/.datasets/answerable/out/scores.jsonl` y no se han leído.
2. Ese conjunto ya se leyó seis veces con otras señales.
3. Usarlo pide un plan nuevo con su puerta escrita antes y la decisión de Tymur.
4. Aunque pase, las trampas del tipo del ciclo E seguirían avisadas en un 30 %.

Llevarlo a un servicio pediría además el cambio de contrato, Z01, el panel y la puerta de B7. El modelo (SHA-256 `f1abfcf0…`) se borró el 2026-12-21; se reproduce con la receta y la semilla fijadas.

**Registro:** `eval/phase1/answerable.py`, `training/answerable_model.py`, `eval/results/n-2026-12-20/{plan.md,split.json,fit.json}`.

### 3.94 El modelo propio avisa mejor en NoMIRACL y peor en MLQA (2026-12-21)

**Decisión de Tymur:** mirar la pista de §3.93 en NoMIRACL-es `test`. Las tres puertas del examen previsto se fijaron en el commit `8fa00da` antes de leer.

**Resultado:** pasa las tres. Con la misma falsa alarma (6,9 %), avisa del 62,7 % de las trampas y el corte, del 54,0 % (p = 0,002). Con el listón congelado, avisa del 59,8 % con menos falsas alarmas (6,1 %). En MLQA-es las falsas alarmas bajan de 21,9 % a 15,7 %.

**Pero:** la puerta de MLQA solo miraba las falsas alarmas, no las trampas. Ese hueco fue un error del plan. Con la misma falsa alarma, en MLQA-es avisa del 69,6 % de las trampas y el corte, del 74,6 % (38 a favor, 73 en contra, p = 0,001). En la validación del ciclo E tampoco gana (§3.93).

**Patrón observado:** gana donde la trampa no tiene ningún pasaje relevante entre los juzgados (NoMIRACL). No gana, o pierde, donde la trampa se hizo quitando el pasaje que contesta (validación del ciclo E y MLQA). No es la familia de datos: la validación del ciclo E sale de MIRACL-es `train`, como el entrenamiento. La causa es una hipótesis.

**Decisión de Tymur (2026-12-21):** no va a producción. Ragmur es un RAG para él y aún no sabe para qué lo usará. El modelo se borró; se reproduce con la receta y la semilla fijadas. El corte de 0,75 sigue siendo el aviso.

**Para quien lo reabra:** cada familia de examen necesita una puerta de trampas, no solo de falsas alarmas.

**Registro:** `eval/results/n-2026-12-20/{plan.md,confirm.json}`.

### 3.95 Ragmur para agentes: un servidor MCP de solo lectura (2026-12-21)

**Decisión de Tymur:** conectar Ragmur a sus agentes (Claude Code, OpenCode y T3 Code). Plan en `TASKS.md`, ciclo A.

**Diseño:** un cliente nuevo, `clients/mcp` (`ragmur-mcp`), miembro del espacio de trabajo. Habla MCP por `stdio` y llama al proxy de la pantalla en Skynet por un túnel SSH propio. La clave del tenant sigue en Skynet. Tres herramientas de solo lectura: `list_documents`, `search` y `ask`. No importa ningún servicio (test de límites).

**Dependencia nueva (regla 9):** `mcp==2.4.0`, el SDK oficial, licencia MIT. El `uv.lock` gana 9 paquetes: `mcp`, `mcp-types`, `pyjwt`, `cryptography`, `cffi`, `pycparser`, `opentelemetry-api`, `sse-starlette` y el propio `ragmur-mcp`. Ningún paquete que ya usaban `core` o `answer` cambia de versión. Un test comprueba que `ragmur-mcp` no arrastra torch ni SDK de LLM.

**Descartado:**
- Llamar a `core` y `answer` con la clave del tenant en el portátil: la clave saldría de Skynet.
- Abrir el proxy a la red de casa: hoy solo escucha en el bucle local, y así se queda.
- Herramientas de subida o borrado: el agente no necesita escribir, y un error borraría documentos.
- Escribir MCP a mano: el protocolo cambia y el SDK oficial lo sigue.

**Túnel:** se abre en la primera llamada, en un puerto libre, y se reabre si muere. En Linux, `ssh` muere con el servidor aunque el agente lo mate de golpe (`PR_SET_PDEATHSIG`; un test lo comprueba).

### 3.96 Excepción a D7: los agentes en la nube pueden leer los fragmentos (2026-12-21)

**Contexto:** D7 dice que los documentos no salen de las máquinas de Tymur. Con el servidor MCP, `search` y `ask` llevan fragmentos al contexto del agente, y Claude Code, T3 Code y OpenCode usan modelos en la nube.

**Decisión de Tymur:** conectar los tres. No subirá documentos propios: Ragmur se llena con documentos públicos de internet. Le da igual que esos proveedores los vean, y también lo que él subiera, porque ya lo comparte en portales de empleo.

**Alcance:** la excepción cubre el uso por agentes. D7 sigue igual para el verificador remoto dentro de `answer`, que es otra decisión.

### 3.97 Datos propios en `tymur` y un tenant `test` permanente para el examen vivo (2026-12-21)

**Decisión de Tymur:** `tymur` guarda solo sus datos: CV, notas de búsqueda de empleo, perfil, documentación del homelab y README de sus proyectos. Se borraron los 368 documentos públicos (se pueden rehacer con `deploy/corpus/fetch.sh`). Esto cambia lo dicho en §3.96: ahora sí sube documentos propios. La excepción a D7 para los agentes sigue igual.

**Qué no se subió:** el submódulo `secrets/` del homelab, los volcados de `arr-config` (pueden traer claves de indexadores), los teléfonos y correos de sus referencias (datos de terceros) y artículos de otros autores. Un token de un enlace se quitó antes de subir.

**Tenant `test`:** Tymur pidió un perfil para afinar Ragmur con preguntas de respuesta conocida. Es permanente, aunque la norma es usar tenants desechables en experimentos: lo pidió él y solo contiene datos públicos.

**Método (regla 2):** Tymur propuso que la IA preguntara y comprobara. No se hace así: ningún LLM escribe la respuesta correcta ni juzga. El examen vivo (`eval/live_exam.py`, `docs/examen-vivo.md`) usa XQuAD-es `dev` con respuestas humanas y lo puntúa un programa. Los artículos que no se suben dan preguntas sin respuesta. Las mitades `tune` y `check` separan decidir de confirmar. La reserva sellada no se abre. Sustituido en parte por §3.98: la IA ya puede escribir preguntas y juzgar.

**Descartado:**
- Preguntas y respuestas escritas por una IA: rompían la regla 2 de entonces (ver §3.98).
- Usar el proxy de la pantalla: solo lleva la clave de `tymur`.
- Pasar las preguntas por el MCP: mezclaría el examen con tus documentos.

**Línea base (`eval/results/live/2026-12-21T0615Z`, commit `7396a17`, `qwen3.5:4b`, verificador B1, RTX 5080):**
- Búsqueda (fase 1): párrafo correcto en el top 5 en 30/30 (`tune`) y 30/30 (`check`). Con 140 párrafos cortos el corpus es fácil: este examen no sirve para medir cambios de búsqueda. Esos se siguen midiendo con las pruebas de fase 1.
- Respuesta (fase 2): correcta y bien citada 28/30 y 26/30. Se abstiene cuando no hay respuesta 10/10 y 10/10.
- Avisa de duda en 1/28 y 7/26 aciertos, y en ninguno de los 5 fallos: hoy el aviso no separa aciertos de fallos.
- Parte de los fallos son de la regla de puntuación: respuestas humanas largas, como una frase entera, que no se repiten palabra por palabra.
- Una primera ejecución (`0606Z`) se descartó. 43 de las 222 preguntas «sin respuesta» tenían su respuesta en un párrafo subido de otro artículo. El examen ahora las quita.

### 3.98 Un LLM puede escribir preguntas con su respuesta y juzgar respuestas en `eval/` (decisión del usuario, 2026-12-21)

**Decisión de Tymur:** se borra de la regla 2 la parte que prohibía a una IA escribir la respuesta correcta o decidir si una respuesta es correcta. Sustituye esa parte de §3.41 y el método de §3.97.

**Lo que sigue igual:** `/search` y `/verify` no usan ningún LLM. Las cifras con LLM se publican aparte de las de fase 1. Toda llamada a un LLM pasa por `llm/provider.py` (regla 7).

**Riesgo conocido:** un juez LLM se equivoca. Los LLM locales pequeños dieron 44 % a 57 % de falso apoyo como verificadores (§3.72). Un juez nuevo se compara antes con la nota del programa en un examen con respuesta humana. El plan está en el ciclo I de `TASKS.md`.

### 3.99 La regla de copia exacta del redactor se midió y no entra (2026-12-22)

**Origen:** un agente revisó los fallos del examen con documentos de Tymur (ciclo I). De 10 fallos reales, 6 eran del redactor: tenía el fragmento bueno delante y leyó mal una cifra, una frase o un documento.

**Candidato:** una regla 6 en el prompt. Pide copiar cifras, nombres, fechas, versiones y comandos tal cual, y usar la frase que cumple todas las condiciones de la pregunta. Puertas fijadas antes de generar en `TASKS.md` (I06).

**Medido** con el panel del ciclo B. Cada modelo genera la base y el candidato en la misma sesión de GPU (RTX 5080 de Skynet). La nota es la del programa (acierto literal).

| | `qwen3.5:4b` | `gemma4:e4b` |
|---|---|---|
| Acierto, español (1.000) | 56,3 a 60,5 (p < 0,001) | 57,6 a 58,3 (p = 0,28) |
| Acierto, inglés (1.000) | 72,2 a 75,3 (p < 0,001) | 70,6 a 71,5 (p = 0,11) |
| Trampas sin aviso, español (700) | 20,4 a 21,6 (p = 0,057) | 19,1 a 19,1 |
| Trampas sin aviso, inglés (692) | 9,5 a 9,8 | 9,5 a 9,7 |

Las puertas 1 a 3 pasan: nadie empeora, el contrato se cumple y la media sube 2,2 puntos.

**La puerta 4 falla.** Un agente leyó 40 casos ganados al azar. Solo 10 eran fallos reales arreglados. Otros 23 ya eran correctos antes y solo cambian la forma (fecha «13 April 1909» en vez de «April 13, 1909», la frase copiada literal). Los 7 restantes siguen mal. Etiquetas en `eval/results/i-2026-12-22/gate4-review.json`.

**Decidido:** no entra. La subida es sobre todo de la forma que busca el corrector literal, no de mejor lectura. `answer` no cambia.

**Qué se aprende:** el acierto literal premia copiar. Un cambio de prompt que empuja a copiar necesita una lectura de los casos ganados antes de creer la cifra. De los 10 arreglos reales, 5 son abstenciones que pasan a respuesta correcta.

**Registro:** `eval/phase1/reader_exact.py`, resumen en `eval/results/i-2026-12-22/reader-exact.json`. Ollama 0.40.14, contexto 8.192.

### 3.100 `gemma3:12b` pasa a ser el redactor de producción (2026-12-22)

**Orden de Tymur:** probar un redactor más grande. `gemma3:12b` cabe en la RTX 5080 de Skynet junto a `core`: 15,3 de 16,3 GB, todo en GPU. Puertas fijadas antes en `TASKS.md` (I08).

**Medido** con los exámenes vivos, mismas preguntas que la base `qwen3.5:4b`. Un agente revisó todas las respuestas que el programa no da por buenas.

| | `qwen3.5:4b` | `gemma3:12b` | Puerta |
|---|---|---|---|
| XQuAD, correctas tras revisión (200) | 180 (juez Gemini) | 188 (agente) | 177 o más: pasa |
| XQuAD, preguntas sin respuesta contestadas (100) | 13 | 14 | 17 o menos: pasa |
| Examen propio, correctas tras revisión (81) | 68 | 71 | 71 o más: pasa por el mínimo |
| Tiempo típico de `/v1/answer` | 1,0 s | 3,6 s | sin puerta |

**Decidido:** entra. Con las mismas preguntas, el redactor más grande no contesta más trampas en español y acierta más en XQuAD.

**Revisión a fondo (2026-12-22).** La puerta 3 pasa por el mínimo gracias a 3 respuestas dudosas. Si el juez Gemini las da por malas, `gemma3:12b` empata con `qwen3.5:4b` (68) y falla la puerta. Entonces se vuelve a `qwen3.5:4b` con `.env.answer.pre-i08` (detalle en `TASKS.md`, I09).

**Juez Gemini (2026-12-22).** XQuAD 188 frente a 180, como la revisión del agente. Examen propio: 71 frente a 70 (más 1 respuesta sin juzgar por privacidad). La puerta 3 pasa; en tus documentos los dos redactores empatan. `gemma3:12b` se queda por XQuAD.

**Límites:**
- En el examen propio la ventaja son 3 preguntas, las 3 que `qwen3.5:4b` no contestó bien porque eran preguntas mal hechas. Sin ellas empatan (68 de 78). `gemma3:12b` arregla 4 lecturas malas de `qwen3.5:4b` y comete otras 5.
- Dos casos del examen propio se dieron por buenos por poco: una capacidad dada como 1,81 T y la forma corta de un comando.
- Las revisiones de la base y del candidato no las hizo el mismo revisor. El juez Gemini revisará las de `gemma3:12b` cuando tenga cupo.
- Las trampas en inglés solo tienen la medida del ciclo B, donde `gemma3:12b` contestaba más (§3.89). La revisión de duda en inglés usa su propio listón (0,99906, medido en el ciclo B).
- La respuesta tarda unas tres veces más.

**Vuelta atrás:** `C:\Users\Timur\ragmur-deploy-20261207\.env.answer.pre-i08` y `up -d --no-build --no-deps answer` con `-p ragmur_deploy`. La imagen no cambió.

**Registro:** `eval/results/live/2026-12-22T0414Z/` y `eval/results/own/2026-12-22T0437Z/`, con `review.json` en cada una.

### 3.101 Se quitan cuatro opciones que nadie usa (2026-12-23)

**Decisión de Tymur**, tras la revisión del código del servicio. Estaban apagadas y cada una añadía código y tests que mantener.

| Opción quitada | Por qué sobraba | Qué se pierde |
|---|---|---|
| `BM25_EXTRA_LANGUAGES` | Medida y no activada (§3.85) | Reducir cada texto con el BM25 de su idioma |
| `EMBEDDING_QUERY_PROMPT_NAME` | Era para modelos de embeddings descartados (§3.84) | Probar otro modelo que necesite una instrucción en la consulta |
| `NLI_TOKENIZER` y `NLI_TOKENIZER_REVISION` | Solo los usaban los candidatos C1 y C3 del ciclo V | Repetir los exámenes de C1 y C3 |
| Modelo por defecto de `deploy/connect_llm.py` | Era de nube y entrena con lo que recibe (§3.53) | Nada: ahora hay que escribir `--model` y `--api-base` |

**No cambia:** los metadatos del índice son los mismos, así que no hay que reindexar. `NliVerifier` conserva el parámetro `tokenizer_name`, que usa `training/`.

**Vuelta atrás:** el código está en el commit 8f4dca5.

### 3.102 `gemma4:12b-it-qat` será el redactor de producción (2026-12-23)

**Medido** contra `gemma3:12b`, con puertas escritas antes. Pasa todas. Aprobado por Tymur; falta desplegarlo.

| | `gemma3:12b` | `gemma4:12b-it-qat` | p |
|---|---|---|---|
| Examen de filas, correctas de 258 | 182 | 247 | < 0,0001 |
| Documentos propios, correctas de 172 según el programa | 118 | 128 | 0,013 |
| Trampas en español contestadas sin aviso, de 700 (menos es mejor) | 151 | 118 | < 0,0001 |
| Preguntas normales en español, correctas de 1.000 | 607 | 588 | 0,16 |
| Se niega con la respuesta delante, en español (menos es mejor) | 5 % | 15 % | |
| Memoria de GPU | 15.601 MiB | 14.278 MiB | |

**Límites:** se niega tres veces más. Las respuestas de `gemma3:12b` son del 20 y el 22 de diciembre, no de la misma sesión de GPU. El examen grande de `TASKS.md` compara los dos en la misma sesión.

**Al desplegar:** `ANSWER_DOUBT_MODEL` cambia con el modelo y `ANSWER_DOUBT_THRESHOLD_EN` se recalibra.

**Consecuencia:** el troceado `whole_lines` (I12) queda aparcado, porque arregla los mismos fallos y obliga a reindexar.

### 3.103 Plan corto e historial aparte (2026-12-23)

**Decisión de Tymur:** ordenar el plan, porque el refinado daba vueltas. `TASKS.md` pesaba 200 KB y tenía 47 casillas abiertas de fases ya hechas.

- `TASKS.md` guarda solo lo que falta, lo aparcado y las reglas vivas.
- El plan anterior está entero y sin cambios en `docs/historial/tareas-hasta-2026-12-23.md`. `REVIEW.md` pasa a `docs/historial/revision-previa.md`.
- En `ROADMAP.md`, lo descartado y lo aparcado pierde la casilla y lleva su motivo.
- Los comentarios del código que citan secciones viejas de `TASKS.md` no se tocan: el `TASKS.md` nuevo dice que esas referencias están en el historial.

### 3.104 Un examen grande y difícil para decidir cuándo parar (2026-12-23)

**Problema:** el examen propio tiene 172 preguntas que copian palabras del documento y todas tienen respuesta. No distingue una mejora pequeña del azar ni mide lo que Ragmur se inventa.

**Decisión de Tymur:** escribir uno mayor con Claude, Codex y Gemini, con los datos de red tapados, y fijar antes la nota que basta.

**Cómo se hizo:**
- Los 42 documentos con original se copiaron con su SHA-256. Se taparon direcciones, correos, teléfonos, claves y calles. Dos documentos que describen la red no salieron del portátil.
- Codex y Claude se ejecutaron en un aislador (`bwrap`) sin acceso a los ficheros de Tymur. Gemini, por su API. Las condiciones de Google no permiten usar estos textos para mejorar sus productos en el Espacio Económico Europeo (consultadas el 2026-12-23).
- Un programa quitó las preguntas que copian el texto, las repetidas y las que no se apoyan en una cita literal.
- Claude y Gemini contestaron cada pregunta sin ver la solución. Solo entra si los dos dan la respuesta de referencia y ninguno la ve ambigua ni contradicha.
- De 559 candidatas quedaron 394. De 185 preguntas «sin respuesta», 76 sí la tenían en otro documento.

**Cambio durante la revisión:** Gemini leyó mal las preguntas con todos los documentos a la vez. 92 se le repitieron en lotes pequeños, solo con sus documentos de origen y sin decirle la solución.

**Puertas separadas y no una nota única:** `gemma4:12b-it-qat` inventa menos y se niega más. Con una sola nota ganaría uno u otro según cuántas preguntas sin respuesta hubiera.

**Límites:**
- No se llegó a 600: más preguntas del mismo documento fallan juntas y aportan poco. Los intervalos remuestrean documentos, no preguntas.
- 211 de las 394 son de Claude, porque Codex agotó su cupo. A esas no las juzga Claude.
- Solo hay 24 de varios documentos.
- Los documentos del portfolio no tienen original. Se comprobó con el texto de la web, que puede no ser igual que el indexado.

### 3.105 El examen grande pasa: se para de afinar y se queda `gemma4:12b-it-qat` (2026-12-23)

**Resultado** de las 276 preguntas en Skynet (RTX 5080), los dos redactores seguidos y con el commit 6bbd25d. Nota del juez ciego sobre la respuesta final; entre paréntesis, el intervalo del 95 %.

| | Límite | `gemma3:12b` | `gemma4:12b-it-qat` |
|---|---|---|---|
| `para`: correctas | ≥ 85 % | 87,6 % (83,7 a 93,3) | 90,7 % (86,4 a 95,7) |
| `para`: se niega teniendo la respuesta | ≤ 10 % | 5,2 % (1,5 a 8,8) | 5,7 % (1,7 a 10,4) |
| `para`: falso sin aviso | ≤ 5 % | 1,0 % (0,0 a 2,3) | 1,0 % (0,0 a 2,7) |
| `absent`: falso sin aviso | ≤ 10 % | 3,1 % (0,0 a 6,7) | 1,6 % (0,0 a 5,1) |
| `multi`: correctas (sin puerta) | | 7 de 19 | 9 de 19 |
| Segundos por respuesta, p50 y p95 | | 3,41 y 4,09 | 2,10 y 3,25 |

**Decisión, según la regla escrita antes:** pasan las cuatro puertas, así que se para de afinar. `gemma3:12b` no gana en nada (aciertos de `para`: 2 casos frente a 8, p = 0,11), así que se queda `gemma4:12b-it-qat`. La diferencia entre los dos no está demostrada.

**Comprobaciones:**
- Juzgaron `gemini-2.5-flash` (218 respuestas a preguntas de Claude) y `claude-opus-5-6` (206, al resto). Después se cruzaron: coinciden en 403 de 424. Con la nota más dura de los dos, las cuatro puertas siguen pasando.
- En `multi`, el segundo juez da 6 de 19 a `gemma4:12b-it-qat`, no 9. Ninguna falsa salió sin aviso; una incompleta, sí.
- Sin contar los avisos, `gemma4:12b-it-qat` da algo falso en 4 de 193 `para` y en 4 de 64 `absent`. También así pasaría.
- La búsqueda trajo el documento correcto en 191 de 193 `para`, y todos los documentos en 11 de 19 `multi`.
- Antes de preguntar, un modelo buscó el dato de las 64 `absent` en sus 10 mejores fragmentos: no estaba en ninguna. El mismo control detectó 8 de 8 respuestas presentes.

**Lo que el examen destapa:** 80 de las 175 respuestas buenas de `para` salen con aviso (46 %), igual con los dos redactores. El examen no guarda qué señal avisó. Un aviso tan frecuente pierde valor. Queda aparcado en `TASKS.md`.

**Límites:**
- Las preguntas las escribieron modelos leyendo los documentos. Las de Tymur pueden ser más vagas.
- El extremo bajo de los intervalos de `gemma3:12b` y el alto de las negativas de `gemma4:12b-it-qat` cruzan el límite por poco.

- La comprobación de las `absent` envió a Claude los fragmentos tapados. Uno era de un documento de red, así que ya no es exacto que esos dos «no salieron del portátil» (§3.104). A Codex y Gemini no se les envió ningún fragmento de esos documentos.

**Listón de duda en inglés:** `ANSWER_DOUBT_THRESHOLD_EN=0.9999972584845727`, con la regla de §3.82 y el método del ciclo B (`panel.calibrate`). En NoMIRACL-en `dev`, el mismo conjunto con el que se elige, quedan sin aviso el 28,9 % de las trampas con un 10,9 % de falsas alarmas. `gemma3:12b` da 34,1 % y 11,4 %. No se confirmó en otro conjunto.

**Fallo encontrado al desplegar:** las dos imágenes no se podían construir desde que existe `clients/mcp`, porque los Dockerfiles no copiaban su manifiesto. Se arregla y lo vigila `tests/deploy/test_dockerfiles.py`.

**Construir para Skynet:** el Docker de Windows no resuelve credenciales por SSH. `docker -H ssh://skynet-ts build` desde el portátil sí funciona, porque usa las credenciales locales. Sustituye el rodeo del runbook de copiar la imagen entera.
