# Ragmur

Ragmur es un servicio de recuperación multi-tenant con búsqueda híbrida, reranking y verificación de citas.
Son dos servicios en un repositorio: `services/core` (fase 1: ingesta, búsqueda y verificación, sin LLM)
y `services/answer` (fase 2: redacta respuestas con citas con un LLM y las verifica llamando a `core` por HTTP).
`core` no genera respuestas: devuelve fragmentos con fuente y verifica texto enviado por el cliente.

## Estado actual

Actualizado el 2026-12-23. Ragmur es el RAG personal de Tymur: sin despliegue público (`DECISIONS.md` 3.33) y sin planes de producción.

- `core` y `answer` funcionan en Skynet (RTX 5080). `answer` redacta con `gemma4:12b-it-qat` en Ollama (`DECISIONS.md` §3.105), verifica cada frase con el verificador NLI reentrenado en español (B1) y avisa cuando la base es débil (`DECISIONS.md` §3.89).
- Se usa desde la pantalla local (`deploy/ui/open.sh`) o desde Claude Code, OpenCode y T3 Code con el servidor MCP (`docs/mcp.md`).
- El tenant de Tymur guarda sus propios datos: CV, perfil, homelab y proyectos. El tenant `test` sirve al examen vivo, que mide Ragmur con preguntas de respuesta conocida (`docs/examen-vivo.md`).
- **Examen grande** (276 preguntas sobre los documentos de Tymur, respuesta final corregida por un juez ciego, RTX 5080): en preguntas de un dato, 90,7 % de aciertos y 1,0 % de respuestas falsas sin aviso, pero el 46 % de las buenas también lleva aviso. Mediana de 2,1 s. Con datos repartidos en varios documentos falla más: entre 6 y 9 de 19 según el juez (`DECISIONS.md` §3.105).
- Las cifras de recuperación de la fase 1 están medidas con `eval/` sobre 35 documentos y 27 consultas; las de punta a punta, en `eval/results/` y en `DECISIONS.md`.

El proyecto incluye FastAPI, servicios Docker, migraciones, `/health` y `/ready`, linting, tipos y CI.

La fuente de verdad del trabajo entregado es el [roadmap](ROADMAP.md). La
[arquitectura](ARCHITECTURE.md) y las [decisiones](DECISIONS.md) describen el
diseño objetivo. No son una lista de funcionalidades disponibles.

## Arquitectura objetivo

El sistema objetivo recibe documentos, guarda fragmentos por tenant en Qdrant
y devuelve resultados de recuperación con fuente. Una fase posterior añade
respuestas generadas. La fase 1 ya contempla verificación de texto enviado por el cliente.
El diseño exige `tenant_id` como
filtro en toda operación del almacén vectorial. Las API keys derivan el tenant.
Los clientes pueden proporcionar `owner_id` para separar a sus usuarios.

El proyecto construye la recuperación antes de la generación con LLM. Este
orden permite medir su calidad antes de que un modelo de lenguaje oculte fallos.

## Desarrollo

Si no existe `.env`, copia `.env.example` y ajusta sus valores antes de ejecutar estos comandos.
Configura `API_KEY_HMAC_SECRET` con un secreto aleatorio propio antes de arrancar.
Puedes generarlo con `python -c 'import secrets; print(secrets.token_urlsafe(32))'`.
El Compose actual es para desarrollo local; sus credenciales y puertos publicados no constituyen una configuración de despliegue.

```bash
uv sync --locked
docker compose up -d
uv run alembic -c services/core/alembic.ini upgrade head
uv run pytest
uv run ruff check .
uv run mypy
uv run uvicorn ragmur.main:app --reload            # core, fase 1 (puerto 8000)
CORE_URL=http://127.0.0.1:8000 uv run uvicorn ragmur_answer.main:app --reload --port 8100   # answer, fase 2
```

Lee [ROADMAP.md](ROADMAP.md) antes de implementar. No construyas una fase
posterior antes de que la fase actual cumpla sus criterios de cierre.

La búsqueda híbrida y la verificación funcionan en CPU. Hay un despliegue privado de prueba con GPU en Skynet.

