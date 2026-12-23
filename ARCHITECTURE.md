# Arquitectura

Qué se construye y con qué contratos. El porqué de cada decisión está en [`DECISIONS.md`](DECISIONS.md); el orden en [`ROADMAP.md`](ROADMAP.md).

Este documento describe el objetivo, no solo las funciones disponibles. Despliegue privado en Skynet, de uso personal (2026-12-21): `core`, `answer`, la pantalla local y el servidor MCP para agentes. La demo pública está descartada (ver `DECISIONS.md` 3.33).
La [revisión previa](REVIEW.md) registra las comprobaciones y los puntos pendientes antes de continuar.

## Estructura del repositorio

**Decisión del 2026-12-07 (`DECISIONS.md` §3.50): dos servicios en un repositorio.** Las mudanzas W02 y W05 están hechas. El árbol de más abajo es el de `services/core/` (las rutas `src/ragmur/...` son relativas a esa carpeta). `llm/` vive ya en `services/answer`.

```
ragmur/
├── services/
│   ├── core/            # FASE 1: ingesta, búsqueda, verificación. Sin LLM. Importación `ragmur`
│   │   ├── src/ragmur/  ·  tests/  ·  Dockerfile  ·  pyproject.toml  ·  alembic.ini
│   └── answer/          # FASE 2: LLM, reformulación, /v1/answer. Importación `ragmur_answer`
│       ├── src/ragmur_answer/{llm,client,generation,api}  ·  tests/  ·  Dockerfile  ·  pyproject.toml
├── clients/
│   └── mcp/             # Servidor MCP de solo lectura para agentes. Importación `ragmur_mcp`. No es un servicio
├── eval/                # exámenes y medidas de las dos fases
├── training/            # reentrenamiento del verificador (solo produce un modelo)
├── deploy/              # compose y recetas de despliegue
├── pyproject.toml       # espacio de trabajo de uv (un uv.lock)
└── docs/
```

`answer` habla con `core` solo por HTTP con el contrato público. No toca PostgreSQL ni Qdrant.

Lo siguiente existe en la fase 1. Al final del apartado se lista, por separado, lo previsto para la fase 2 (no implementado).

```
ragmur/
├── src/ragmur/
│   ├── main.py
│   ├── core/
│   │   ├── config.py           # pydantic-settings
│   │   ├── security.py         # resolución de tenant por API key
│   │   └── logging.py
│   ├── api/
│   │   ├── deps.py
│   │   ├── rate_limit.py     # ventana deslizante por clave (429)
│   │   ├── schemas.py
│   │   └── routes/
│   │       ├── health.py
│   │       ├── documents.py
│   │       ├── search.py
│   │       └── verify.py
│   ├── ingestion/
│   │   ├── extractors/         # pdf.py (pypdfium2), docx.py, text.py
│   │   ├── storage.py          # fichero original en disco
│   │   ├── chunker.py
│   │   └── pipeline.py
│   ├── retrieval/
│   │   ├── embedder.py         # bge-m3
│   │   ├── sparse.py           # BM25 vía FastEmbed
│   │   ├── store.py            # cliente Qdrant — único punto de acceso
│   │   ├── hybrid.py           # fusión RRF
│   │   └── reranker.py         # cross-encoder
│   ├── verification/
│   │   ├── splitter.py
│   │   └── nli.py
│   └── db/
│       ├── models.py
│       ├── session.py           # motor y fábrica de sesiones
│       ├── health.py            # comprobación de conectividad
│       └── migrations/
├── eval/
│   ├── golden_set.yaml
│   ├── run.py
│   └── results/
├── tests/
├── docker-compose.yml
├── Dockerfile
└── pyproject.toml
```

Servicio `answer` (fase 2), en `services/answer/src/ragmur_answer/`:

```
├── main.py                 # aplicación FastAPI, límite de cuerpo, formato de error de core
├── core/config.py          # Settings y LLMSettings (todo por entorno)
├── api/{routes,deps,schemas}.py
├── client/core.py          # cliente HTTP de core: /v1/search y /v1/verify
├── generation/{prompt,generator}.py   # fragmentos numerados, citas [n], NO_INFO; «Answer in English.» si la pregunta es inglesa
└── llm/{provider,runtime}.py          # puerta única al LLM y cambio de modelo en caliente
```

No existe: `POST /v1/query` ni el router de reformulación (2.2), medido y no adoptado (`DECISIONS.md` §3.73). Pendiente de la fase 2: la configuración del LLM por tenant (exige un endpoint de identidad en `core`).

Dirección de dependencias: en `core`, `api/` importa de `ingestion/`, `retrieval/` y `verification/`; en `answer`, `api/` importa de `client/`, `generation/` y `llm/`. Nunca al revés. La lógica de dominio no conoce FastAPI. `answer` no importa `ragmur` y `core` no importa `ragmur_answer` ni SDK de LLM (`tests/test_boundaries.py`).

Dos puntos de estrangulamiento obligatorios, ambos verificables con un test de imports:

- **Qdrant** solo se toca desde `retrieval/store.py`. Ningún otro módulo importa `qdrant_client`.
- **LLM** solo se invoca desde `services/answer/src/ragmur_answer/llm/provider.py`. Ningún módulo importa un SDK de proveedor.

Toda función pública de `store.py` recibe `tenant_id` como primer argumento obligatorio, excepto `create_client()` y `ping()`.
Estas dos funciones solo gestionan la conexión y comprueban el servidor; no pueden leer ni escribir documentos o fragmentos.
Las operaciones de búsqueda, indexado, lectura y borrado conservan el tenant obligatorio, según la regla 8 de [`AGENTS.md`](AGENTS.md).

### Modelo local del despliegue

El overlay `docker-compose.llm.yml` añade el servicio `ollama` (modelo `qwen3.5:4b`, `DECISIONS.md` §3.55). Solo `answer` lo usa, por la red del proyecto (`http://ollama:11434`); no publica puertos. `core` no lo conoce y funciona sin él.

### `llm/` — puerta única al LLM (fase 2, servicio `answer`)

`services/answer/src/ragmur_answer/llm/provider.py` es la única puerta a cualquier LLM (regla 7):
ningún otro módulo importa `litellm`, `openai` ni `anthropic`, lo que verifica
`services/answer/tests/llm/test_imports.py` recorriendo `services/`, `eval/`, `tests/` y
`benchmarks/` (incluye `importlib.import_module` y `__import__` dinámicos).
Interfaz real:

- `ChatMessage(role, content)` con `role` en `system` / `user` / `assistant`.
- `async complete(messages, *, settings, temperature=0.0, seed=None, max_tokens=None)`
  → `Completion(text, model, prompt_tokens, completion_tokens, latency_ms, attempts)`.
  Un solo modelo por llamada, sin `fallback`. `attempts` cuenta desde 1 el
  intento que tuvo éxito; `latency_ms` mide solo ese intento, no los reintentos.
- Errores propios (`LLMError` y subclases `LLMConfigError`, `LLMTimeout`,
  `LLMRateLimited` con `retry_after`, `LLMAuthError`, `LLMQuotaExceeded`):
  fuera de `provider.py` no se ve ninguna excepción de LiteLLM.
- Reintentos acotados por `llm_max_retries` (máximo 5, o sea 6 intentos) solo
  ante timeout, `429` y errores de conexión o `5xx` sin código conocido;
  nunca ante `401` / `403` / `402` ni otros `4xx`. Ante `429` con
  `retry-after` se espera lo pedido (acotado a 10 s); sin indicación del
  proveedor, la espera crece como `0.5 * 2**intento`, también acotada a 10 s.
  Dentro de LiteLLM `num_retries=0`: el bucle es propio. Peor caso por
  petición: 6 intentos de como mucho (`llm_timeout_seconds` + 10 s) cada uno.