Si mueves el repositorio, crea un entorno virtual nuevo y ejecuta `uv sync --locked`; sus ejecutables pueden conservar la ruta anterior.
`/health` indica proceso vivo sin comprobar dependencias. `/ready` comprueba PostgreSQL, Qdrant y modelos cargados.

La ingesta acepta PDF con texto, DOCX, TXT y Markdown en `POST /v1/documents`.
La petición usa `multipart/form-data`, el campo `file` y un `owner_id` opcional.
Consulta el estado con `GET /v1/documents/{id}` o lista con `GET /v1/documents`.
El estado `indexed` indica que se han confirmado los vectores densos y dispersos.
El servicio carga los modelos al arrancar. La primera ejecución descarga sus revisiones fijadas.
La caché predeterminada está en `models/huggingface` y no se versiona.
El verificador en español (B1, `DECISIONS.md` §3.64) no se descarga: no está en Hugging Face.
Copia sus pesos en `models/verifiers/es-b1-epoch1` antes de arrancar. El servicio comprueba su huella SHA-256 y no arranca si falta o no coincide.
En local basta un enlace a la carpeta de pesos:

```bash
mkdir -p models/verifiers
ln -s ~/.local/share/ragmur/models/verifier-b1-epoch1 models/verifiers/es-b1-epoch1
```

En Docker, la imagen busca B1 en `/app/models/verifiers/es-b1-epoch1`, dentro del volumen de modelos.
Cópialo con un contenedor de un solo uso. Los ficheros deben quedar legibles para el usuario del servicio:

```bash
V=ragmur_deploy_model_data; I=ragmur_deploy-api:latest
docker run --rm --user 0 -v $V:/m --entrypoint mkdir $I -p /m/verifiers/es-b1-epoch1
tar -C ~/.local/share/ragmur/models/verifier-b1-epoch1 --mode=a+rX -cf - . \
  | docker run --rm -i --user 0 -v $V:/m --entrypoint tar $I --no-same-owner -xf - -C /m/verifiers/es-b1-epoch1
```
La instalación normal usa PyTorch 2.12.0 para CPU. La variante CUDA 13.0 se ha probado con RTX 5080.
`EMBEDDING_DEVICE=auto` selecciona CUDA si PyTorch puede acceder a la GPU; en caso contrario usa CPU.
Para forzar un dispositivo usa `cpu` o `cuda`. Si se fuerza CUDA y no está disponible, el servicio no arranca.
La GPU requiere PyTorch con CUDA, controladores compatibles y acceso del contenedor a la GPU.
La selección se mantiene hasta reiniciar; un fallo posterior de CUDA no cambia el servicio a CPU automáticamente.

El Compose de despliegue fija `EMBEDDING_DEVICE=cpu`; el overlay `docker-compose.cuda.yml` lo cambia a `cuda` y pone el verificador en `float16` (`NLI_DTYPE`).
El nombre del proyecto determina sus volúmenes.
Si reutilizas una instalación, comprueba su nombre y sus archivos antes de ejecutar Compose.
El proyecto observado en Skynet se llama `ragmur_deploy`.

Para construir y arrancar la variante CPU:

```bash
docker compose -f docker-compose.deploy.yml up -d --build
```

Para construir y arrancar la variante CUDA con una GPU compatible:

```bash
docker compose -f docker-compose.deploy.yml -f docker-compose.cuda.yml up -d --build
```

Ambas variantes conservan los mismos volúmenes dentro del mismo proyecto Compose.

Para que `answer` redacte con un modelo local, añade `docker-compose.llm.yml` (requiere GPU NVIDIA).
Ollama es el programa que ejecuta el modelo; sus pesos viven en un volumen externo:

```bash
docker volume create ragmur_ollama
C="docker compose -f docker-compose.deploy.yml -f docker-compose.cuda.yml -f docker-compose.llm.yml"
$C up -d ollama
$C exec ollama ollama pull gemma4:12b-it-qat
```

Copia en `.env.answer` los valores del ejemplo (c) de `.env.example` y ejecuta `$C up -d answer`.
Para usar otro volumen, define `OLLAMA_VOLUME` en `.env`.
`/ready` solo comprueba que hay un modelo configurado, no que Ollama responda.
Tras 5 minutos sin peticiones el modelo libera la GPU; la siguiente espera a que vuelva a cargar.
Para parar todo sin borrar datos usa `$C stop`, y `$C start` para volver.

Cada frase de la respuesta la verifica `core` (`ANSWER_VERIFIER=nli`, por defecto). Con `llm` la
juzga un modelo de lenguaje; se midió y no mejora a `core` (`DECISIONS.md` §3.72).
Con `ANSWER_UNSUPPORTED_POLICY=remove`, las frases sin respaldo se quitan del texto; por defecto
solo se marcan.
El servicio publica la API solo en la interfaz local; configura los secretos antes de arrancar.
Elimina un original con `DELETE /v1/documents/{id}`. Todas estas rutas requieren `X-API-Key`.
La aplicación usa una sola instancia escritora para cada base de datos y directorio de almacenamiento.

Para administrar el acceso desde la máquina del servicio:

```bash
uv run python -m ragmur.cli create-tenant "Mi aplicación"
uv run python -m ragmur.cli issue-key <tenant-uuid> --name desarrollo
uv run python -m ragmur.cli revoke-key <key-id>
```

La emisión muestra la clave completa una sola vez. El `key-id` es el segundo
componente de `rgm_<key-id>_<secret>`. Protege la clave como una contraseña.
Cambiar `API_KEY_HMAC_SECRET` invalida todas las claves existentes; emite otras nuevas.
Las rutas protegidas reciben la clave mediante `X-API-Key`.

`POST /v1/search` recupera fragmentos con búsqueda densa y BM25, y combina sus posiciones mediante RRF.
Usa `query` y, opcionalmente, `owner_id`, `document_ids`, `top_k` y `candidates`.
`rerank` está activado por defecto y puede desactivarse por petición.
La respuesta incluye localizadores y rangos por rama. Sus puntuaciones no son probabilidades.

`POST /v1/verify` puntúa cada frase contra `chunk_ids` autorizados con NLI local.
En español (y en cualquier caso dudoso) usa B1, umbrales 0,80116 y `weak` 0,52055. En inglés usa MiniCheck, umbral 0,9582.
Ninguno de los dos detecta contradicciones: devuelve `supported`, `weak` o `unsupported`, con score y mejor evidencia (`DECISIONS.md` §3.61 y §3.63).

Las cifras de `/v1/answer` de punta a punta (acierto, respuestas inventadas sin aviso y avisos falsos, en español e inglés) están en `eval/results/f-2026-12-17/informe.md`.
Examen en español (ciclo M, 2026-12-10): el falso apoyo en resúmenes baja del 35,4 % al 7,1 %, pero solo se confirma el 25 % de las frases verdaderas. Detalle en `eval/results/m-2026-12-10/m06-exam.md`.

**Límite importante.** En respuestas en español escritas por una IA (MEMERAG-es), B1 da por apoyadas el 36,8 % de las frases que no lo están (antes 39,5 %). No uses `supported` como garantía en ese caso. Detalle en `DECISIONS.md` §3.58 y §3.62.
Los identificadores ajenos se ignoran; sin evidencia válida todo queda `unsupported`.

## Evaluación de recuperación

Corpus mixto inglés/español de 35 documentos (SQuAD 2.0 y XQuAD) y 27 consultas (20 positivas, 7 negativas; 14 en desarrollo y 13 en prueba).
Medición de cierre el 2026-11-19 en CPU (ThinkPad, sin GPU), con `candidates=30` y `top_k=10`, concurrencia 1, commit `beab7b1`.
Resúmenes: `eval/results/summary-2026-11-19T035158073553Z-dev.json` y `eval/results/summary-2026-11-19T035607738397Z-test.json`.
Latencias GPU con corpus público en `benchmarks/load-gpu-2026-11-19.md` (search+rerank p95 293 ms en conc=1).