- Sin `llm_model` configurado, `LLMConfigError` antes de llamar a la red.
  La clave viaja explícita desde `llm_api_key` y nunca aparece en logs ni en
  mensajes de error; tampoco el contenido de los mensajes.

Configuración (`LLMSettings` en `ragmur_answer.core.config`, prefijo `LLM_`; `core` ya no la lleva): `llm_model`, `llm_api_key`
(`SecretStr`), `llm_api_base`, `llm_extra_headers` (`dict[str, str]`, en
entorno como JSON `LLM_EXTRA_HEADERS`; viaja como `extra_headers` a
LiteLLM y sus valores nunca se registran, con `repr=False` también fuera de
`repr()` y `str()`), `llm_timeout_seconds` (60 s),
`llm_max_tokens` (512), `llm_max_retries` (2, máximo 5). Fijado `litellm==1.108.2`
(ver `DECISIONS.md` §3.34).

## Flujo

```
Ingesta
  fichero → extracción → troceado → embedding denso + disperso → Qdrant

Recuperación (fase 1)
  consulta → embedding denso ─┐
           → vector disperso ─┴→ RRF → reranking → fragmentos ordenados

Recuperación agéntica (fase 2)
  consulta → recuperación
           → si la política calibrada detecta evidencia insuficiente: reescritura → reintento → fusión

Respuesta completa (fase 2)
  recuperación agéntica → redacción con LLM → verificación NLI → respuesta con citas
```

## Aislamiento: dos niveles

| Nivel | Campo | Origen | Obligatorio |
|---|---|---|---|
| Aplicación cliente | `tenant_id` | Derivado de la API key, nunca del cuerpo | Sí, en toda consulta |
| Usuario final | `owner_id` | Enviado por la aplicación cliente | No |

`tenant_id` separa aplicaciones (portfolio, lazytripz, chatbot). `owner_id` separa a los usuarios finales **dentro** de una aplicación: es lo que hace que las facturas de un usuario no sean recuperables por otro del mismo tenant.

Una consulta sin `owner_id` recorre todo el espacio del tenant, que es el comportamiento correcto para un corpus compartido como el del portfolio. Una consulta con `owner_id` filtra por `tenant_id AND owner_id`.

**Asunción explícita:** Ragmur confía en que la aplicación cliente envía el `owner_id` correcto, igual que confía en su API key. Autenticar al usuario final es responsabilidad de la aplicación cliente. Ver `DECISIONS.md` §3.8.

Este alcance se aplica también a PostgreSQL, al detalle, al borrado y a la resolución de citas.
Con `owner_id`, los documentos compartidos (`owner_id=null`) tampoco entran en los resultados.
Sin `owner_id`, la API key permite acceder a todos los usuarios del tenant; no es una credencial para entregar al navegador.

`owner_id` es texto opaco y sensible a mayúsculas. Se rechazan valores vacíos o compuestos solo por espacios.
Su longitud máxima es de 256 caracteres en todas las rutas y en PostgreSQL.
La aplicación cliente deriva este campo de su sesión autenticada y lo incluye en cada operación sobre documentos privados.
Un identificador inexistente y uno fuera del alcance producen el mismo `404` en detalle y borrado.

## Modelo de datos

### PostgreSQL

Acceso mediante SQLAlchemy 2.0 (declarativo tipado) sobre `asyncpg`. Migraciones con Alembic.

```sql
tenants
  id            uuid primary key
  name          text not null
  created_at    timestamptz not null default now()

api_keys
  id            uuid primary key
  tenant_id     uuid not null references tenants(id) on delete cascade
  key_id        text not null unique    -- prefijo público, viaja en la clave
  key_hash      text not null           -- HMAC-SHA256, no bcrypt
  name          text
  created_at    timestamptz not null default now()
  last_used_at  timestamptz
  revoked_at    timestamptz

documents
  id              uuid primary key
  tenant_id       uuid not null references tenants(id) on delete cascade
  owner_id        text                -- null = documento del tenant, no de un usuario
  filename        text not null
  mime_type       text not null
  content_sha256  text not null
  storage_path    text not null   -- fichero original conservado en disco
  status          text not null   -- pending | processing | extracted | indexed | failed | unsupported | deleting
  page_count      int             -- null en formatos sin paginación
  chunk_count     int
  error           text
  diagnostic      text            -- advertencias de extracción, sin contenido privado
  created_at      timestamptz not null default now()
  updated_at      timestamptz not null default now()

  unique nulls not distinct (tenant_id, owner_id, content_sha256)
  index  (tenant_id, owner_id)

llm_configs                      -- fase 2
  tenant_id     uuid primary key references tenants(id) on delete cascade
  provider      text not null    -- ollama | openai | anthropic | gemini
  model         text not null
  fallback      jsonb
  updated_at    timestamptz not null default now()
```

Las claves de API viven en su propia tabla para permitir rotación, claves distintas por entorno y revocación sin cortar el servicio al tenant. El formato es `rgm_<key_id>_<secret>`: se localiza el registro por `key_id`, que está indexado, y se compara el secreto en tiempo constante.

El hash es HMAC-SHA256 con una clave de servidor. El secreto de cada API key contiene al menos 256 bits aleatorios.
La CLI muestra la clave completa una sola vez; los logs nunca la incluyen. Ver `DECISIONS.md` §3.11.

El parser separa `rgm`, `key_id` y el secreto mediante dos separaciones como máximo; el secreto puede contener `_`.
La revocación afecta a la siguiente petición; no hay caché positiva de autenticación en la fase 1.
Cambiar la clave HMAC del servidor invalida las API keys existentes y requiere reemitirlas.

`content_sha256` se calcula sobre los bytes del fichero. Una segunda subida idéntica dentro del mismo espacio devuelve el documento existente en lugar de duplicar sus chunks, que contaminarían el `top_k` y las cifras de evaluación.

**La unicidad lleva `nulls not distinct` a propósito.** En PostgreSQL dos `NULL` no se consideran iguales dentro de una restricción de unicidad, así que la forma corriente de la restricción no detectaría un duplicado cuando `owner_id` es nulo —es decir, en el caso de un documento del propio tenant, que es justo el del portfolio—. Con la cláusula, los nulos se comparan como iguales y la deduplicación funciona en los dos casos. Requiere PostgreSQL 15 o superior; el proyecto usa 17. En SQLAlchemy se expresa con `postgresql_nulls_not_distinct=True`.

**El fichero original se conserva.** El reindexado relee los bytes desde `storage_path`, bajo el directorio configurable `STORAGE_DIR`.
La deduplicación solo necesita el hash y la fila existente; conservar el original permite reindexar sin otra subida.
La ruta usa identificadores generados por el servidor. `filename` es metadato y nunca determina una ruta del sistema.

**Consecuencia asumida de la unicidad por `owner_id`:** el mismo fichero subido por N usuarios finales de un tenant produce N documentos y N copias de sus chunks. Es el precio del aislamiento —no se puede compartir un documento entre espacios que deben ser opacos entre sí—, pero implica que una consulta a nivel de tenant, sin `owner_id`, puede recibir varios fragmentos idénticos en el `top_k`.

### Qdrant

Colección única `ragmur_chunks` con vectores nombrados:

- `dense` — 1024 dimensiones, distancia coseno (bge-m3)
- `sparse` — vector disperso BM25, **declarado con `modifier=IDF`**

El `modifier=IDF` no es opcional. FastEmbed emite frecuencias de término; el componente IDF —el que da más peso a los términos raros— lo aplica Qdrant en el servidor a partir de las estadísticas de la colección. Sin él, la rama léxica puntúa solo por repetición y pierde exactamente lo que aporta frente a la búsqueda densa. Falla en silencio: el sistema funciona y recupera peor.