| Partición | Configuración | recall@10 | MRR@10 | nDCG@10 | p50 | p95 |
|---|---|---|---|---|---|---|
| dev (10+4) | Densa | 1.0 | 1.0 | 1.0 | 91 ms | 111 ms |
| dev (10+4) | BM25 | 1.0 | 0.833 | 0.876 | 6 ms | 10 ms |
| dev (10+4) | Híbrida | 1.0 | 0.9 | 0.926 | 93 ms | 135 ms |
| dev (10+4) | Híbrida + reranking | 1.0 | 1.0 | 1.0 | 16952 ms | 19004 ms |
| test (10+3) | Densa | 1.0 | 0.95 | 0.963 | 93 ms | 178 ms |
| test (10+3) | BM25 | 1.0 | 0.883 | 0.913 | 5 ms | 6 ms |
| test (10+3) | Híbrida | 1.0 | 0.95 | 0.963 | 94 ms | 178 ms |
| test (10+3) | Híbrida + reranking | 1.0 | 1.0 | 1.0 | 16224 ms | 18691 ms |

Victorias/derrotas/empates en recall@10: 0/0/10 en ambas particiones entre híbrida y densa, híbrida y BM25, y reranking frente a híbrida.
La muestra es pequeña y poco discriminativa: todo recupera todas las evidencias a `top_k=10`; el reranking solo ordena (MRR/nDCG 1.0) a costa de ~16-19 s en CPU.
No demuestra una mejora general.
Los resúmenes versionados están en `eval/results/`; los volcados por consulta se ignoran.

```bash
API_KEY_HMAC_SECRET=... uv run python -m eval.run --split all --candidates 30 --top-k 10
```

Para ejecutar la prueba funcional opcional con modelos reales en CPU y Qdrant temporal:

```bash
RAGMUR_REAL_MODEL_TESTS=1 OMP_NUM_THREADS=2 uv run pytest services/core/tests/retrieval/test_real_models.py
```

Para reindexar, detén primero la API y ejecuta uno de estos comandos:

```bash
uv run python -m ragmur.cli reindex --document <document-uuid>
uv run python -m ragmur.cli reindex --tenant <tenant-uuid>
uv run python -m ragmur.cli reindex --all
```

Si cambias los modelos o el troceado, usa `--all`. Los comandos parciales rechazan configuraciones distintas.
El reindexado completo elimina primero los puntos de cada tenant y conserva los originales.
Antes del borrado marca los documentos como fallidos. Si se interrumpe, repite `reindex --all`.
Si una fila `deleting` tiene una ruta corrupta, el arranque conserva la fila y registra su identificador.
Detén la API y comprueba el original y el identificador antes de reparar `storage_path` en PostgreSQL.
La ruta debe ser la ruta absoluta de `STORAGE_DIR` seguida del UUID del documento.
No apuntes a otro fichero ni cambies el estado. Reinicia la API para reintentar la limpieza.
Para borrar un tenant con sus puntos y ficheros, detén la API y ejecuta:

```bash
uv run python -m ragmur.cli delete-tenant <tenant-uuid>
```

Las copias de PostgreSQL y `STORAGE_DIR` se hacen con `pg_dump` y copia de ficheros; Qdrant se reconstruye con `reindex --all`.

Para preparar la variante CUDA en una máquina compatible, usa:

```bash
uv sync --locked --no-group cpu --all-packages --extra cuda
uv run --no-group cpu --all-packages --extra cuda uvicorn ragmur.main:app
```

Con `EMBEDDING_DEVICE=auto`, comprueba el dispositivo seleccionado en el log de arranque.
CUDA 13.0 requiere un controlador Linux 580.65.06 o posterior para la versión GA.
Inferencia validada en RTX 5080 (`sm_120`, torch cu130, revisiones fijadas): 30 pares de reranking en 0.20 s frente a 6–16 s en CPU. Evaluación completa en GPU (WSL2, mismo corpus y consultas): calidad idéntica a CPU y reranking en p50 163 ms frente a 15856 ms en CPU. Detalle y límites en [gpu-rtx5080-2026-11-10](benchmarks/gpu-rtx5080-2026-11-10.md).
El límite por clave devuelve `429` con `Retry-After`; la ingesta llena y las dependencias caídas devuelven `503`.
`INFERENCE_MAX_REQUESTS` (32 por defecto, DECISIONS §3.48) limita las búsquedas y verificaciones admitidas; el exceso recibe `503` con `Retry-After`.
El límite previo de autenticación usa la dirección de conexión, sin confiar en cabeceras reenviadas.
Si hay un proxy, todos sus clientes comparten ese límite salvo que se configure el servidor para identificar sus direcciones.