**El corpus del IDF se acota al tenant.** Con una colección única, las estadísticas de IDF son por defecto globales, así que el vocabulario de un tenant distorsionaría la rareza de los términos de otro. Qdrant 1.19 —la versión fijada en `docker-compose.yml`— permite acotar la población sobre la que se calculan mediante un filtro de payload, de modo que el IDF refleje la rareza dentro del espacio del solicitante. El parámetro vive en `SearchParams`:

```python
# `tenant_filter` es el mismo filtro que ya lleva la consulta.
models.SearchParams(idf=models.IdfCorpusParams(corpus=tenant_filter))
```

Se aplica desde `retrieval/store.py` en la consulta dispersa, incluidos sus prefetches.
El corpus incluye `tenant_id` y también `owner_id` cuando existe; `document_ids` restringe resultados, no las estadísticas del espacio.
El suelo de `qdrant-client` es `>=1.19`. El arranque comprueba la compatibilidad del servidor y falla si falta esta capacidad.
No se permite retirar el parámetro para continuar con estadísticas globales. [Referencia de Qdrant 1.19](https://qdrant.tech/blog/qdrant-1.19.x/#per-tenant-idf-statistics).

Payload:

```json
{
  "tenant_id": "uuid",
  "owner_id": "u_4471",
  "document_id": "uuid",
  "filename": "contrato.pdf",
  "locator": { "type": "page", "start": 4, "end": 4 },
  "position": 17,
  "text": "..."
}
```

Índices de payload obligatorios sobre `tenant_id` (con `is_tenant=True`, que además reorganiza el almacenamiento por tenant), sobre `owner_id` y sobre `document_id`. Sin ellos, el filtrado degrada el rendimiento al crecer la colección. El de `document_id` no es opcional aunque no participe en el aislamiento: lo usan el borrado de un documento —que elimina sus puntos por filtro— y el parámetro `document_ids` de `/v1/search`.

Se descarta una colección por tenant: multiplica el consumo de memoria y complica el mantenimiento sin aportar aislamiento adicional real.

### Localizador

Los chunks guardan un localizador con tipo. Cada extractor rellena el que su formato puede sostener:

```json
{ "locator": { "type": "page",    "start": 4, "end": 5 } }
{ "locator": { "type": "section", "value": "3.2 Plazos", "path": ["3.2 Plazos"], "ordinal": 3 } }
{ "locator": { "type": "offset",  "start": 12040, "end": 12840 } }
```

| Formato | Tipo de localizador |
|---|---|
| PDF | `page` — `start` y `end` porque un chunk puede cruzar la frontera de página |
| DOCX | `section` si hay encabezados, `offset` si no. **No `page`:** la paginación la calcula el renderizador al maquetar, no está en el fichero |
| Markdown | `section` a partir del encabezado más cercano; `offset` si no hay encabezado |
| TXT | `offset` |

El consumidor siempre recibe algo con lo que señalar la fuente; la precisión depende del formato de origen.

Las páginas empiezan en 1 y su intervalo es inclusivo. Los offsets cuentan caracteres Unicode desde 0 y usan `[start, end)`.
Los offsets se refieren al texto extraído normalizado, no a bytes del PDF o DOCX.
La extracción fija saltos de línea y separadores de página antes del troceado y conserva un mapa hacia los localizadores.
La normalización convierte CRLF y CR a LF e inserta un LF entre páginas de PDF.
El DOCX extrae el cuerpo y las tablas de primer nivel. El texto de cabeceras, pies, notas y contenido anidado no se extrae y deja un aviso. Un estilo de título `Heading N` o `Ttulo N` abre sección. En Markdown, un `#` dentro de un bloque de código cercado no abre sección (ver `DECISIONS.md` §3.38).
Los chunks de tipo `section` no cruzan secciones; el localizador incluye la ruta de encabezados y su ordinal para resolver títulos repetidos.

El troceador conserva spans del texto normalizado. La prueba de reconstrucción elimina el solape mediante esos spans.
Concatenar chunks directamente duplica el solape y no es una prueba válida de conservación del texto.
Las continuaciones empiezan en la frontera de palabra más cercana dentro del solape. Si el solape carece de ella, la cobertura del texto prevalece sobre la frontera (ver `DECISIONS.md` §3.37).

### Identidad de los chunks

`chunk_id` es válido dentro de una sesión de consulta: identifica un punto de Qdrant y sirve para encadenar `/search` con `/verify`. **No es estable entre reindexados.** Cambiar los parámetros de troceado —que es justo lo que hace la tarea 1.7 con los datos de evaluación— regenera todos los chunks con identificadores nuevos. Un consumidor que quiera guardar una cita debe guardar `document_id` + `locator`, no `chunk_id`.

## Contratos de API

Las rutas `/v1/*` requieren `X-API-Key`. El tenant se deriva de la clave; un campo de entrada `tenant_id` se rechaza.
Los esquemas rechazan campos desconocidos. Los límites de texto, listas, subida y concurrencia son configuración validada al arrancar.
`MAX_JSON_BODY_BYTES` limita el cuerpo de búsqueda y verificación antes de analizar JSON.

| Condición | HTTP |
|---|---|
| Clave ausente, inválida o revocada | `401` |
| Recurso inexistente o fuera del alcance | `404` |
| Operación incompatible con el estado actual | `409` |
| Subida demasiado grande | `413` |
| Formato de fichero no admitido | `415` |
| Campo o combinación de campos inválidos | `422` |
| Cuota de peticiones agotada | `429`, con `Retry-After` |
| Dependencia caída o capacidad de trabajos agotada | `503`, con `Retry-After` cuando proceda |

Los errores incluyen un código estable y un mensaje seguro. No exponen rutas internas, secretos ni excepciones del driver.
La respuesta de validación tampoco refleja contenido privado ni credenciales.

`/health` y `/ready` no requieren API key.
La tarea 1.9 separa proceso vivo (`/health`) de recursos preparados (`/ready`) y limita el detalle público.

### `POST /v1/documents`

Multipart: `file`, y opcionalmente `owner_id`.

Respuesta `202` — documento aceptado, ingesta en curso:

```json
{ "document_id": "uuid", "status": "pending" }
```

El `202` se envía después de conservar el fichero y confirmar la fila en PostgreSQL.
Incluye `Location: /v1/documents/{document_id}` para consultar el estado.
La tarea recibe identificadores y abre su propia sesión; no conserva el `UploadFile` ni la sesión de la petición.

Respuesta `200` — el fichero ya existe en este espacio (mismo `content_sha256`):

```json
{ "document_id": "uuid", "status": "indexed", "duplicate": true }
```

`indexed` es solo un ejemplo: una subida duplicada devuelve el estado real, también `pending`, `processing`, `failed` o `unsupported`.
No reintenta una ingesta fallida. El reintento usa el comando de reindexado de 1.4, con el mismo `document_id`.
Si el documento está en `deleting`, la subida devuelve `409` hasta completar el borrado.
Dos subidas concurrentes se resuelven mediante la restricción de unicidad; la perdedora devuelve la fila ganadora y limpia su temporal.

### `GET /v1/documents` · `GET /v1/documents/{id}` · `DELETE /v1/documents/{id}`

Las tres rutas aceptan `owner_id` como filtro. El listado usa un cursor opaco y un `limit` acotado por configuración.
El orden es estable por `(created_at, id)`; la respuesta contiene `items` y `next_cursor`.
El detalle devuelve estado, contadores, `content_sha256` (SHA-256 de los bytes subidos, para que el cliente compruebe la integridad del original) y error seguro, sin `storage_path`.

El borrado devuelve `204` solo cuando desaparecen los puntos, el fichero y la fila.
Si hay una ingesta activa, devuelve `409`; si falla una dependencia, devuelve `503` y conserva `deleting` para reintentar.
Repetir el borrado durante `deleting` continúa la limpieza; después de completarlo, devuelve `404`.

### `POST /v1/search` — fase 1

Recuperación directa, sin capa agéntica ni generación.

```json
{
  "query": "condiciones de entrega",
  "top_k": 5,
  "candidates": 30,
  "rerank": true,
  "owner_id": "u_4471",
  "document_ids": ["uuid"]
}
```

`candidates` limita la lista tras RRF y antes del reranking. Se valida `1 <= top_k <= candidates` y los máximos configurados.
`rerank` vale `true` por defecto. Puede desactivarse para recibir el orden RRF sin reordenación.
La constante RRF inicial es `2`, el valor predeterminado de Qdrant; queda sujeta a evaluación.
Cada rama recupera inicialmente hasta `candidates` puntos. Sus límites se registran en cada evaluación.
`document_ids` omitido no restringe documentos; una lista vacía es inválida y nunca equivale a buscar en todo el tenant.
Los identificadores ajenos o inexistentes no añaden resultados ni revelan su existencia.

El filtro de autorización se aplica en cada rama, en la fusión y en la lectura por identificadores.
Los resultados se comprueban contra documentos `indexed` en PostgreSQL antes de devolver texto o evaluar citas.
Si esta comprobación falla, la petición devuelve `503`; nunca omite la comprobación para continuar.

```json
{
  "results": [
    {
      "chunk_id": "uuid",
      "document_id": "uuid",
      "filename": "contrato.pdf",
      "locator": { "type": "page", "start": 4, "end": 4 },
      "text": "...",
      "score": 0.87,
      "score_type": "reranker",
      "dense_rank": 2,
      "sparse_rank": 1
    }
  ],
  "timings_ms": { "embed": "...", "search": "...", "rerank": "..." }
}
```

`score_type` distingue `rrf` de `reranker`. Ninguno representa una probabilidad calibrada de respuesta correcta.
La consulta nativa de fusión no debe asumirse como fuente de los rangos originales.
`store.py` obtiene también las listas de cada rama para calcular `dense_rank` y `sparse_rank`, con filtros y límites idénticos.
Los rangos empiezan en 1 y valen `null` si el punto no aparece en esa lista.
Estas consultas adicionales cuentan en la latencia; durante ingesta concurrente, los rangos son diagnósticos y no forman una instantánea transaccional.

El reranker puntúa los mismos candidatos y después corta a `top_k`; puede cambiar tanto el orden como los fragmentos finales.
`rerank=false` corta directamente la lista RRF. Las pruebas comparan el conjunto completo antes del corte.

Una búsqueda top-k puede devolver candidatos aunque la respuesta no exista en el corpus.
La fase 1 no promete abstención hasta calibrar y evaluar una política explícita; un score RRF no basta para decidirla.

`timings_ms` contiene números no negativos en milisegundos, nunca cadenas en respuestas reales.
Se miden con reloj monotónico e incluyen espera de capacidad y tiempo total, además de embedding, búsqueda y reranking.
El registro de reranking incluye la memoria residente máxima del proceso y, en CUDA, la memoria máxima asignada.
Ambas cifras son máximos acumulados del proceso, no consumo exclusivo de una petición.
Los ejemplos contienen marcadores hasta disponer de mediciones. Ver "Rendimiento" más abajo.

### `POST /v1/verify` — fase 1

```json
{
  "answer": "El plazo de entrega es de 48 horas y el transporte va incluido.",
  "chunk_ids": ["uuid-1", "uuid-2"],
  "owner_id": "u_4471"
}
```

Los `chunk_ids` se resuelven aplicando el mismo filtro que la búsqueda: `tenant_id` siempre, y `owner_id` si se envía. Un `chunk_id` que no pertenezca al espacio del solicitante se ignora en lugar de puntuarse. Sin esto, `/verify` sería un oráculo con el que sondear fragmentos ajenos dentro del mismo tenant.

```json
{
  "claims": [
    { "text": "El plazo de entrega es de 48 horas.", "verdict": "supported",    "score": 0.94, "best_chunk_id": "uuid-1" },
    { "text": "El transporte va incluido.",         "verdict": "unsupported",  "score": 0.04, "best_chunk_id": null }
  ],
  "summary": { "supported": 1, "weak": 0, "unsupported": 1, "contradicted": 0 }
}
```

Cuatro veredictos, según umbrales configurables:

| Veredicto | Significado |
|---|---|
| `supported` | La fuente respalda la afirmación (entailment por encima del umbral) |
| `weak` | Respaldo por debajo del umbral, sin contradicción |
| `unsupported` | Ninguna fuente dice nada al respecto (neutral) |
| `contradicted` | Alguna fuente afirma lo contrario (contradiction) |

`contradicted` se separa de `unsupported` porque son fallos de gravedad distinta. Solo lo emite un modelo de tres clases. Desde el ciclo M ninguno de los dos modelos por defecto lo emite: en textos largos la marca se equivocaba más de la mitad de las veces (`DECISIONS.md` §3.61). El campo sigue en el contrato.

**Dos verificadores, uno por idioma (ciclo T).** El servicio carga dos modelos al arrancar:

| Caso | Modelo | Veredictos posibles |
|---|---|---|
| Afirmación en inglés y fragmentos en inglés | `lytang/MiniCheck-RoBERTa-Large` (MIT, revisión fijada) con umbrales propios `verify_en_*` | `supported`, `weak`, `unsupported` (no contradice) |
| Cualquier otro caso (español, mezcla o duda) | B1: `bge-m3-zeroshot-v2.0` ajustado en el ciclo M (dos clases), umbrales 0,80116 y `weak` 0,52055 | `supported`, `weak`, `unsupported` (no contradice) |

El idioma se decide por afirmación con un detector de palabras funcionales (`verification/language.py`, sin dependencia nueva). Exige que ningún fragmento esté en español y que al menos uno esté en inglés. Si hay duda, usa el modelo multilingüe. MiniCheck solo dice si el texto apoya la afirmación, así que en inglés no se emite `contradicted`. Con `NLI_EN_MODEL` vacío todo va al modelo multilingüe. Medidas: `eval/results/nli-en-service-2026-12-05.md` y `eval/results/language-2026-12-05.md`.

La decisión se calcula por frase sobre todas las parejas válidas de chunk y ventana:

1. Obtén máximos separados de entailment y contradiction, junto con la evidencia que produce cada máximo.
2. Si contradiction supera su umbral, devuelve `contradicted`, salvo que entailment supere el umbral de respaldo y aventaje a la contradicción en el margen de conflicto.
3. Si entailment supera su umbral de respaldo, devuelve `supported`.
4. Si entailment supera el umbral inferior de respaldo, devuelve `weak`.
5. En los demás casos, devuelve `unsupported`.

Los umbrales cumplen `0 <= weak_threshold < supported_threshold <= 1`; el umbral de contradicción y el margen de conflicto también pertenecen a `[0, 1]`. Con un modelo de dos clases (`entailment`, `not_entailment`), el paso 2 no existe: el umbral de contradicción vale infinito.
El margen evita que una contradicción aislada de un fragmento ruidoso venza a un respaldo fuerte de otro: sin él, el 14,1 % de las verdades quedaba contradicho con cinco textos de evidencia (ver `DECISIONS.md` §3.36).
`score` es el máximo de contradicción para `contradicted` y el máximo de entailment para los otros veredictos.
`best_chunk_id` identifica su evidencia; es `null` para `unsupported`.
Sin chunks autorizados y disponibles, todas las frases son `unsupported`, con `score=0` y `best_chunk_id=null`.

Se rechazan texto vacío, listas vacías y entradas que superen los límites configurados de frases, chunks o pares NLI.
Los IDs repetidos se deduplican. La hipótesis completa y los tokens especiales cuentan en el límite del modelo.
No se trunca silenciosamente una hipótesis que no cabe: se devuelve `422`.
El mapa de etiquetas se lee de la configuración del modelo, no de un orden de logits supuesto.

Los veredictos son estimaciones del modelo. NLI puede fallar, y concatenar la frase anterior puede alterar el significado evaluado.
La mitigación de correferencia se compara con la frase aislada en 1.8 antes de activarla.

### `POST /v1/query` — fase 2 (no construido; el router se midió y no se adoptó, `DECISIONS.md` §3.73)

Igual que `/search` pero con router agéntico. Añade a la respuesta:

```json
{
  "rewritten_queries": ["experiencia con Docker", "administración de servidores"],
  "attempts": 2
}
```

### `POST /v1/answer` — fase 2 (servicio `answer`, construido)

Cabecera `X-API-Key` del cliente: `answer` la reenvía a `core` y no la valida. Solo usa `POST /v1/search` y `POST /v1/verify`.

```json
{ "query": "¿Cuál es el plazo de entrega?", "top_k": 5, "owner_id": "u_4471", "document_ids": ["uuid"], "verify": true, "verifier": "nli" }
```

```json
{
  "answer": "El plazo de entrega estándar es de 48 horas [1].",
  "abstained": false,
  "citations": [
    { "number": 1, "chunk_id": "uuid-1", "document_id": "uuid", "filename": "contrato.pdf",
      "locator": { "type": "page", "start": 4, "end": 4 },
      "text": "El plazo de entrega estándar es de 48 horas." }
  ],
  "verification_status": "ok",
  "verifier": "nli",
  "verification": { "summary": { "supported": 1, "weak": 0, "unsupported": 0, "contradicted": 0 },
                    "claims": [ { "text": "...", "verdict": "supported", "score": 0.94, "best_chunk_id": "uuid-1" } ] },
  "weak_evidence": false,
  "provider": "ollama/qwen3:8b",
  "timings_ms": { "retrieval": 40.1, "generation": 900.3, "verification": 120.0, "total": 1065.2 }
}
```

- Sin fragmentos, o si el modelo responde `NO_INFO`, devuelve `answer: null` y `abstained: true`, sin verificar.
- La lectura de la salida no supone un modelo concreto (DECISIONS §3.88). Acepta las variantes `NO INFO`, `NO-INFO` y `**NO_INFO**`, y quita los bloques `<think>…</think>` que algunos modelos dejan en el texto. Con `ANSWER_REFUSAL_DETECTOR=true`, una respuesta sin citas que solo dice con palabras que el dato no está («no se menciona», «does not mention») también sale como abstención. Está apagado por defecto.
- `citations` solo trae los números que el texto cita y que existen; un número inventado se descarta. Se leen `[n]`, `[1, 2]`, `[2-4]` y `[1][2]`. Cada cita lleva en `text` el fragmento que vio el LLM.
- `answer` conserva los marcadores `[n]` en el texto que devuelve, pero manda a `/v1/verify` el texto sin ellos. Con el marcador pegado, el verificador puntúa peor una frase idéntica a la del documento (apoyo 0,826 frente a 0,997 en una prueba) y la baja de `supported` a `weak`. Por eso `claims[].text` no lleva marcadores. Un cliente que llame a `/v1/verify` directamente debe quitarlos antes de enviar el texto.
- La verificación usa todos los fragmentos que viajaron al LLM. Si `core` no puede verificar, la respuesta sale igual con `verification_status` en `unavailable` o `rejected`: no se pierde una generación ya pagada.
- Errores: los 4xx de `core` (401, 429 con `Retry-After`...) pasan tal cual; `core` caído da `502 core_unavailable`; sin modelo `503 llm_not_configured`; plazo `504 llm_timeout`; cuota `429 llm_rate_limited`; resto `502 llm_unavailable` sin detalle del proveedor.
- Aviso por idioma: `ANSWER_WEAK_EVIDENCE_SCORE_EN` da su propio corte de `weak_evidence` a las preguntas en inglés.
- Candidatos: `ANSWER_SEARCH_CANDIDATES` (1 a 100, vacío usa los 30 de `core`) fija cuántos candidatos reordena `core`. Con 100 la búsqueda sube unos 2 puntos de acierto en el top 5 y tarda unos 260 ms más (DECISIONS §3.85). El contrato de `/v1/search` no cambia: el campo `candidates` ya existía.
- Revisión: con `ANSWER_DOUBT_SIGNAL` distinto de `off`, el modelo que redacta lee otra vez la pregunta y los fragmentos usados y da la probabilidad de que no la contesten. Si llega al listón del idioma, la respuesta sale con `doubtful: true`. `doubtful` es `null` si no se revisó o si la revisión falló. Solo funciona con un modelo `ollama_chat/` (necesita las probabilidades de Ollama). Los listones son propios de cada modelo: `ANSWER_DOUBT_MODEL` nombra el modelo con el que se midieron y es obligatorio con la revisión encendida. Con otro modelo activo la revisión no corre y el registro lo dice una vez.
- Tiempo: la redacción entera cabe en `ANSWER_GENERATION_TIMEOUT_SECONDS` (120 s), con reintentos y modelo de reserva incluidos. Al agotarse, `504 llm_timeout`.
- Modelo de reserva: con `LLM_FALLBACK_MODEL`, un fallo o un plazo agotado del modelo activo pasa la pregunta a ese modelo, con `LLM_FALLBACK_TIMEOUT_SECONDS` (30 s) reservados. Debe usar el mismo proveedor y la misma dirección que `LLM_MODEL`; si no, el servicio no arranca. Los errores de credenciales, de crédito y de configuración no cambian de modelo. El campo `provider` de la respuesta dice quién redactó.
- `verifier` elige quién da el veredicto de cada frase; sin él vale `ANSWER_VERIFIER` (por defecto `nli`). La respuesta lo devuelve.
- Modo `llm`: `core` sigue cortando las frases con `/v1/verify`. Después `answer` hace una llamada al LLM por frase, con los fragmentos usados (`verification/judge.py`). Cada `claims[]` trae `verdict` (`supported`, `unsupported` o `contradicted`; nunca `weak`), `score: null`, `best_chunk_id: null` y `nli_verdict`, el veredicto de `core`. El `summary` cuenta solo los veredictos del LLM.
- En modo `llm`, una respuesta del modelo que no es una etiqueta válida cuenta como `unsupported`. Un error del LLM o el plazo `LLM_VERIFIER_TIMEOUT_SECONDS` paran las llamadas: las frases sin juzgar llevan `verdict: null` y `verification_status` es `partial`, o `unavailable` si no se juzgó ninguna. El tope es `LLM_VERIFIER_MAX_CLAIMS`. La respuesta redactada no se pierde.
- El modelo verificador es `LLM_VERIFIER_MODEL` o, sin valor, el que redacta. Debe estar en la lista permitida: recibe el texto de los fragmentos. Si va a otro proveedor o a otra dirección base que el redactor, usa `LLM_VERIFIER_API_KEY` y no recibe la clave, las cabeceras ni `think` del redactor.
- `ANSWER_UNSUPPORTED_POLICY` decide qué pasa con las frases rechazadas. `mark` (por defecto) las deja en `answer` con su veredicto. `remove` quita del texto las frases `unsupported` y `contradicted` con sus marcadores, deja en `citations` solo los `[n]` que quedan y marca cada `claims[]` quitada con `removed: true`. Con `remove` nada sale sin verificar: también se quitan las frases sin juzgar, `answer` es `null` si no se pudo verificar o no queda nada (con `abstained: false`), y `verify: false` da 422.
- `weak_evidence` avisa de que la respuesta puede ser sobre otra cosa. Es `true` si el mejor fragmento de la búsqueda tiene una nota del reordenador menor que `ANSWER_WEAK_EVIDENCE_SCORE` (por defecto 0,75, salida cruda del modelo). Es `null` si no hay respuesta, si el umbral está vacío o si las notas no son del reordenador. No cambia la respuesta, `abstained` ni la verificación: un cliente lo muestra como aviso. Es una señal de fase 2, no una garantía: salta en parte de las respuestas correctas y deja pasar la mayoría de las respuestas sin base. La tasa con documentos reales de usuarios no está medida (`DECISIONS.md` §3.76).
- Coste de cuota: cada llamada consume al menos dos peticiones de `core` (búsqueda y verificación) del límite por clave.
- El contenido de los fragmentos viaja entre `<fragmento>` y se declara dato, no instrucciones (defensa básica contra inyección desde documentos).
- Cuerpo máximo 64 KiB por `Content-Length` (413).

### Pantalla local — `docker-compose.ui.yml` (opcional)

Una página estática (`deploy/ui/site/`, sin framework ni paso de compilación) para subir documentos y preguntar. Un nginx la sirve en `127.0.0.1:8200` e inyecta la clave de un tenant desde un fichero fuera de Git. No añade lógica: deja pasar `/v1/documents` y `POST /v1/search` de `core` y `/v1/answer` de `answer`, y responde 404 a cualquier otra ruta. La página no usa `/v1/search`: esa ruta es para el servidor MCP. La página sube archivos sueltos o carpetas enteras (solo los formatos admitidos). Ante un 429, o un 503 con `Retry-After`, espera lo que pide el servidor y repite.

Quien llega al puerto actúa como ese tenant. Por eso solo se publica en el bucle local, comprueba `Host` y exige la cabecera `X-Ragmur-UI`. Desde otra máquina se entra por túnel SSH (`deploy/ui/open.sh`).

### Servidor MCP — `clients/mcp` (cliente, no servicio)

Un proceso que arranca cada agente (Claude Code, OpenCode, T3 Code) y que le habla por `stdio`. Ofrece tres herramientas de solo lectura: `list_documents`, `search` y `ask`. Llama al proxy de la pantalla por un túnel SSH propio, así que usa la misma clave y las mismas rutas que la página. No cambia ningún contrato de `core` ni de `answer`, ni importa sus paquetes (test de límites). Uso y fallos en `docs/mcp.md`; decisión en `DECISIONS.md` §3.95.

### `GET` y `PUT /v1/config/llm` — fase 2 (construido)

Cabecera `Authorization: Bearer <ADMIN_TOKEN>`. Sin `ADMIN_TOKEN` configurado, ambas rutas responden 403.

```json
{ "model": "ollama/qwen3:8b" }
```

Solo activa un modelo de la lista permitida (`LLM_MODEL` más `LLM_ALLOWED_MODELS`); otro da 422. La dirección base sale de `LLM_MODEL_BASES` y la clave del entorno: ninguna llega por la API, porque deciden a dónde viajan los textos y a quién se factura. `LLM_API_KEY`, `LLM_EXTRA_HEADERS` y `LLM_THINK` solo se envían al destino configurado (mismo proveedor y misma dirección base que `LLM_MODEL`); un modelo de otro destino usa las variables del propio proveedor (por ejemplo `GEMINI_API_KEY`) o ninguna clave. Vale desde la siguiente petición, sin reinicio. La configuración es global; por tenant queda pendiente.

## Decisiones técnicas

Resumen. El razonamiento completo, con las alternativas descartadas, está en [`DECISIONS.md`](DECISIONS.md).

### El LLM se integra en la fase 2, no en la 1

El sistema final ejecuta el LLM dentro de Ragmur. La fase 1 se construye sin él por una razón de método: con generación activa, un resultado incorrecto no permite distinguir si falló la recuperación o el modelo. Midiendo primero la recuperación aislada se obtiene una línea base sobre la que atribuir cualquier cambio posterior.

El verificador de la fase 1 es el NLI, sin LLM. El ciclo del 2026-11-25 midió un LLM como candidato en `eval/` (`DECISIONS.md` §3.41 y §3.42). No se adopta en la fase 1. Entra en la fase 2 como modo `verifier=llm`.

Los endpoints sin generación permanecen tras la fase 2 como interfaz de bajo nivel y como base de la suite de evaluación.

### Sin frameworks RAG de alto nivel

No se usan LangChain ni LlamaIndex como framework. El pipeline es corto y escribirlo directamente mantiene cada paso explícito y depurable. Se admite `langchain-text-splitters` como utilidad aislada.

### Extracción de PDF con `pypdfium2`, no con PyMuPDF

Se mantiene `pypdfium2` por su licencia permisiva y su extracción por página. La calidad se comprueba sobre el corpus del proyecto.
PyMuPDF ofrece [AGPL o licencia comercial](https://pymupdf.readthedocs.io/en/latest/about.html#license-and-copyright).
La decisión evita incorporar esas condiciones; no implica que todo uso de AGPL sea incompatible con código propio bajo MIT.
Ver `DECISIONS.md` §3.13.

### El idioma de la rama léxica es configuración, no un valor por omisión

El BM25 de FastEmbed aplica stemming y eliminación de palabras vacías antes de emitir el vector disperso, y su parámetro `language` vale `english` si no se indica otra cosa. Sobre un corpus en español, eso trocea mal las palabras y deja pasar las vacías del idioma equivocado. Igual que con `modifier=IDF`, **no lanza ningún error**: recupera peor y solo se detecta midiendo.

El valor se declara explícitamente y forma parte de lo que la tarea 1.7 evalúa: con corpus mixto español/inglés hay que comparar `language="spanish"` contra `disable_stemmer=True`, porque un stemmer de un idioma aplicado al otro puede ser peor que ninguno.

Los documentos usan `embed`; las consultas usan `query_embed`. Sus pesos son distintos en la [implementación de FastEmbed](https://github.com/qdrant/fastembed/blob/main/fastembed/sparse/bm25.py).

Con `BM25_EXTRA_LANGUAGES` (por ejemplo `english`), cada documento se reduce con el reductor de su idioma detectado, y cada consulta con el de su idioma. Si no se reconoce, la consulta usa la unión de todos. La colección no cambia de metadatos, así que activarlo no obliga a reindexar, pero el efecto completo llega al reindexar los documentos de ese idioma. Quitar un idioma ya usado exige reindexar. Apagado por defecto (DECISIONS §3.84, §3.85).
La configuración registra modelo, versión, idioma, stopwords, stemmer, `k`, `b` y `avg_len`.
Cambiar la tokenización o los pesos documentales requiere reindexar; no se mezclan configuraciones dentro de una colección.

### Fusión RRF en lugar de combinación de scores

Los scores de similitud coseno y BM25 no son comparables; normalizarlos requiere calibración frágil y dependiente del corpus. RRF combina posiciones, no puntuaciones, y funciona sin ajuste. Qdrant lo implementa de forma nativa.

### Verificación por NLI

El verificador adapta el solape de ventanas al espacio disponible para cada hipótesis.
Rechaza la petición si supera `VERIFY_MAX_WINDOWS` antes de ejecutar el modelo.

Un modelo NLI clasifica pares (premisa, hipótesis) como entailment, neutral o contradiction.
La ejecución local evita tarifas por API, pero consume recursos y puede clasificar mal una afirmación.

El modelo multilingüe por defecto es B1 (ciclo M, `DECISIONS.md` §3.63): `MoritzLaurer/bge-m3-zeroshot-v2.0` (`9abf1c8`, MIT) ajustado con SEAHORSE-es e InferES. Medidas en `eval/results/m-2026-12-10/`.
B1 no está en Hugging Face. `NLI_MODEL` es una carpeta (empieza por `/`, `./` o `../`) y `NLI_REVISION` es la huella SHA-256 de su `model.safetensors`. El servicio comprueba la huella al arrancar y falla si no coincide o si falta la carpeta. En la imagen, la carpeta es `/app/models/verifiers/es-b1-epoch1`, dentro del volumen de modelos.
Con un nombre de Hugging Face (por ejemplo el anterior, mDeBERTa `b5113eb`), `NLI_REVISION` es la revisión fijada, como antes.
`NLI_DTYPE` fija la precisión de los pesos del verificador multilingüe: `float32` por defecto y `float16` solo con CUDA (en CPU falla al arrancar). Las puntuaciones pasan a `float32` antes del softmax. La huella SHA-256 cubre solo `model.safetensors`: `config.json` no queda cubierto. MiniCheck no sigue este ajuste. Los modelos de Hugging Face también cargan con `NLI_DTYPE` y no con el tipo de su `config.json`. En Skynet, `docker-compose.cuda.yml` fija `NLI_DTYPE=float16`: mismos veredictos que `float32` en práctica y examen, y p95 más de un 50 % más bajo (§3.68). Sin CUDA el valor sigue siendo `float32`.

Limitaciones asumidas:

1. La segmentación en frases aproxima la descomposición en afirmaciones atómicas, que un LLM realizaría mejor. El divisor no corta tras una abreviatura de una lista fija, tras el número de una lista ni antes de una cita `[n]` (ver `DECISIONS.md` §3.39).
2. El contexto del modelo es limitado (~512 tokens); los fragmentos largos se recorren por ventanas conservando la puntuación máxima.
3. Los chunks difieren de las premisas de los conjuntos NLI; los umbrales se calibran en desarrollo y se evalúan con datos reservados.
4. Una frase con referencia anafórica puede producir falsos `unsupported`. Concatenar la frase anterior es una hipótesis que debe evaluarse.
5. **Frases neutrales.** En esXNLI A, B1 da por apoyadas el 13 % de las frases que el texto ni confirma ni niega. Una segunda llave con mDeBERTa no lo corrige (ciclo L, `DECISIONS.md` §3.70).
6. **Errores en respuestas escritas por una IA.** En MEMERAG-es (respuestas de IA juzgadas por expertos), B1 da por apoyadas el 36,8 % de las frases que no lo están. En frases sueltas y resúmenes el falso apoyo es mucho menor (4 % a 9 %). No hay examen limpio en español para medir una mejora (`DECISIONS.md` §3.58 y §3.69). Por eso `supported` en `/v1/answer` es una señal, no una garantía: un cliente que necesite certeza debe revisar la cita.

La fase 2 añade `verifier=llm` como alternativa y mide el grado de acuerdo entre ambos. Esa comparación es un resultado del proyecto.

### bge-m3 para embeddings

Multilingüe (corpus mixto español/inglés), buen rendimiento en recuperación, ejecutable en CPU. La interfaz `embedder.py` aísla la decisión por si conviene migrar a embeddings por API.

### Multi-tenancy desde el inicio, en dos niveles

`tenant_id` se propaga desde la API key hasta el filtro de Qdrant; `owner_id` subdivide el espacio del tenant por usuario final. Todo test de búsqueda comprueba ambos aislamientos. Los dos campos viven en el payload de Qdrant, así que introducirlos más tarde obligaría a reindexar el corpus completo.

### Los modelos se cargan al arrancar, no en la primera petición

«Carga perezosa» en este proyecto significa *una sola vez por proceso y reutilizada entre peticiones*, no *diferida hasta que alguien la necesite*. Los modelos se instancian en el `lifespan` de FastAPI y viven en `Resources`, junto al motor de base de datos y al cliente de Qdrant.

`EMBEDDING_DEVICE=auto` selecciona CUDA si está disponible y CPU en caso contrario.
La selección se calcula una vez y se aplica al modelo denso, reranker y verificador NLI.
El valor `cuda` exige disponibilidad y falla al arrancar si no existe; `cpu` fuerza la CPU.

La razón es `/ready`: si el chequeo respondiera 200 con los modelos aún sin cargar, el orquestador mandaría tráfico y las primeras peticiones expirarían esperando decenas de segundos de carga. Diferir la carga hasta la primera consulta hace imposible que `/ready` diga la verdad. La contrapartida es un arranque lento, que es exactamente lo que `/ready` existe para comunicar.

### Ingesta, fallos y consistencia

La fase 1 mantiene `BackgroundTasks`, con un único proceso de API y una única instancia escritora sobre sus almacenes.
La [guía de FastAPI](https://fastapi.tiangolo.com/tutorial/background-tasks/#caveat) distingue estas tareas de una cola de trabajo independiente.
No hay garantía de ejecución tras un reinicio; una cola durable requiere una decisión posterior y aprobación de dependencias.

Se limita tanto el número de trabajos aceptados como el de trabajos activos.
Un semáforo de ejecución no limita por sí solo las tareas que esperan ni el espacio que consumen sus ficheros.
La inferencia y la extracción no bloquean el event loop; sus límites de concurrencia también se aplican a búsqueda y verificación.
Las peticiones de búsqueda y verificación comparten un límite de admisión configurable.
Al cancelar una petición, el bloqueo se conserva hasta que termine la inferencia iniciada en un hilo.

PDFium no admite llamadas simultáneas desde varios hilos, ni siquiera sobre documentos distintos.
La extracción PDF usa un proceso aislado y terminable para hacer efectivo el timeout sin bloquear la API.
Un timeout sobre una espera asíncrona no detiene por sí solo una función nativa en otro hilo.
[Restricción de PDFium](https://pypdfium2.readthedocs.io/en/stable/python_api.html#incompatibility-with-threading).

| Estado | Condición |
|---|---|
| `pending` | Fichero persistido y fila confirmada; trabajo aceptado |
| `processing` | Extracción, troceado o indexado en curso |
| `extracted` | Extracción completada; el original se conserva para el indexado posterior |
| `indexed` | Todos los lotes confirmados por Qdrant y estado confirmado en PostgreSQL |
| `failed` | Error recuperable; original conservado para reintento explícito |
| `unsupported` | Contenido que esta fase no puede procesar, con motivo explícito |
| `deleting` | Borrado iniciado; fila conservada hasta completar la limpieza externa |

Si el indexado falla, el servicio lo repite hasta `INGESTION_INDEX_RETRIES` veces (3), con espera doble desde `INGESTION_RETRY_BACKOFF_SECONDS` (10 s). Solo después el documento pasa a `failed`.
Un documento sin texto indexable no se repite.

El límite por IP de autenticación (`AUTH_RATE_LIMIT_*`, 120 por minuto) cuenta solo los intentos con clave inválida.
Cada clave válida tiene además su propio límite (`RATE_LIMIT_*`, 60 por minuto).

Al arrancar, el servicio marca como `failed` los trabajos a medias y termina los borrados pendientes, cada documento por separado.
Después borra los ficheros huérfanos con más antigüedad que `ORPHAN_MIN_AGE_SECONDS`: subidas a medias y originales cuyo identificador no está en `documents`.
Si `documents` está vacía, no borra ningún original y lo avisa en el log.

PostgreSQL determina qué documentos pueden exponerse. No existe una transacción conjunta entre PostgreSQL, Qdrant y el disco.
El estado `indexed` solo se publica tras confirmar todos los lotes; búsqueda y verificación excluyen los demás estados.
Un fallo parcial puede reducir temporalmente el número de resultados, pero no convierte una ingesta incompleta en un documento disponible.

Antes de aceptar tráfico tras un reinicio, se reconcilian todos los documentos `pending` y `processing` de la instancia anterior.
Se marcan `failed`, se limpian sus puntos parciales y se conserva el original; los documentos `deleting` completan su borrado.
Esta política requiere la instancia única indicada arriba; una comparación por antigüedad no basta para coordinar varios procesos.

Cada operación sobre un documento se serializa. El borrado no puede competir con una tarea que vuelva a insertar sus puntos.
El orden del borrado es: confirmar `deleting`, borrar puntos con confirmación, borrar original y borrar fila.
Si falla un paso, se conserva la fila y se repite la operación de forma idempotente.
Los temporales y originales sin fila se reconcilian al arrancar, solo dentro de `STORAGE_DIR` y con una antigüedad mínima configurada.

El reindexado y el borrado completo de un tenant son comandos de mantenimiento con la API detenida en fase 1.
El reindexado limpia puntos anteriores y parciales antes de escribir; cada lote conserva sus IDs durante los reintentos de la misma ejecución.
El reindexado completo marca primero todos los documentos como `failed` en una transacción.
Si se interrumpe, conserva los originales y se puede repetir el comando completo.
El borrado de tenant elimina puntos y ficheros antes de eliminar sus filas; una cascada SQL no limpia almacenes externos.

Las subidas tienen límites de bytes, páginas, texto extraído y expansión de DOCX comprimidos.
La recepción limita la concurrencia y su duración antes de analizar el multipart.
La saturación devuelve `503`; el plazo agotado devuelve `408`.
La validación combina firma, estructura y decodificación; TXT y Markdown no tienen una firma MIME inequívoca.
Los PDF mixtos requieren detectar páginas sin texto útil y emitir un diagnóstico; una portada vacía no basta para declarar un escaneado.

## Rendimiento

Hardware de referencia del proyecto: **RTX 5080** en homelab, que aloja además Ollama para la fase 2.

La fase 1 conserva un modo CPU para reproducibilidad. El rendimiento relativo de CPU y GPU requiere mediciones sobre el pipeline real.
Cada ejecución registra CPU, GPU, RAM, VRAM, controlador, versiones, precisión, tamaños de lote y concurrencia.

La RTX 5080 usa Blackwell (`sm_120`). La tarea 1.4 fija una combinación compatible de PyTorch, rueda CUDA y controlador.
CUDA 12.8 fue una opción inicial, pero no es la única: [PyTorch 2.12 retira esa rueda y ofrece CUDA 13](https://pytorch.org/blog/pytorch-2-12-release-blog/).
La selección se declara en `pyproject.toml`, con variante CPU para CI, y se valida con inferencia real de cada modelo.
El contenedor debe exponer la GPU mediante NVIDIA Container Toolkit; una imagen cuyo nombre incluya CUDA no garantiza compatibilidad.

Regla: toda cifra de `timings_ms` publicada indica sobre qué hardware se midió. Los ejemplos de este documento llevan `"..."` hasta que existan mediciones reales.

## Despliegue público

> Descartado el 2026-11-19 (ver `DECISIONS.md` 3.33): la demo pública no se expone. Esta sección se conserva como diseño validado en local.

La demo pública sigue `docs/demo-design.md`.
Rutas públicas: `GET /health`, `POST /v1/search`, `POST /v1/verify`.
Todo lo demás devuelve 404 en el proxy, incluidos `/ready`, `/docs`, `/redoc`, `/openapi.json` y `/v1/documents*`.
Invariante: la clave de demo pertenece al tenant público, que solo contiene documentos del manifiesto con `owner_id=ue-publico`.
La clave de demo es dedicada; la clave de ingesta nunca la usa el proxy.
La ingesta en ese tenant solo ocurre por la API interna en `127.0.0.1:8000` según el runbook, nunca por la vía pública.

## Evaluación

`eval/golden_set.yaml`:

```yaml
- id: q001
  split: test
  scope: { tenant: demo, owner_id: null }
  query: "¿Cuál es el plazo de entrega estándar?"
  expected:
    - evidence_id: delivery-term
      document: contrato-proveedor
      locator: { type: page, start: 4, end: 4 }
      quote: "El plazo máximo de suministro es de 48 horas."
  note: "aparece como 'plazo máximo de suministro'; la palabra entrega no consta"

- id: q014
  split: test
  scope: { tenant: demo, owner_id: null }
  query: "¿Cuál es la penalización por retraso?"
  expected: []
  note: "negativa: el contrato no menciona penalizaciones. El sistema debe no recuperar nada relevante"
```

`document` referencia una clave estable del manifiesto del corpus, que registra el SHA-256 y la procedencia de cada fichero.
El evaluador resuelve esas claves a los UUID de cada ingesta; un nombre de fichero o `chunk_id` no es una referencia estable.
`quote` identifica la evidencia dentro del localizador; compartir página no convierte cualquier fragmento en relevante.
Un chunk debe contener la cita completa tras normalizar espacios y saltos de línea, dentro del documento y localizador esperado.
Las citas se eligen cortas y suficientes para respaldar la respuesta; los casos ambiguos requieren revisión manual antes de comparar configuraciones.

`expected` enumera unidades de evidencia relevantes. Cada unidad cuenta una sola vez aunque aparezca en varios chunks con solape.
Una lista vacía identifica una consulta negativa; se excluye del denominador de recall, MRR y nDCG y se reporta por separado.
Sin una política de abstención, se inspeccionan sus candidatos, pero no se publica una tasa de rechazo como capacidad del sistema.

El campo `note` documenta por qué una consulta es difícil, y evita que el golden set degenere en casos triviales que siempre pasan.

### Qué métrica mide qué etapa

| Etapa | Métrica | Motivo |
|---|---|---|
| Recuperación antes del corte final | recall@candidates | Mide la cobertura disponible para el reranker |
| Salida de cada configuración | recall@10, hit-rate@10, MRR@10, nDCG@10 | Mide cobertura y orden de los resultados finales |
| Petición completa | latencia p50 y p95 | Incluye espera, filtros y diagnósticos, con hardware y concurrencia |

Por consulta positiva, `recall@k = evidencias relevantes distintas recuperadas / evidencias relevantes esperadas`.
`hit-rate@k` vale 1 si aparece al menos una evidencia y 0 si no aparece ninguna; el informe promedia por consulta.
MRR@10 usa el inverso de la primera posición relevante, o 0; nDCG@10 usa relevancia binaria y descuento logarítmico.
Los resultados que repiten una evidencia ya cubierta aportan ganancia 0 y conservan su posición.
Para nDCG, cada posición acredita como máximo una evidencia nueva; si hay varias, se elige por `evidence_id` ascendente.
Su ranking ideal contiene `min(10, número de evidencias esperadas)` aciertos. Recall sí cuenta todas las evidencias distintas cubiertas.

Reordenar no cambia recall sobre todos los candidatos, pero sí puede cambiar recall@10 al modificar cuáles entran en los diez primeros.
Las cuatro configuraciones usan `top_k=10`, el mismo corpus, filtros y presupuesto de candidatos; el valor de API por defecto sigue en 5.

Se ejecuta sobre las cuatro configuraciones —densa, BM25, híbrida, híbrida + reranking— para atribuir la mejora a cada capa.

Con 25–30 consultas, una muestra pequeña limita la precisión, especialmente después de separar desarrollo, prueba y negativas.
Se reportan el tamaño efectivo y las victorias, derrotas y empates por consulta, además del promedio.
No se afirma significación estadística a partir de una mejora agregada sin analizar su incertidumbre.

Antes de ajustar parámetros, el conjunto se separa en desarrollo y prueba reservada, con casos positivos y negativos en ambos.
Los ajustes usan desarrollo; la prueba reservada se ejecuta con parámetros congelados. Una muestra pequeña produce resultados exploratorios, no garantías generales.
La partición NLI evita compartir documentos o afirmaciones casi duplicadas entre calibración y prueba.

Los resúmenes guardan commit, hash del corpus, partición, revisiones de modelos, configuración y número de consultas positivas y negativas.
El evaluador selecciona cada rama mediante interfaces internas de recuperación; no necesita un parámetro público adicional en `/search`.
La latencia se mide después de calentar modelos, con repeticiones y sin ingesta concurrente; el tiempo de arranque se reporta aparte.
Los objetivos de calidad y latencia se fijan tras la línea base de desarrollo, antes de consultar la prueba reservada.