Para construir el contenedor de CPU:

```bash
docker build -t ragmur:cpu .
docker run --env-file .env -p 8000:8000 -v ragmur-models:/app/models -v ragmur-storage:/app/storage ragmur:cpu
```

Para CUDA en máquina compatible con NVIDIA Container Toolkit:

```bash
docker build --build-arg INSTALL_CUDA=true -t ragmur:cuda .
docker run --gpus all --env-file .env -p 8000:8000 -v ragmur-models:/app/models -v ragmur-storage:/app/storage ragmur:cuda
```

El Compose de despliegue fija `EMBEDDING_DEVICE=cpu`. Añade `docker-compose.cuda.yml` para activar CUDA (cambia el valor a `cuda`, reserva la GPU y carga el verificador en `float16`).
Define `POSTGRES_PASSWORD` y `API_KEY_HMAC_SECRET` en un archivo de entorno privado.
Usa los comandos de Compose de la sección de instalación.
El nombre de proyecto determina los volúmenes: usa el mismo nombre para conservarlos.
El proyecto existente en Skynet se llama `ragmur_deploy`; comprueba su configuración antes de actualizarlo.
La API escucha solo en `127.0.0.1:8000`; PostgreSQL y Qdrant no publican puertos.
Los volúmenes conservan los datos, originales y modelos entre reinicios.

## Stack

| Capa | Tecnología |
|---|---|
| Lenguaje | Python 3.12, `uv` |
| API | FastAPI, Pydantic v2, Uvicorn |
| Base vectorial | Qdrant (vectores densos + dispersos, fusión RRF, multi-tenancy) |
| Metadatos | PostgreSQL, SQLAlchemy 2.0 sobre `asyncpg`, migraciones con Alembic |
| Ingesta | `pypdfium2` (PDF), `python-docx`, texto plano y Markdown |
| Embeddings | bge-m3 (multilingüe, 1024 dim) |
| Léxica | BM25 vía FastEmbed (vectores dispersos, IDF calculado por Qdrant y acotado al tenant) |
| Reranking | bge-reranker-v2-m3 (cross-encoder) |
| Verificación | mDeBERTa-v3-base-xnli-multilingual-nli-2mil7 (NLI) |
| Capa LLM | LiteLLM sobre Ollama, OpenAI, Anthropic, Gemini (servicio `answer`, fase 2: capa, `/v1/answer` y cambio en caliente construidos; router de reescritura medido y no adoptado) |
| Evaluación | Golden set propio; RAGAS a partir de la fase 2 (pendiente) |
| Despliegue | Docker Compose |

El pipeline previsto usa componentes explícitos, sin frameworks RAG de alto nivel.
Se admite `langchain-text-splitters` como utilidad aislada; las dependencias pendientes se aprueban al abrir su tarea.

## Ragmur desde tus agentes

Claude Code, OpenCode y T3 Code pueden buscar en Ragmur y preguntarle con el servidor MCP `ragmur-mcp` (`clients/mcp`). Solo lee. Llega a Skynet por un túnel SSH y la clave no sale de allí. Registro, opciones y fallos en [`docs/mcp.md`](docs/mcp.md).

El tenant `tymur` guarda los datos de Tymur. El corpus público de antes (BOE y documentación técnica) se puede volver a cargar con [`docs/corpus.md`](docs/corpus.md).

## Documentación

- [`ROADMAP.md`](ROADMAP.md) — fases, tareas y criterios de cierre
- [`ARCHITECTURE.md`](ARCHITECTURE.md) — contratos, modelo de datos y decisiones técnicas
- [`DECISIONS.md`](DECISIONS.md) — por qué el sistema es así, con las alternativas descartadas
- [`AGENTS.md`](AGENTS.md): reglas para agentes de codificación
- [`TASKS.md`](TASKS.md): lo que falta ahora y las reglas de trabajo
- [`docs/historial/`](docs/historial/): planes y revisiones ya cerrados

## Licencia

MIT. Ver `LICENSE` con titular Tymur Bogach.
