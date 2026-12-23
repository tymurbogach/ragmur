# TASKS.md

> Plan único de taskflow. Trabajo en curso aquí; fases completadas resumidas. Git guarda el detalle: el ciclo V (verificador) está en `git show bd80208:TASKS.md`; el ciclo C y N01-N03 en `git show 1c183b4:TASKS.md`; el anterior en `git show f35ee93:TASKS.md`.

## 1. Objective

- Project purpose: servicio RAG multi-tenant que ingiere documentos, los indexa y responde con citas. Fase 1: buscador y verificador, sin LLM en el servicio.
- Current cycle: ciclo I (plan, 2026-12-21): una IA como juez y un examen con tus documentos. Último cerrado: ciclo A (2026-12-21), Ragmur para agentes con MCP y un corpus público. Historia anterior: ciclo W (2026-12-07): dos servicios (`core` y `answer`), plan del reentrenamiento y fase 2 hasta donde se pueda. Antes: ciclo R («refuerzo»): dejar la fase 1 lo más sólida posible con pruebas automáticas públicas con respuesta conocida, antes de repetir la comprobación completa (Z01) y abrir los sellados (U03). Petición del usuario del 2026-12-03.
- Qué pide el usuario: nada manual. No escribe preguntas ni lee PDF. Quiere pruebas largas, automáticas y con respuesta conocida, y usar la IA como ayudante donde haga falta.
- Papel de la IA en este ciclo:
  - Los trabajadores de OpenCode escriben el código de las pruebas y explican los resultados.
  - Ninguna prueba necesita un LLM como juez: la respuesta correcta sale del conjunto de datos y la nota la calcula un programa (regla 2 de entonces; desde §3.98 un LLM también puede juzgar).
  - Un LLM solo aparecería como sistema bajo prueba, y este ciclo no lo requiere.
- Outcome: cada conjunto externo medido con la misma disciplina (selección, confirmación) y publicado aparte; una lista de fallos encontrados y arreglados; un Z01 en verde con las etapas nuevas; U03 preparado.
- Audience: el usuario (junior). Informes en español sencillo, pocas cifras y cada término explicado.

## 2. Current state

- 2026-12-21, estado vigente: Ragmur es el RAG personal de Tymur, sin producción. En Skynet, `core` y `answer` (redactor `qwen3.5:4b`, verificador B1, 100 candidatos, aviso de base débil), la pantalla local y el proxy con `POST /v1/search`. Claude Code, OpenCode y T3 Code tienen el servidor MCP `ragmur-mcp`. El tenant `tymur` guarda solo los datos de Tymur: 57 documentos (CV, perfil, homelab y proyectos). El tenant `test` sirve al examen vivo (`docs/examen-vivo.md`, §3.97). La CI de GitHub falló del 2026-12-18 al 2026-12-21 por dos dobles de test sin `embed_query`; arreglado el 2026-12-21. Las líneas siguientes son históricas.
- 2026-12-07, ciclo W cerrado: dos servicios (`core` y `answer`) desplegados en Skynet (`C:\Users\Timur\ragmur-deploy-20261207`); `answer` sin LLM configurado. Z01 de 16 etapas en verde sobre `d24dd7a`. Reentrenamiento probado y descartado (§3.52). Commits locales sin push. Resumen en `eval/results/ciclo-w-2026-12-07-resumen.md`. Las líneas siguientes describen el estado al planificar el ciclo R.
- Verificador de la fase 1: NLI `MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7` @ `b5113eb`, umbral de respaldo 0,90. Práctica InferES: FS 0,0472, recall 0,5048 (global). Confirmación: 0,0460/0,4972. N04 cerrada sin adoptar (`DECISIONS.md` §3.41 y §3.42).
- Buscador de la fase 1 (`full` del 2026-11-26, `eval/results/phase1-2026-11-26-full.md`): 15.944 casos, 0 fugas, doc@5 tras reranker 91,0 %, p50 232 ms (RTX 5080, sin HTTP). Solo se midió sobre noticias (XQuAD-es y SQAC) y un corpus inventado.
- Z01 del 2026-11-26: Blocked dos veces por el túnel SSH de la etapa `suite`. Las seis medidas salieron verdes. Faltan: repetir con túnel estable y registrar los 3 tests N03 dentro de un run.
- Datos externos descargados el 2026-12-03/04 en `~/.local/share/ragmur/external-benchmarks/` (25 GB, fuera de Git, cada conjunto en su carpeta; estado en `_status.tsv` y `_status2.tsv`):
  - MIRACL-es: `miracl_es_qrels` (topics y qrels train/dev; `test-b` sin etiquetas públicas), `miracl_es_corpus` (21 ficheros `docs-N.jsonl.gz`, 1,5 GB), `miracl_es_jina`.
  - MLDR-es: `mldr_es` (`corpus.jsonl.gz` 127 MB, `dev`, `test`, `train`, `qrels`).
  - MessIRve: `messirve` (por país, parquet) y `messirve_trec`; corpus `eswiki_corpus`. `ir_relevance_annot`.
  - PDF y respuestas: `open_ragbench` (corpus ya parseado en JSON, `pdf_urls.json`, `queries.json`, `qrels.json`, `answers.json`; 1.000 artículos de arXiv, en inglés) y `unidoc_bench` (18 GB: `*_pdfs.tar.gz` por dominio, `data/*.parquet` con 1.742 preguntas de prueba en 8 dominios, en inglés).
  - Verificador: `attributionbench` (jsonl), `llm_aggrefact` (parquet: test 29.320 filas, dev 30.420; 11 fuentes; solo para evaluar, nunca entrenar), `alce_data`, `xnli_es` y `esxnli` (datos de NLI en español).
  - Otros: `ragquas` (201 ejemplos RAG en español, parquet), `boe_rag_evalset` (jsonl).
- PDF reales ya en el disco: 24 publicaciones españolas de la UE en `eval/.pdf_cache/` (118 MB, CC BY 4.0, fuera de Git, manifiesto `eval/eu_manifest.yaml`). Los 88 PDF personales del usuario ya no existen: S01 original queda descartada.
- Puerta compartida (portátil): estática en verde. pytest base medido el 2026-12-04 en HEAD `6a2a033`: 568 passed, 7 skipped, 26 s; llamada 1 de la puerta: 4 s.
- Aviso de disco (2026-12-04, 16:00): el disco C: de Skynet bajó de 30 GB a 3 GB libres durante la noche (el fichero `docker_data.vhdx` crece y no encoge: 132 GB). Las etapas siguientes deben usar subconjuntos pequeños, y el usuario debe compactar el VHDX (ver informe final).
- Presupuesto medido por R00c (`eval/results/pilot-2026-12-04.md`, Skynet RTX 5080): ingesta MIRACL 61 pasajes/s, MLDR 175 chunks/s, PDF 0,7 s cada uno, búsqueda p50 199 ms, VRAM pico 7,5 GB. Disco libre: portátil 690 GB, Skynet 30 GB (cuello de botella: un solo índice a la vez, borrar tras cada run).
- Tamaños fijos (semilla de distractores 20261204): R03 = 648 consultas dev, 2.976 relevantes + 330.357 distractores (333.333 pasajes, ~90 min, ~10 GB); R04 = 9.551 documentos enteros y consultas dev 200 + test 200 (~23 min); R05b/R06 = 200 PDF por dominio (los de sus 200 preguntas + relleno), 8 dominios, ~24 min. GPU total estimada R03+R04+R05b+R06: ~2,3 h. Sin recortes.
- Hechos que este plan no verificó (los comprueban R00a y R00c antes de escribir código): formato exacto de las preguntas y respuestas de UniDoc-Bench (si traen página o pasaje de evidencia), tamaño real de MIRACL-es tras filtrar, y si MLDR-es cabe entero en un índice desechable.
- Required test capabilities: `ssh -o BatchMode=yes skynet-ts`, Docker y RTX 5080 en Skynet, `opencode` con los agentes `jefe`, `codigo`, `pruebas`, `revision`, `critica`, `explora`.
- Model family limits: en OpenCode todos los roles usan la familia Muse Spark (`models.json`). La crítica y la revisión van en sesiones nuevas. La revisión de fases de riesgo puede hacerla un subagente de Claude (otra familia).

## 3. Architecture and technology

- Stack: Python 3.12 con `uv`, FastAPI, Pydantic v2, SQLAlchemy 2.0 sobre `asyncpg`, Alembic, Qdrant 1.19, bge-m3, BM25, bge-reranker-v2-m3 y NLI mDeBERTa `b5113eb`.
- `retrieval/store.py` es el único acceso a Qdrant. `llm/provider.py` es el único acceso a un LLM.
- `eval/phase1/` orquesta pruebas deterministas con etapas (`static`, `ingest`, `suite`, `nli`, `search`, `service`) en el runner de Skynet. Las etapas nuevas de este ciclo siguen ese patrón.
- Nuevo en este ciclo: `eval/external/` (R00a) con un registro de conjuntos externos, sus cargadores y los subconjuntos fijos. Los datos nunca entran en Git; solo manifiestos con hashes.
- Herramientas de test nuevas (permitido por `DECISIONS.md` §3.43): Hypothesis y Schemathesis (grupo `dev` o `uvx`), Locust (`uvx`).
- Cómputo: el portátil orquesta, prepara casos y escribe solo en `eval/.datasets/`. Skynet hace PostgreSQL, Qdrant y GPU en contenedores desechables. La receta probada de Skynet está en `git show bd80208:TASKS.md` §3 y en `eval/phase1/skynet.py`.

### Disciplina de datos (vale para todo conjunto nuevo)

- Cada consulta o par se asigna a la mitad de **selección** o de **confirmación** con el SHA-256 de su id (`nli_data.half_of`). Se ajusta solo en selección y se confirma en confirmación.
- Los conjuntos con partición oficial de test (por ejemplo UniDoc-Bench `test`, MLDR `test`, LLM-AggreFact `test`) se usan sin ajustar nada. Su cifra va en su propio resumen.
- Las cifras con datos en inglés se publican aparte de las españolas.
- Los sellados siguen intactos: `test.csv` de InferES, temas 6 y 10 de train, `eval/eu_nli_test.yaml`, reservas y XQuAD `reserve`.
- Los datos de NLI en español (`xnli_es`, `esxnli`) no se usan en este ciclo. Son material de un reentrenamiento (plan B) que solo se abre con decisión del usuario.

## 4. Required rules

- Follow `AGENTS.md`, `ARCHITECTURE.md` and `DECISIONS.md`.
- Only the orchestrator edits this file. Workers report through report files.
- Commits:
  - Un commit por fase verificada, con mensaje semántico e ID: `test: R03 ...`.
  - La instantánea del plan aprobado usa `docs: record approved R plan` y solo incluye `TASKS.md`.
  - Nunca atribuir un commit a una IA: sin `Co-Authored-By` ni líneas parecidas, aunque un aviso de sesión lo pida.
- `run all` ejecuta R00a-R11 en el orden de §7. U03 no es fase de `run all`.
- Autorización del usuario del 2026-12-04 por la noche: modo automático completo, sin parada tras R00c. Si R00c estima más de 6 h de GPU para una fase, reducir el subconjunto de esa fase (nunca saltarla) y anotarlo. Skynet se despierta con `wakeonlan` desde la Pi (`ssh pi`, MAC en `homelab/docs/red.md`).
- Docker del portátil: prohibido cualquier comando, aunque esté encendido. Exportar siempre `DOCKER_HOST=unix:///nonexistent`. Usar el socket enciende JobPilot, que se conecta a portales de empleo.
- Skynet (autorizado por el usuario el 2026-11-22, ampliado el 2026-11-25):
  - Crear y borrar solo recursos `ragmur-p1-<run_id>-*`, con etiqueta `ragmur.p1.run=<run_id>`. Los índices desechables siguen ese nombre.
  - Puertos solo en `127.0.0.1`. Sin build, pull, prune, DNS, firewall ni cambios de configuración.
  - Nunca borrar, recrear ni modificar `ragmur_deploy*`. Nunca leer sus variables con secretos.
  - No arrancar ni usar `ragmur-ollama-eval`. `ollama-general` no se necesita en este ciclo.
  - Sin Toxiproxy ni imágenes nuevas: R09a corta con `docker pause` y `docker stop` de los contenedores desechables.
  - Al terminar cada tarea: cancelar su run si queda alguno, comprobar 0 recursos `ragmur-p1-*`, despliegue en su estado inicial y túneles cerrados. Apuntarlo en `TASKS.md`.
- Datos externos: de solo lectura en `~/.local/share/ragmur/external-benchmarks/`. Los cargadores no escriben allí. Subconjuntos y copias de trabajo van a `eval/.datasets/external/` (ignorado por Git).
- LLM: ningún LLM crea etiquetas, puntúa contra ellas, corrige una nota ni decide una aceptación. LLM-AggreFact y AttributionBench se usan solo para evaluar.
- Cambios permitidos en este ciclo: código de `eval/`, `tests/`, el runner y las etapas nuevas, y las correcciones de fallos que las pruebas descubran (cada una en su propia fase o subtarea, con test que la reproduce).
  - Sin cambiar valores por defecto del servicio (modelo, umbrales, `top_k`, troceado, candidatos) salvo decisión expresa del usuario tras R10.
  - Sin esquema, migraciones ni dependencias de ejecución nuevas.
- No push, PR, publication or deployment. No `.env`, secretos, modelos, datasets ni volcados por par en Git.

## 5. Commands

```sh
# install
uv sync --locked

# puerta compartida: dos llamadas de shell separadas, cada una de menos de 120 s
# llamada 1
export DOCKER_HOST=unix:///nonexistent
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run python -m eval.check_nli_leak && uv run python -m eval.external.leak_check --fast
# llamada 2: leer la última línea (base 2026-12-04: 568 passed, 7 skipped; con R00a 572, con R00b 594, con R00c 612, con R01 630, con R02 667, con R05a 686, con R07 700, con R08 722, con R09a 751, con R09b 768, con R03 797, con R04 823). No añadir -q: addopts ya lo pone.
export DOCKER_HOST=unix:///nonexistent HF_HUB_OFFLINE=1 API_KEY_HMAC_SECRET=test-only-hmac-secret
export DATABASE_URL=postgresql+asyncpg://x:x@127.0.0.1:59999/x QDRANT_URL=http://127.0.0.1:59998
uv run pytest --ignore=services/core/tests/retrieval --ignore=services/core/tests/api/routes/test_health.py \
  --ignore=services/core/tests/api/routes/test_documents.py --ignore=services/core/tests/api/test_rate_limit.py \
  --ignore=services/core/tests/test_auth.py --ignore=tests/eval/reader/test_isolation.py \
  --ignore=services/core/tests/ingestion/test_recovery.py --ignore=services/core/tests/ingestion/test_document_model.py \
  --ignore=services/core/tests/ingestion/test_instance_lock.py

# etapas en Skynet (el id lo imprime start; consultar cada 60-110 s)
export DOCKER_HOST=unix:///nonexistent RAGMUR_TEST_SSH_HOST=skynet-ts
uv run python -m eval.phase1 start --only static <etapa>
uv run python -m eval.phase1 status "$RUN_ID"
uv run python -m eval.phase1 cancel "$RUN_ID"

# delivery gate (R11): ejecución completa con las etapas nuevas
scripts/phase1-agent.sh full
```

Medir y anotar la duración de la puerta compartida al empezar R00a. Cada etapa nueva anota su duración en su sección.

## 6. Plan debate

- Rounds: ronda 1 de `critica` hecha (informe en `/tmp/taskflow/ragmur/R-plan-critica/run.log`). `VERDICT: BLOCKED (B1-B5)`. Ronda 2 hecha (`/tmp/taskflow/ragmur/R-plan-critica2/run.log`): `VERDICT: OK`, sin bloqueantes.
- Aceptado en v2, todo lo bloqueante y casi todo lo mayor:
  - B1 el orden estaba escrito de dos formas. Ahora R01 y R02 son independientes y la tabla de dependencias es una sola.
  - B2 conjuntos descargados sin fase: R00a trae una tabla «entra o no entra» con el motivo. MessIRve, `eswiki_corpus`, `miracl_es_jina`, `ragquas`, `boe_rag_evalset`, `alce_data`, `xnli_es` y `esxnli` quedan fuera de este ciclo, por escrito.
  - B3 R05 era demasiado grande: se parte en R05a (24 PDF de la UE) y R05b (muestra de UniDoc-Bench por dominio, tamaño fijado en R00c).
  - B4 R09 mezclaba cuatro pruebas: se parte en R09a (cortes y coherencia, tras R05a) y R09b (carga y concurrencia, tras R02). Toxiproxy se descarta: pide un `pull` prohibido. Cortes con `docker pause` y `docker stop`.
  - B5 el control anti-fuga solo miraba datos de la UE y NLI: R00a lo extiende a los externos (ids, hashes y texto normalizado contra los sellados) y R03 en adelante no empieza sin él.
  - M1 aislamiento entre tenants y entre `owner_id` en toda fase de búsqueda y verificación.
  - M2 aviso de contaminación de preentrenamiento: R00a registra por conjunto si la ficha del modelo lo vio. Cada resumen lleva la advertencia.
  - M3 mitades en R08 (mismo `half_of` sobre el id construido, sin repetir fragmentos) y «test oficial sin barridos» en R04 y R06, con Wilson.
  - M4 criterios más medibles (semillas, lista cerrada de códigos de error, regla de nivel documento decidida en R00a).
  - M6 presupuesto de disco, tiempo y VRAM en R00c, y `full` por etapas permitido en R11.
  - M7 inglés aparte también en R07.
  - m1-m4: R01 y R02 trabajan sin R00a pero se integran después; R10 no aplica cambios; `docs/pruebas-fase-1.md` ya existe (se actualiza); los resúmenes llevan fecha y commit en el nombre.
- Ronda 2, aceptado: M8 (orden de la tabla: lo barato primero), M9 (R00a se parte en R00a, R00b y R00c), m5 (semilla de distractores en R00c), m6 (parada tras R00c) y m7 (`open_ragbench` fuera, con motivo).
- Rechazado en parte: M5 (quitar la dependencia R04 → R03). R04 reutiliza el código de la etapa y las métricas que crea R03. Ese código es una dependencia real. Sí se acepta que R07 y R08 no esperen a la búsqueda y que R09a dependa de R05a.
- Decisiones abiertas para el usuario:
  - R10 puede proponer cambios de valores por defecto. Recomendación: decide el usuario con las cifras delante.
  - Horas de GPU. R00c las mide con un piloto y fija el tamaño de cada subconjunto antes de las fases largas.

## 7. Phase plan

| Phase | Title | Status |
|-------|-------|--------|
| U03 | Examen final con los sellados | Done 2026-12-06 (InferES FAIL por recall, EU PASS) |

Orden de ejecución de `run all`: el de la tabla. Primero lo barato y lo que no usa mucha GPU; los exámenes largos (R03, R04, R05b, R06) van después. `run all` se detiene tras R00c para que el usuario vea la estimación de horas y diga si sigue. Dependencias reales:

| Fase | Depende de |
|------|------------|
| R00a | nada |
| R00b | R00a |
| R00c | R00b |
| R01, R02 | nada (se integran después de R00b para no chocar en `eval/`) |
| R05a | R00b |
| R07, R08 | R00b |
| R09a | R05a |
| R09b | R02 |
| R03 | R00c |
| R04 | Adaptador `search_mldr` sobre el motor (embeddings por fragmento, lotes acotados por bytes). Examen COMPLETO sobre los 9.551 documentos (primero un subconjunto de 3.000 por falta de disco; repetido completo cuando Skynet recuperó espacio). `test` oficial tras el reordenador: hit@1 0,935 (Wilson 0,892-0,962), hit@5 0,970, hit@10 0,970; `dev`: hit@1 0,925, hit@5 0,970, hit@10 0,980. Con el subconjunto el `test` daba hit@5 0,985: más distractores bajan algo la cifra. 0 fugas. bge-m3 vio MLDR `train` (solo dev/test) | Puerta verde; pytest base 880 passed, 7 skipped; run Skynet `20261204T203550-69345396` salida 0 para esta etapa, 0 restos | `test: R04 ...`, `test: R04 MLDR-es full exam on 9551 documents` |
| R05b | R00c, R05a |
| R06 | R05b |
| R10 | R03, R04, R06, R07, R08 |
| R11 | todas |

### Pruebas comunes a todas las fases

- Puerta compartida en verde antes de cada commit.
- Toda fase de medida deja `eval/results/<id>-<fecha>.md` y `.json` (resúmenes versionables) con conjunto, mitad, n, hardware, intervalo de Wilson donde aplique, el commit y la etapa sobre la que se calcula la cifra. Los volcados por consulta quedan en `eval/results/phase1/per_query/` (ignorado).
- Toda fase de búsqueda o verificación comprueba aislamiento: 0 fugas entre tenants y entre `owner_id` (regla 3 de `AGENTS.md`).
- Todo resumen de un conjunto marca su contaminación posible (R00a) y su idioma. Las cifras en inglés van aparte.
- Un conjunto con partición oficial de test no se ajusta con ella: sin barridos sobre su test.
- Toda fase que descubra un fallo del servicio: un test que lo reproduce, la corrección y una nota en `DECISIONS.md` si cambia un contrato.

### R00a: alcance, registro, formatos y contaminación

- Objective: saber exactamente qué conjuntos entran en el ciclo, dónde está cada fichero y qué riesgo de contaminación tiene.
- Tasks:
  - [ ] Explorar y anotar el formato real de cada conjunto, incluido UniDoc-Bench (si trae página o pasaje de evidencia). Decidir aquí si UniDoc se mide a nivel de página o de documento.
  - [ ] Tabla de alcance en `docs/pruebas-fase-1.md`. Entran: MIRACL-es `dev`, MLDR-es, UniDoc-Bench, AttributionBench y LLM-AggreFact. Fuera, con motivo: MessIRve, `eswiki_corpus`, `miracl_es_jina`, `ragquas`, `boe_rag_evalset`, `alce_data`, `xnli_es`, `esxnli` y `open_ragbench` (texto ya parseado en inglés: no prueba la ingesta de PDF, que cubre UniDoc-Bench).
  - [ ] Columna de contaminación por conjunto: si la ficha pública de bge-m3, del reranker o de mDeBERTa dice que vio sus datos de entrenamiento.
  - [ ] `eval/external/registry.py`: ruta, revisión, idioma y SHA-256 de cada fichero que entra; falla si falta o cambia.
- Dependencies: ninguna.
- Acceptance criteria: tabla de alcance y de contaminación publicada con una fuente por fila; registro con hashes; decisión de nivel (página o documento) para UniDoc anotada; ningún conjunto descargado queda sin fila.
- Required tests: el registro falla si falta un fichero o cambia un hash.
- Status: Done

### R00b: cargadores, mitades y control anti-fuga externo

- Objective: entregar casos con respuesta conocida y su mitad, y garantizar que ningún sellado se mezcla con un conjunto externo.
- Tasks:
  - [ ] Cargadores con tipos para los conjuntos que entran. Mitades por SHA-256 del id, igual que `nli_data.half_of`.
  - [ ] Extender el control anti-fuga (`eval/check_nli_leak.py` o un script nuevo en la puerta compartida): ids, hashes y texto normalizado de cada conjunto externo contra los sellados.
  - [ ] Actualizar `docs/pruebas-fase-1.md` con cómo usar los cargadores.
- Dependencies: R00a.
- Acceptance criteria: cargadores con tests sobre mini-ficheros inventados (sin datos reales en Git); el control anti-fuga externo forma parte de la puerta compartida y falla con un solape sembrado a propósito; ningún cargador abre un sellado.
- Required tests: unitarios de cargadores, de mitades y de anti-fuga.
- Status: Done

### R00c: piloto de tiempo y presupuesto

- Objective: saber cuánto cuesta cada examen antes de lanzarlo y fijar el tamaño de los subconjuntos.
- Tasks:
  - [ ] Piloto de ingesta real con bge-m3 en Skynet: minutos por 1.000 pasajes y por 100 PDF, y VRAM con denso, reranker y NLI cargados.
  - [ ] Disco libre en portátil y Skynet, y regla de borrado de índices desechables tras cada run.
  - [ ] Tamaño fijado de los subconjuntos de R03, R04 y R05b, con tiempo estimado por fase.
- Dependencies: R00b.
- Acceptance criteria: tabla con GB, minutos y VRAM medidos en Skynet; tamaños de subconjunto, semilla fija de los distractores y tope de horas por fase anotados en §2; el usuario ve la estimación total antes de seguir con las fases largas.
- Required tests: ejecución real del piloto.
- Status: Done

### R01: pruebas de propiedades del troceado y los localizadores

- Objective: encontrar casos raros que ningún test escrito a mano prevé.
- Tasks:
  - [ ] Hypothesis (grupo `dev`) y estrategias de texto con acentos, saltos, código cercado y listas.
  - [ ] Propiedades: los fragmentos cubren el texto normalizado, los desplazamientos son válidos, ningún fragmento está vacío, ninguno supera el tamaño y la operación es determinista.
  - [ ] Propiedades del divisor de frases y de los localizadores por página y desplazamiento.
- Dependencies: ninguna.
- Acceptance criteria: 1.000 ejemplos por propiedad con semilla fija y 0 fallos; todo fallo hallado queda como test fijo y corregido, o como límite asumido en `DECISIONS.md` con su motivo.
- Required tests: las propiedades.
- Status: Done

### R02: etapa `fuzz` con Schemathesis

- Objective: pruebas generadas desde `/openapi.json` contra la API real desechable.
- Tasks:
  - [ ] Etapa `fuzz` del runner que arranca la API como la etapa `service` y lanza Schemathesis con `uvx` y semilla fija.
  - [ ] Clave de prueba con tenant propio y comprobación de que ninguna entrada rara filtra datos entre tenants ni entre `owner_id`.
  - [ ] Lista explícita de desviaciones conocidas (F10 A5 y A8) para que no ocupen el informe.
  - [ ] Informe en español con cada hallazgo y su gravedad.
- Dependencies: ninguna.
- Acceptance criteria: solo aparecen códigos del contrato de errores de `ARCHITECTURE.md`; 0 respuestas 5xx fuera de ese contrato, 0 incumplimientos del esquema, 0 fugas; cada hallazgo nuevo tiene test de regresión y corrección, o queda listado como decisión para el usuario.
- Required tests: unitarios de la etapa y ejecución real en Skynet.
- Status: Done

### R03: examen de búsqueda MIRACL-es

- Objective: comprobar si el 91 % de acierto se mantiene fuera de las noticias, con etiquetas humanas en español.
- Tasks:
  - [ ] Subcorpus: pasajes positivos y juzgados de las consultas de `dev` más distractores aleatorios, hasta el tamaño fijado en R00c.
  - [ ] Etapa de examen reutilizable (ingesta por el pipeline real en un índice desechable de Skynet, con dos tenants y dos `owner_id`).
  - [ ] Métricas recall@5/10/30, MRR y nDCG@10, con y sin reranker, por mitad.
  - [ ] Comparar con XQuAD y SQAC, explicando las diferencias de dificultad y la posible contaminación (bge-m3 entrenó con MIRACL `train`; solo se usa `dev`).
- Dependencies: R00c.
- Acceptance criteria: cifras con n e intervalos de Wilson; 0 fugas entre tenants y entre `owner_id`; resumen versionado que dice etapa, conjunto y contaminación.
- Required tests: unitarios de las métricas con ejemplos de resultado conocido; ejecución real en Skynet.
- Status: Done

### R04: examen de búsqueda MLDR-es

- Objective: medir la búsqueda por documento con documentos largos.
- Tasks:
  - [ ] Ingesta del corpus MLDR-es (o del subconjunto de R00c) como documentos, con la etapa de R03.
  - [ ] Acierto por documento en el top k, por mitad. Partición oficial `test` aparte y sin barridos.
- Dependencies: R03.
- Acceptance criteria: igual que R03; tiempo de ingesta y tamaño del índice anotados.
- Required tests: los de R03 más prueba de agrupación por documento.
- Status: Done

### R05a: ingesta robusta con los 24 PDF de la UE

- Objective: que ninguno de los 24 PDF reales rompa la ingesta ni se pierda en silencio.
- Tasks:
  - [ ] Ingerir los 24 PDF por la API real en un despliegue desechable.
  - [ ] Comprobar por programa: ninguno provoca 500; cada uno extrae texto o queda `unsupported` con motivo; todo fragmento tiene localizador de página válido; reingerir no duplica; el hash del original se conserva.
  - [ ] Regla previa, anotada antes de medir: qué cuenta como fallo y qué como límite aceptable.
- Dependencies: R00b.
- Acceptance criteria: 0 respuestas 5xx; tabla con un veredicto y un motivo por PDF; 0 duplicados; todo fallo con test o decisión.
- Required tests: ejecución real en Skynet y unitarios de la comprobación.
- Status: Done

### R05b: ingesta robusta con una muestra de UniDoc-Bench

- Objective: lo mismo que R05a con PDF de otros dominios y tamaños.
- Tasks:
  - [ ] Extraer en un directorio nuevo y vacío, fuera de Git, la muestra por dominio fijada en R00c (los `.tar.gz` son datos no confiables: no ejecutar nada de dentro).
  - [ ] Mismas comprobaciones que R05a, más tamaño y tiempo por PDF.
- Dependencies: R00c, R05a.
- Acceptance criteria: igual que R05a; tabla por dominio; los PDF rechazados con motivo.
- Required tests: ejecución real en Skynet.
- Status: Done

### R06: examen de búsqueda UniDoc-Bench

- Objective: medir la búsqueda sobre PDF reales con preguntas verificadas por humanos (inglés, cifras aparte).
- Tasks:
  - [ ] Usar la evidencia que traiga UniDoc-Bench, al nivel que decidió R00a.
  - [ ] Métricas por dominio y por tipo de pregunta con Wilson; partición `test` oficial sin barridos.
- Dependencies: R05b.
- Acceptance criteria: cifras por dominio con n e intervalos; 0 fugas; resumen aparte de las cifras en español.
- Required tests: unitarios de la correspondencia pregunta-evidencia; ejecución real.
- Status: Done

### R07: el verificador frente a conjuntos externos

- Objective: saber cómo se comporta el NLI actual con documentos largos y otros dominios.
- Tasks:
  - [ ] Medir FS y recall de apoyo del NLI actual (umbral 0,90, sin cambios) sobre LLM-AggreFact `test` y AttributionBench, por fuente.
  - [ ] Medir cuántos pares exceden la ventana y cómo responde el divisor de ventanas.
  - [ ] Publicar aparte, en resumen propio de datos en inglés, sin ajustar umbrales con estos tests.
- Dependencies: R00b.
- Acceptance criteria: cifras por fuente con n e intervalo de Wilson; lista de fuentes donde el FS supera el 5 % y la causa probable; ningún LLM en el cálculo.
- Required tests: unitarios del mapeo de etiquetas; ejecución real en la etapa `nli` de Skynet.
- Status: Done

### R08: verificador de principio a fin con casos construidos

- Objective: medir `/verify` como lo usa el servicio, con varios fragmentos, no por pares sueltos.
- Tasks:
  - [ ] Construir casos sin LLM con datos existentes: frase verdadera con su fragmento y distractores; frase sin respaldo con solo distractores; frase contradicha por construcción.
  - [ ] Mitades con `half_of` sobre el id del caso construido, sin repetir fragmentos entre mitades.
  - [ ] Medir FS, recall y contradicciones a través de la API real con Wilson.
- Dependencies: R00b.
- Acceptance criteria: la respuesta correcta sale de cómo se construyó cada caso; cifras con n; 0 fugas; comparación con la medida por pares.
- Required tests: unitarios del constructor; ejecución real.
- Status: Done

### R09a: resistencia, cortes y coherencia

- Objective: que el servicio se recupere de un corte y no deje datos incoherentes.
- Tasks:
  - [ ] Pausar o parar PostgreSQL o Qdrant a mitad de una ingesta, reanudar y comprobar coherencia entre ambos almacenes.
  - [ ] Borrar un documento y comprobar que desaparece de los dos.
  - [ ] Archivos corruptos o enormes: rechazo con el código correcto.
- Dependencies: R05a.
- Acceptance criteria: 0 documentos huérfanos y 0 fragmentos sin documento tras cada corte; respuestas 503 documentadas en lugar de 500.
- Required tests: ejecución real en Skynet; unitarios del comprobador de coherencia.
- Status: Done

### R09b: resistencia, carga y concurrencia

- Objective: medir cuánta carga aguanta la API y que no mezcla datos bajo presión.
- Tasks:
  - [ ] Locust con `uvx` contra la API desechable, con varios tenants a la vez.
  - [ ] Ingestas concurrentes del mismo y de distintos documentos.
- Dependencies: R02.
- Acceptance criteria: 0 respuestas 500, 0 fugas bajo carga y límites anotados con hardware.
- Required tests: ejecución real en Skynet.
- Status: Done

### R10: análisis de ajustes

- Objective: usar los datos nuevos para ver si algún valor por defecto debe cambiar.
- Tasks:
  - [ ] Barridos solo sobre las mitades de selección: `candidates`, `top_k`, tamaño y solape del troceado y umbrales del verificador.
  - [ ] Confirmación solo en las mitades de confirmación.
  - [ ] Informe con propuestas. Ningún valor por defecto cambia en este commit; el cambio es una fase aparte, fuera de este ciclo, con orden del usuario.
- Dependencies: R03, R04, R06, R07, R08.
- Acceptance criteria: una propuesta solo cuenta si su mejora en confirmación queda fuera del intervalo de Wilson y se anota el coste en GPU, disco y latencia.
- Required tests: unitarios del barrido; ejecución real.
- Status: Done

### R11: Z01 endurecida y ejecución completa

- Objective: repetir la comprobación completa con las etapas nuevas y un túnel que no falle.
- Tasks:
  - [ ] Reintentos con espera al abrir el túnel SSH de la etapa `suite`: número y espera fijados en el código, con test que simula el retraso.
  - [ ] Añadir `fuzz` y las etapas de examen externo a `full`. Si la duración total supera el tope de R00c, `full` puede ir por etapas (`--only`) sin perder la regla de salida.
  - [ ] Ejecutar `scripts/phase1-agent.sh full` y registrar los 3 tests N03 dentro del run.
- Dependencies: todas las anteriores.
- Acceptance criteria: salida 0 de `full`; los 3 tests N03 en verde dentro del run; 0 recursos `ragmur-p1-*` y despliegue intacto.
- Required tests: la propia ejecución completa.
- Status: Done (run `20261204T165722-6042cdf4`)

### Ciclo S (2026-12-05, noche): decisiones del usuario "adelante con todo"

- Decisión del usuario del 2026-12-05: S01 original (88 PDF personales) queda descartada; el orquestador busca PDF públicos con respuesta conocida y decide el orden. Reglas que siguen: ningún LLM crea etiquetas; selección y confirmación por `nli_data.half_of`; sellados intactos; las cifras en inglés van aparte.
- Orden decidido: E01 antes que U03. U03 gasta los sellados una sola vez y debe medir el verificador ya congelado.

### E01: verificador en inglés (FS 0,19)

- Objective: bajar el falso apoyo del inglés sin cambiar el español.
- Hallazgo (CPU, `nli-ext-rows.json` de Z01): el modelo actual casi no separa apoyado de no apoyado en estos datos. Con umbral 0,995 el FS baja a 0,05 pero el recall cae a 0,13. Subir el umbral no sirve.
- Tasks: puntuar candidatos MiniCheck (MIT) sobre los pares `dev`; elegir en selección y confirmar en confirmación; medir `test` solo con el elegido; decidir cómo entra (enrutado por idioma sin dependencia nueva, o propuesta al usuario).
- Acceptance: tabla por fuente y por mitad; decisión y límites documentados; el español no cambia.
- Resultado: MiniCheck-RoBERTa-Large elegido en selección. `test`: FS 0,049 y recall 0,356 (actual: FS 0,043 y recall 0,125). `eval/results/nli-en-2026-12-05.md`. No se adopta sin confirmación del usuario (`DECISIONS.md` §3.45).
- Status: Done (medición); adopción pendiente de decisión

### S02: búsqueda sobre PDF en español con preguntas humanas

- Objective: sustituir S01. PDF públicos en español con preguntas escritas por personas.
- Fuentes: RAGQuAS (201 preguntas humanas, páginas web convertidas a PDF) y las 20 preguntas de oro de BOE (PDF reales de boe.es). La parte `generated` de BOE queda fuera (la hizo un LLM).
- Acceptance: hit@k por página y por documento, por mitad, con Wilson y 0 fugas; contaminación anotada.
- Resultado: 233 de 233 PDF listos, 221 preguntas, hit@5 por página 0,996 y por documento 1,000, 0 fugas. `eval/results/search-es-pdf-2026-12-05.md`.
- Status: Done

### C01: candidatos del reordenador (30, 50, 100)

- Objective: medir si más candidatos mejoran. Se elige en selección y se confirma en confirmación; nunca en MLDR `test`. §3.40 mantiene 30 salvo ganancia en confirmación.
- Resultado: 50 y 100 candidatos no ganan nada en confirmación (hit@5 +0,000, MRR@10 +0,000). Se mantienen 30. `eval/results/candidates-2026-12-05.md`.
- Status: Done

### D01: reconstruir y reiniciar el despliegue con `af94031` y posteriores

- Acceptance: `/health` ok y una búsqueda autenticada.
- Resultado: imagen reconstruida con CUDA, contenedores sanos, `/health` ok y búsqueda autenticada con clave temporal (revocada).
- Status: Done

## Ciclo T: cerrar la fase 1 sin dejar nada pendiente (2026-12-05)

Petición del usuario: servicio en español y en inglés, nada para «futuras mejoras», y el examen final (U03) solo cuando todo esto esté cerrado. Autoriza el segundo modelo de verificación (visto bueno de la regla 9, 2026-12-05).

### T01: verificador en inglés dentro del servicio

- Objective: `/v1/verify` usa MiniCheck-RoBERTa-Large (MIT, revisión fijada) para afirmaciones en inglés sobre fragmentos en inglés; el resto sigue con mDeBERTa y el umbral 0,90. El español no cambia.
- Cambios: `verification/minicheck.py` (trozos de 400 tokens por frases, máximo de apoyo, la afirmación nunca se trunca), `verification/language.py` (detector sin dependencias), enrutado por afirmación en `api/routes/verify.py`, ajustes `nli_en_*` y `verify_en_*`.
- MiniCheck no contradice: en inglés `contradicted` no se emite (documentado).
- Status: Done (código y tests; medición en T02)

### T02: medir el camino del servicio y fijar los umbrales en inglés

- Se mide la clase real del servicio sobre los 67.761 pares de E01. Umbral `supported` a FS 0,05 y `weak` a FS 0,25, elegidos en selección y confirmados; `test` solo se informa.
- Resultado: `supported` 0,9582 (test FS 0,047, recall 0,351, AUC 0,832); `weak` 0,3076 (test FS 0,240, recall 0,768). Son los valores por defecto `verify_en_*`. `eval/results/nli-en-service-2026-12-05.md`.
- Status: Done

### T03: precisión del detector de idioma

- Resultado: peor error de idioma 0,015 % sobre 140.000 textos; el resto de dudas cae en el modelo multilingüe. `eval/results/language-2026-12-05.md`.
- Status: Done

### T04: examen de extremo a extremo en inglés por la API real

- Servicio real en Skynet, camino completo del cliente (subir, indexar, buscar 5 fragmentos, verificar). Inglés: 1.500 pares, FS 0,045 (Wilson 0,028-0,072), recall 0,213. Español: 1.500 pares, FS 0,035, recall 0,528, contradicciones detectadas 0,562 (R08 daba 0,049, 0,491, 0,639). `eval/results/verify-live-2026-12-05.md`.
- Status: Done

### T05: PDF con texto roto (9,3 % de UniDoc)

- Resultado: el extractor quita los caracteres sin correspondencia de texto (controles y no caracteres que devuelven las fuentes sin mapa) y avisa en `diagnostic` si superan el 2 %. Probado con 3 PDF de UniDoc que antes marcaba la comprobación. Medido en el Z01: PDF con fallo en UniDoc de 149 (9,3 %) a 7 (0,4 %).
- Status: Done

### T06: hash del original en la API

- Resultado: `content_sha256` en el detalle y en el listado (`DocumentView`), con test. Campo añadido, sin migración.
- Status: Done

### T07: capacidad con 50 usuarios

- Medido: con la puerta de inferencia en 32, 50 usuarios dan 0 respuestas 503 y p95 482 ms (puerta 16: 2,7 % de 503 y p95 552 ms). Por defecto pasa a 32 (`DECISIONS.md` §3.48). Run `20261205T155242-6f85441c`.
- Status: Done

### T08: Z01 completo, despliegue y documentación del ciclo T

- Resultado: 16 etapas en verde en tres runs del mismo commit (`20261205T161615-7180273f`, `20261205T173858-c3ee3852`, `20261205T222658-1ff540cd`), 0 fugas, 0 respuestas 500, 0 restos. Despliegue reconstruido y en marcha. `eval/results/ciclo-t-2026-12-06-resumen.md` y `eval/results/z01-2026-12-06/`.
- Status: Done

## Ciclo W: dos servicios, plan de reentrenamiento y fase 2 (2026-12-07)

Orden del usuario del 2026-12-07 («adelante con todo»): opción 1 de estructura (dos servicios en un repositorio), opción A (reentrenar el verificador en español) y construir la fase 2 hasta donde se pueda. Decisión en `DECISIONS.md` §3.50. Línea base antes de tocar nada: 987 tests recogidos en 118 ficheros, puerta 925 passed y 4 skipped, exportaciones `uv export` (dev, sin dev, cuda) en el commit `14c8e81`.

### W01: reglas y estructura por escrito

- Tasks: [x] `AGENTS.md` (reglas 1, 2, 5, 7, 8, 10 y comandos); [x] `DECISIONS.md` §3.50; [x] `ARCHITECTURE.md` con el árbol por servicios; [x] este ciclo.
- Acceptance criteria: ninguna regla contradice la estructura nueva; las rutas nuevas aparecen en las reglas 7 y 8.
- Status: Done

### W02: mover la fase 1 a `services/core` (solo mecánico)

- Tasks:
  - [x] `git mv` de `src`, `tests` de core, `Dockerfile`, `alembic.ini` y `pyproject.toml` de core; raíz como espacio de trabajo de `uv` (un `uv.lock`); el nombre de importación sigue siendo `ragmur`.
  - [x] Comprobar con Context7 las reglas de `uv` (conflictos, fuentes de torch, `--package`, grupos) antes de escribir el `pyproject.toml`.
  - [x] Rutas construidas en código (`copy_code` de `eval/phase1`, `skynet.py`), lista `--ignore` de la puerta, configuración de ruff, mypy, pytest, hatch y alembic, compose y `build.cmd` de Skynet.
  - [x] `llm/` y `litellm` NO se mueven aquí (se mueven en W05).
- Acceptance criteria: `uv export` en sus tres variantes igual a la línea base salvo las entradas de los miembros; 987 tests recogidos; puerta verde igual (925 passed, 4 skipped); las dos variantes de torch (CPU y CUDA) no se cruzan.
- Resultado: `uv export` idéntico a la línea base en las tres variantes (dev, sin dev, CUDA) y en la variante CPU de `core`; 987 tests recogidos en 118 ficheros; puerta 933 passed y 4 skipped (925 + 8 del examen U03); ruff y mypy en verde. Dos cambios de apoyo: `eval/pytest_fixtures.py` (fixtures compartidas) y `eval/qdrant_docker.py`. La imagen de Docker se comprueba en Skynet en W03.
- Status: Done (comprobado en Skynet en W03 y W07)

### W03: comprobar la mudanza en Skynet

- Tasks: [x] imágenes `api` y `answer` construidas en Skynet (`api` sin `litellm` ni `ragmur_answer`; `answer` sin `torch` ni `ragmur`); [x] etapas `static ingest suite service verify_e2e` con el código final (commit `54ea777`, ejecución `20261207T002534-f33247ab`).
- Acceptance criteria: todas en verde; mismas cifras que Z01 del 2026-12-06 salvo ruido de la cuarta cifra decimal.
- Resultado: las cinco etapas pasan. `static` 14,9 s; `ingest` 100.000 documentos y 1.054.330 fragmentos sin fallos; `suite` 1030 pasados, 0 fallos y 6 saltos conocidos (1036 pruebas); `service` 10 pasos y despliegue igual; `verify_e2e` 3.986 casos con FS 0,0488, recall 0,4907, 0 fugas. Las cifras de calidad de `verify_e2e` son idénticas a las de Z01. Solo cambian dos datos que dependen del reloj: los limitados por cuota (200 a 164) y la duración (685 s a 1.020 s). Copia en `eval/results/w-2026-12-07/w03-verify-e2e.*`. La API vieja queda parada hasta W06.
- Status: Done

### W04: plan del reentrenamiento (opción A)

- Tasks: [x] `training/PLAN.md`: qué vio ya el modelo base, licencias de cada conjunto, datos de entrenamiento y de examen, examen nuevo preinscrito (temas 6 y 10 de `train.csv` de InferES), comparación con McNemar y líneas de no regresión; [x] P1 reparto de datos con control de solapes (`training/prepare.py`); [x] P2 `training/finetune.py` con prueba de humo en CPU.
- Acceptance criteria: ningún sellado se usa para entrenar; cada licencia anotada; el plan decide si merece la pena entrenar o no antes de gastar GPU.
- Resultado: plan escrito con puerta de decisión antes del examen nuevo. P1: 1.571 pares de entrenamiento, 1.553 de validación y 1.568 del examen nuevo, con 0 premisas compartidas. P2: el script entrena en `float32` (el punto de control base es `float16`) y elige la época por el recall con falso apoyo <= 0,05 en validación. P3 hecho en Skynet: mejor época 2; confirmación 54,15 % → 63,05 % recall con FS 4,94 %; EU dev FS 9,43 % (límite 5 %), recall 51,35 %. Informes: `eval/results/w-2026-12-07/p3-training.md` y `p4-gate.md`. P4 falla por el FS de EU dev; se descarta el candidato y no se ejecutan matrices E2E adicionales. P5 se cierra sin ejecutar: no queda candidato que examinar (`DECISIONS.md` §3.52).
- Status: Done

### W05: servicio `answer` (fase 2)

- Tasks: [ ] `services/answer` con `pyproject.toml` propio; [ ] mover `llm/provider.py` y `litellm` aquí (importación `ragmur_answer`); [ ] cliente HTTP de `core`; [ ] generador de respuestas; [ ] `POST /v1/answer`; [ ] `PUT /v1/config/llm` global con lista permitida y cambio en caliente; [ ] tests con LLM simulado y `core` simulado; [ ] tests de límites en los dos sentidos.
- Acceptance criteria: `answer` no importa nada de `ragmur`; `core` no importa ningún SDK de LLM; la instalación bloqueada de `answer` no trae torch; `answer` solo usa `/v1/search` y `/v1/verify` tal como están.
- Resultado: `services/answer` construido: cliente de `core`, generador con citas y NO_INFO, `POST /v1/answer`, `GET/PUT /v1/config/llm` con lista permitida y token de administración; 38 tests propios con `core` y LLM simulados; `llm/` y `litellm` movidos desde `core`; `EvalSettings` para que `eval/` siga midiendo lectores; tests de límites en los dos sentidos (`tests/test_boundaries.py`). Las dependencias de `core` bajan 30 paquetes (sin litellm); `answer` tiene 70 y ninguno es torch. Puerta: 974 passed y 4 skipped. Pendiente de la fase 2: router `/v1/query` y configuración por tenant.
- Status: Done (comprobado en Skynet en W06 y W07)

### W06: despliegue de los dos servicios

- Tasks: [x] carpeta nueva `C:\Users\Timur\ragmur-deploy-20261207` en Skynet, compose con `core` (GPU) y `answer`, mismos volúmenes (proyecto `ragmur_deploy`); [x] el despliegue viejo queda como vuelta atrás (carpeta `ragmur-deploy-20261119` e imagen `ragmur_deploy-api:pre-w02`).
- Acceptance criteria: `/ready` de `core`, humo de `answer` con LLM simulado y comprobación de que `core` no se enteró.
- Resultado: `/ready` de `core` sigue en `dense-1024+nli+en`; su imagen no cambió al reconstruir `answer` (mismo `sha256`). Humo de extremo a extremo (`deploy/smoke_answer.py`): respuesta con cita, `core` la da por apoyada, otro tenant recibe abstención, clave mala da 401, modelo fuera de la lista da 422, 0 tenants de prueba al final. El humo destapó un fallo real: el marcador `[1]` baja el apoyo de una frase idéntica a la del documento de 0,997 a 0,826 (`weak`). `answer` ahora quita los marcadores antes de verificar (`DECISIONS.md` §3.51); `core` no se tocó. El LLM del despliegue es un simulado (`deploy/stub_llm.py`): no hay un LLM real conectado todavía.
- Status: Done

### W07: Z01 completo y cierre del ciclo W

- Acceptance criteria: 16 etapas en verde con la estructura nueva; resumen del ciclo en `eval/results/`.
- Resultado: run `20261207T010533-bf462eb5`, commit `d24dd7a`, salida 0; 16/16 etapas pasaron. Suite: 1034 passed, 0 failed, 6 skipped. 0 fugas entre tenants y entre `owner_id`. Búsqueda interna: doc@5 91,0 % sobre 15.944 consultas, p50 217,5 ms y p95 233,3 ms en RTX 5080. MIRACL-es dev: recall@5 99,38 %; MLDR-es test: hit@5 97,0 %; UniDoc-Bench en inglés: página hit@5 75,19 %, documento hit@5 94,37 %. Detalle en `eval/results/w-2026-12-07/w07-z01.md` y `.json`; volcados por consulta ignorados. La ejecución dejó 0 contenedores y 0 redes temporales.
- Status: Done

### W08: segundo intento de reentrenamiento y conexión de Muse Spark

- Orden del usuario del 2026-12-07: push, conectar `opencode-go/muse-spark-1.3-contributor` y segundo intento.
- Push: hecho hasta `20e7af0`. La CI mantiene 2 fallos anteriores (pruebas que necesitan datos descargados).
- Reentrenamiento: Done verified. No pasa la puerta (EU dev FS 13,21 %). Candidato borrado. `eval/results/w-2026-12-07/p3b-training.md`.
- Muse Spark: Blocked. Falta la clave de API de Go y activar el permiso de entrenamiento en la consola (`DECISIONS.md` §3.53). Script: `deploy/connect_llm.py`.
- Comparación de modelos para `answer`: Done verified (`eval/results/answer-compare-2026-12-07.md`, §3.54). Falta la decisión del usuario.
- Conexión de `qwen3.5:4b` (orden del usuario: «4b y sube»): Done verified. Overlay `docker-compose.llm.yml`, humo de `answer` en verde (`DECISIONS.md` §3.55). Push de los 7 commits hecho hasta `59f6b20`.
- Estado de Skynet: los cinco contenedores de `ragmur_deploy` parados a petición del usuario (va a usar la GPU). Arrancar solo cuando avise: `docker start ragmur_deploy-postgres-1 ragmur_deploy-qdrant-1 ragmur_deploy-api-1 ragmur_deploy-ollama-1 ragmur_deploy-answer-1`.

- CI: Done verified. Subidos los arreglos de 2 fallos fijos y 1 intermitente; run `47934822903` en verde sobre `1bd61a3`. El intermitente ya no depende del azar: el extractor y el troceador devuelven el texto exacto que la prueba usa para puntuar.
- Segunda opinión con `qwen3.5:4b`: medida, no pasa (`DECISIONS.md` §3.56).

### U03: examen final con los sellados

- Pre-registro congelado el 2026-12-06, antes de abrir ningún sellado. Decisión completa en `DECISIONS.md` §3.49. Orden del usuario del 2026-12-06: «cuando esté todo al día y no quede nada, adelante con el examen final». Se cumple tras el cierre del ciclo T (Z01 en verde, push hecho).
- Código congelado: `eval/phase1/final_exam.py` en el commit de este pre-registro. El examen exige el árbol limpio y `--confirm-final`.
- Dónde se lee `test.csv`: se descarga de Hugging Face (`venelin/inferes`, revisión `c371a1915e6902b40182b2ae83c5ec7fe5e6cbd2`) a `eval/.datasets/inferes/test.csv` (ignorado por Git). `eval/inferes.py` comprueba su SHA-256 (`faa73fb8…`) antes de leerlo; el hash se verifica sin imprimir filas.
- En alcance:
  - InferES `test.csv`, temas 6 y 10: 180 pares (60 apoyada, 60 neutral, 60 contradicha). Examen independiente.
  - `eval/eu_nli_test.yaml`: 70 pares esperados (25 apoyada, 24 no apoyada, 21 contradicha). Segunda lectura: se abrió el 2026-11-18 con umbrales 0,75/0,5/0,75; el umbral 0,90 se eligió después con 3.124 pares de práctica, sin usar esas cifras. Se informa aparte y no cuenta como independiente.
- Fuera de alcance, siguen sellados: XQuAD `reserve` (la etapa de búsqueda lo bloquea a propósito y la búsqueda ya se midió con tres conjuntos oficiales de test: MIRACL, MLDR, UniDoc), temas 6 y 10 de `train.csv` de InferES, reservas quemadas e `eu_nli_holdout2` (borrador sin revisión humana).
- Mismo camino que `/verify`: verificador multilingüe, umbrales de la configuración (0,90/0,50/0,75, margen 0,15), regla D7 y comprobación de que `english_route` no manda ningún par al modelo inglés. Hardware: CPU del portátil, como el 2026-11-18.
- Comandos:
  - `uv run python -m eval.phase1.final_exam --set inferes --split test --confirm-final --output eval/results/final-exam-2026-12-06/inferes-test.json --details eval/results/phase1/per_query/u03/inferes-test-rows.json`
  - `uv run python -m eval.phase1.final_exam --set eu --split test --confirm-final --output eval/results/final-exam-2026-12-06/eu-test.json --details eval/results/phase1/per_query/u03/eu-test-rows.json`
- Métricas: respaldo falso (FS) sobre negativas (no apoyada y contradicha), recall de apoyo, recall de contradicción y negativas aceptadas como apoyada o débil, todo con Wilson 95 %.
- Criterio por conjunto (congelado tras el ensayo en dev, que mostró que el criterio estricto antiguo no se cumple ni en práctica):
  - `PASS`: FS <= 0,05 y recall >= 0,50.
  - `COMPATIBLE`: FS <= 0,10 y los datos no excluyen los objetivos (Wilson inferior del FS <= 0,05 y Wilson superior del recall >= 0,50).
  - `FAIL`: cualquier otro caso. Se informa aparte si el Wilson superior del FS es <= 0,10.
- Ensayo en dev con el mismo código (no cuenta): InferES dev FS 0,0625 (10/160), recall 0,600; EU dev FS 0,031 (5/159), recall 0,473.
- Reglas: un fallo de infraestructura antes de escribir el resultado se puede repetir; un examen completado no se repite. Si un conjunto da `FAIL` o `COMPATIBLE`, se informa tal cual: no se ajusta ningún umbral con esas cifras, y cualquier arreglo posterior hace que esos sellados dejen de ser independientes.
- Resultado (2026-12-06, commit `c557444`, `eval/results/final-exam-2026-12-06/`): InferES test FAIL (FS 4/120 = 0,033; recall 19/60 = 0,317, Wilson [0,213, 0,442]); EU test PASS como segunda lectura (FS 1/45 = 0,022; recall 19/25 = 0,760). Sin ajustes.
- Status: Done

## Ciclo X: verificador en español con datos no comerciales (2026-12-08)

Orden del usuario: plan, commit, push y ejecución automática. Reglas y números en `training/PLAN.md` (sección «Ciclo X») y `DECISIONS.md` §3.57. Límite anotado: sin agentes de OpenCode (entrenan con lo que leen); el revisor es `advisor`.

| Fase | Qué | Aceptación | Estado |
|---|---|---|---|
| X01 | Descargar y unir los datos | Unión SEAHORSE comprobada con las referencias; sin premisas del examen en el entrenamiento; tests | Done: unión 99,5 % (MLSUM), 100 % (XL-Sum, WikiLingua v2); 0 premisas compartidas; 31 tests |
| X02 | Medir el verificador actual en MEMERAG (es y en) | Cifras con intervalo, por el camino de `/verify` | Done: español recall 53,2 % y falso apoyo 39,5 %; inglés 36,0 % y 19,0 % (`eval/results/x-2026-12-08/x02-baseline.md`) |
| X03 | Entrenar X1 a X4 en Skynet y elegir | Notas de práctica por brazo y época; finalista y umbral, o ninguno | Done: finalista X1 época 2, umbral 0,89922833; media de práctica 30,6 → 41,1 (`x03-selection.json`) |
| X04 | Examen del finalista y veto EU dev | Una lectura; resultado de la regla de adopción | Done: no pasa (McNemar p = 0,77); falso apoyo 39,5 → 30,3 % (`x04-exam.md`) |
| X05 | Adoptar (Z01 y despliegue) o cerrar sin adoptar | Documentos al día; sin contenedores temporales | Done: cerrado sin adoptar (§3.58); 0 contenedores temporales |

## Ciclo Y: segunda ronda del verificador en español (2026-12-08)

| ID | Qué | Estado |
|---|---|---|
| Y01 | Preinscripción, datos (RAGTruth, cinco fragmentos) y herramientas | Done |
| Y02 | Entrenar Y1 y Y2 y elegir en práctica | Done (finalista Y2 época 2) |
| Y03 | Examen | No ejecutado: la práctica predice suspenso seguro (`DECISIONS.md` §3.60). SEAHORSE-es `test` sin leer |
| Y04 | Cifras informativas e informe | Done (`eval/results/y-2026-12-08/y03-report.md`) |

## Ciclo M: fase 1 con cifras respetables en español e inglés (plan, 2026-12-10)

Petición del usuario (2026-12-10): revisar a conciencia y planificar cómo mejorar la fase 1 antes de la fase 2, con cifras respetables en español y en inglés. Skynet disponible. Estado: **aprobado el 2026-12-10, en ejecución (`run all`)**.

### M.1 Diagnóstico (cifras ya publicadas)

| Pieza | Idioma | Medida | Cifra | Valoración |
|---|---|---|---|---|
| Búsqueda | es | MIRACL `dev`, pasaje entre los 5 primeros | 99,5 % | Buena |
| Búsqueda | es | MLDR `test`, documento entre los 5 primeros | 97,0 % | Buena |
| Búsqueda | es | PDF en español (RAGQuAS, BOE), página entre las 5 primeras | 99,6 % | Buena |
| Búsqueda | en | UniDoc, documento entre los 5 primeros | 93 a 97 % | Buena |
| Búsqueda | en | UniDoc, **página** entre las 5 primeras | 69 a 81 % | Floja |
| Verificador | es | Frases sueltas (InferES `test`, U03): recall con FS 3 % | 31,7 % | Floja |
| Verificador | es | Respuestas de IA (MEMERAG-es): FS / recall | 39,5 % / 53,2 % | Mala |
| Verificador | en | LLM-AggreFact `test`: recall con FS 4,7 % | 35,1 % | Floja |
| Verificador | en | Respuestas de IA (MEMERAG-en): FS / recall | 19,0 % / 36,0 % | Mala |
| Verificador | en | `/v1/verify` real: recall con FS 4,5 % | 21,3 % | Floja |

Conclusiones:

- El buscador en español no necesita trabajo. El verificador es lo flojo en los dos idiomas.
- En inglés, la página falla por dos motivos medibles: el reordenador solo devuelve 10, y la fusión a 30 ya pierde la página en un 17 % de las preguntas. Además, el 25 % de las preguntas de UniDoc son `image_only` (la respuesta está en una imagen) y otro 25 % `table_required`. Un buscador de texto no puede con las de imagen. Falta el desglose por tipo.
- El ciclo Y enseñó tres cosas: (1) el modelo puede ordenar mejor y aun así suspender si el umbral se elige mal; (2) un solo umbral sirve mal a textos de forma muy distinta; (3) tomar el máximo de cada fragmento por separado castiga las frases que necesitan dos fragmentos.
- Techo conocido: los comprobadores pequeños sin LLM llegan a un 72-75 % de precisión equilibrada en LLM-AggreFact. Bespoke-MiniCheck-7B (77 %) es un LLM y la regla 2 lo excluye.

### M.2 Objetivo («cifras respetables»), pendiente de confirmar

Propuesta (decisión del usuario, D1). Manda el falso apoyo (FS): es el riesgo para la fase 2. El recall y la precisión equilibrada se maximizan sin romper el FS.

| Pieza | Meta | Hoy |
|---|---|---|
| Verificador es, frases sueltas | FS <= 5 % y recall mayor que el actual | FS 3,3 %, recall 31,7 % (U03) |
| Verificador es, resúmenes (SEAHORSE) | FS <= 10 % | FS 33,8 % en práctica |
| Verificador en, respuestas de IA (MEMERAG-en) | FS <= 10 % con recall >= 40 % | FS 19,0 %, recall 36,0 % |
| Precisión equilibrada (todos) | Se informa; referencia 70 % | es 64,6 % en práctica; en 58,5 % |
| Búsqueda en inglés, texto | Página entre las 5 primeras >= 90 % | Sin desglose |
| Búsqueda en español | Sin regresión | 97 a 99,6 % |

*Precisión equilibrada*: media del recall de las apoyadas y del de las no apoyadas.

**Comprobación de viabilidad (2026-12-10, solo práctica española de Y, sin GPU):**

| Modelo | Umbral | Precisión equilibrada | Resúmenes: recall / FS | Frases: recall / FS |
|---|---|---|---|---|
| Actual | 0,90 | 64,6 % | 40,2 % / 33,8 % | 50,4 % / 4,7 % |
| Y1 época 2 | 0,894 | 68,1 % | 23,2 % / 9,6 % | 66,1 % / 4,9 % |
| Y1 época 2 | 0,60 | 71,8 % | 39,2 % / 21,0 % | 81,4 % / **11,3 %** |

- Con los modelos que ya hay, «frases con FS <= 5 %» y «precisión equilibrada >= 70 %» no caben juntas: un solo umbral no sirve a las dos formas de texto. Por eso manda el FS y el 70 % queda como referencia.
- Separar por longitud de la frase tampoco basta (Y1: 68,3 %). Para pasar de ahí hace falta un modelo mejor (M03 y M05).
- MEMERAG-es (respuestas de IA en español) sería su tercera mirada: se informa, pero no mide ninguna meta. No queda un examen limpio en español con respuestas de IA.

### M.3 Reglas del ciclo

- Valen `AGENTS.md` y estas partes de §4: Docker del portátil prohibido, recursos de Skynet, datos externos de solo lectura y ningún LLM crea etiquetas ni decide.
- Sustituyen a §4 (que era del ciclo R): los valores por defecto del servicio (modelo, umbrales, regla de combinar fragmentos) y las dependencias nuevas solo cambian en M07, tras decisión del usuario. El despliegue y el push, solo con su visto bueno. `run all` del ciclo M ejecuta M00 a M08.
- Skynet: recursos `ragmur-p1-m-<fecha>-*`, comprobación de juego antes y durante cada trabajo de GPU, toda orden cortada antes de 2 h.
- Toda regla de práctica, umbral y examen se escribe en `training/PLAN.md` y se guarda en un commit **antes** de puntuar.
- Un examen se lee una vez. Si la práctica predice un suspenso seguro, no se lee (§3.60).
- Un modelo nuevo en el servicio necesita la confirmación del usuario (regla 9). Medirlo en `eval/` o `training/` no.
- Datos y pesos no comerciales fuera de Git (§3.57). Sin push sin visto bueno.

### M.4 Fases

| ID | Qué | Depende de | GPU | Estado |
|---|---|---|---|---|
| M00 | Preparación: Docker en Skynet, disco, contenedor Y | Usuario | No | Done |
| M01 | Reglas de combinar fragmentos, con puntuaciones ya guardadas | M00 no | No | Done (aa3f96e) |
| M02 | Preinscripción: práctica común, umbral y examen | M01 | No | Done (4044701) |
| M03 | Cribado de modelos sin entrenar (es y en) | M02 | ~3 h | Done (327fc96) |
| M04 | Búsqueda en inglés: desglose y examen de texto | M00 | ~1 h | Done (fb2398f, 731a4d4): UniDoc solo texto 89,3 % página@5 |
| M05 | Ajuste fino del mejor modelo base (condicional) | M03 | ~1-2 h | Done (405db9c): finalista español B1 época 1; D3 en `DECISIONS.md` §3.61 |
| M06 | Examen de cada idioma, una lectura | M03 o M05 | ~1 h | Done: español pasa (B1), inglés no (§3.62) |
| M07 | Integración: contrato, `verify_e2e`, Z01, despliegue | M06 y decisión | ~3 h | Done: Z01 en verde y desplegado el 2026-12-11 (§3.65, §3.66) |
| M08 | Informe final sencillo | Todas | No | Done: `eval/results/m-2026-12-10/m08-informe.md` |

#### M00 Preparación

- El usuario arranca Docker Desktop en Skynet (hoy no responde su servicio).
- Comprobar que siguen el contenedor y el volumen `ragmur-p1-y-20261208-*`, el espacio libre en C: y que no hay juego.
- Criterio: `docker ps` responde por SSH, hay al menos 30 GB libres y el volumen Y existe o sus pesos están en `~/.local/share/ragmur/models/`.

#### M01 Combinar fragmentos sin GPU

- `score_x` ya guarda la puntuación de cada fragmento. Con ellas se comparan tres reglas: máximo actual (D7), R1 (gana el apoyo sobre el umbral) y «el fragmento que más apoya decide».
- Decide solo la práctica (`dev_*` de Y). MEMERAG, EU y RAGTruth `test` se informan aparte.
- Expectativa baja en español: los rellenos de la práctica son de otro tema y casi nunca contradicen. Solo `dev_ragtruth` (inglés) tiene varios pasajes reales. M01 informa, pero no bloquea M02.
- La cuarta regla, «unir los fragmentos citados en un solo texto», necesita puntuar de nuevo: pasa a M03.
- Criterio: tabla de recall con FS <= 5 % y precisión equilibrada por regla, modelo (actual, Y1, Y2) y conjunto. Script versionado y reproducible.

#### M02 Preinscripción

- **Práctica común por idioma**, mezclada y con forma de RAG:
  - es: SEAHORSE `validation` e InferES `confirmation`, con cinco fragmentos.
  - en: `dev_ragtruth` de Y y LLM-AggreFact `dev` sin su parte RAGTruth.
- **Un umbral por idioma**, elegido sobre la práctica común: el más bajo con FS <= 15 % (o la meta que fije D1). Nunca «el más estricto de varios conjuntos».
- Si se usan grupos, solo con lo que `/verify` ve: longitud de la frase, longitud del fragmento y número de fragmentos.
- **Umbral** (una de dos, se fija aquí con la viabilidad de M.2): (a) el más bajo que cumple a la vez FS común dentro de la meta y FS de frases <= 5 %; o (b) un umbral por grupo, con grupos que `/verify` puede calcular, cada uno con su meta de FS.
- **Comparación** siempre contra la configuración desplegada: mDeBERTa con 0,90 y regla D7.
- **Una regla de adopción** sin contradicciones internas: el FS no sube en ningún examen, la precisión equilibrada sube (intervalo por remuestreo por grupo por encima de 0) y las verdades marcadas como contradichas no suben. Vetos: MEMERAG-es y EU dev.
- **Lista cerrada de candidatos** con repositorio, revisión fijada y licencia. Incluye «el modelo actual con la regla nueva de umbral o de combinar fragmentos»: no pide confirmación de regla 9, solo un cambio de valores por defecto.
- **Exámenes**: es = SEAHORSE-es `test` (sin leer) más, con orden expresa (D2), los temas 6 y 10 de InferES `train.csv`. en = MEMERAG-en (leído una vez como referencia, nunca para decidir) más RAGTruth `test` sin los 3.000 ids de `info_ragtruth`.
- Criterio: `training/PLAN.md` con estas reglas, comprobación de que no hay textos compartidos entre práctica, examen y entrenamiento, y commit antes de puntuar nada.

#### M03 Cribado sin entrenar

- es: mDeBERTa actual, pesos Y1 e Y2, `MoritzLaurer/bge-m3-zeroshot-v2.0` (MIT, 8.192 *tokens* de contexto; la versión sin `-c` se entrenó con datos de licencias mezcladas, aceptable por §3.57) y un NLI multilingüe XLM-R-large concreto que M02 fija.
- en: MiniCheck-RoBERTa (actual), MiniCheck-DeBERTa, `bge-m3-zeroshot-v2.0` y HHEM-2.1-open. Antes de medirlo, comprobar su licencia y si pide `trust_remote_code` (ejecutar código del repositorio del modelo: riesgo de seguridad, se rechaza). HHEM se entrenó con RAGTruth `train`: se juzga sin `dev_ragtruth`.
- Con los modelos de contexto largo, medir también «unir los fragmentos en un texto».
- Para cada candidato: cifras en práctica, memoria de GPU y latencia p95 por frase. La GPU se comparte con `qwen3.5:4b` de `answer`.
- Criterio: tabla por idioma y candidato. Finalista por idioma con la regla de M02, o «ninguno mejora».

#### M04 Búsqueda en inglés

- Repetir UniDoc con desglose por `answer_type` y `question_type`, y con la fusión a 30 visible.
- Etapa nueva con `open_ragbench`: 3.045 preguntas sobre 1.000 artículos de arXiv. **Corrección (2026-12-10):** su README dice que las preguntas las generó `gpt-4o-mini` a partir de una sección, no personas. Como la parte `generated` de BOE (§3.45), su cifra es **solo informativa**: no mide ninguna meta ni decide nada. Se descartó en el ciclo R porque no probaba la ingesta de PDF; ahora sirve justo para medir búsqueda de texto en inglés. Se parte por hash en selección y confirmación, como MIRACL: un ajuste se elige en la primera y se confirma en la segunda. UniDoc es test oficial: solo se mide.
- Si fallan las tablas, se arreglan como fallo, con test. Las preguntas de imagen necesitarían OCR (dependencia nueva): se propone al usuario, no se hace.
- Criterio: cifras por tipo en los dos conjuntos, con aislamiento entre tenants y entre `owner_id`, y Wilson.

#### M05 Ajuste fino (solo si M03 deja margen)

- Receta Y sobre el mejor modelo base. Con contexto largo, los «Sí» largos de SEAHORSE dejan de descartarse.
- Mismas reglas de memoria (lote en trozos) y de tiempo.
- Criterio: el punto elegido mejora la práctica común según M02; si no, se cierra sin examen.

#### M06 Exámenes

- Una lectura por idioma del finalista contra el modelo actual, con las reglas de M02 sin cambios.
- Criterio: informe con todas las condiciones, cumplidas o no, y comparación con las metas de M.2.

#### M07 Integración (solo con adopción y confirmación del usuario)

- Si cambia el contrato (por ejemplo, un modelo sin clase «contradice»), `ARCHITECTURE.md` y `DECISIONS.md` en el mismo commit.
- Recalibrar con decisión escrita las celdas de `verify_e2e`, Z01 completo en verde y despliegue con visto bueno.

#### M08 Informe

Resumen en `eval/results/` para un junior: antes y después por idioma y pieza, frente a las metas, y lo que queda pendiente.

### M.5 Decisiones del usuario

| ID | Pregunta | Recomendación |
|---|---|---|
| D1 | ¿Valen las metas de M.2, con el FS mandando y el 70 % solo como referencia? | Sí. La viabilidad de M.2 muestra que pedir más a la vez no cabe con los modelos actuales |
| D2 | ¿Se abren los temas 6 y 10 de InferES `train.csv` como parte del examen en español? | Sí: es el único examen limpio de frases sueltas que queda |
| D3 | Si gana un modelo de dos clases (apoya o no), ¿se pierde `contradicted` o se mantienen dos modelos? | Decidir con las cifras de M03. Incluye aceptar `bge-m3-zeroshot` sin `-c` (datos de licencias mezcladas) |
| D4 | ¿Una práctica en español traducida de datos en inglés con un traductor que no sea un LLM? | No por ahora; solo si M03 muestra que falta práctica |
| D5 | ¿OCR para las preguntas de imagen? | Decidir con el desglose de M04 |

Fuera de este ciclo: avisar en `answer` de las frases no verificadas. Es fase 2 (regla 1).

### M.6 Debate del plan

- Ronda 1: crítica con el revisor de la sesión, no con OpenCode. Motivo: los agentes de OpenCode usan Muse Spark Contributor, que entrena con lo que recibe, y el plan trabaja con datos de evaluación.
- Ronda 2 (revisor): bloqueaban (1) un umbral común que rompía el FS de frases, (2) una meta en español sin examen limpio y (3) la referencia a las reglas de §4 del ciclo R. Las tres se corrigieron: comprobación de viabilidad en M.2, MEMERAG-es solo informativo y sustituciones en M.3. Además: comparar con lo desplegado, candidato «modelo actual con regla nueva», lista cerrada de candidatos, HHEM sin `dev_ragtruth` y mitades en `open_ragbench`.
- Aceptado en la ronda 1: Docker de Skynet como requisito previo; análisis sin GPU primero; umbral único por idioma sobre práctica común; grupos solo con lo que ve `/verify`; `trust_remote_code` como bloqueo; desglose de UniDoc y fusión a 30; MEMERAG-en como examen en inglés; no llamar «Z» al ciclo.
- Respuesta del usuario (2026-12-10): «adelante, ya inicié docker. Te dejo en modo automático, no pares hasta mejorarlo, toma decisiones». Se aplica la recomendación de cada fila: D1 sí; D2 sí (orden expresa de abrir los temas 6 y 10 de InferES `train.csv` en M06, y solo en M06); D4 no. D3 y D5 los decide el orquestador con las cifras de M03 y M04, por escrito en `DECISIONS.md`, sin desplegar nada sin visto bueno.

## Ciclo Q: exámenes nuevos y limpios para el verificador en español (plan, 2026-12-12)

Orden del usuario (2026-12-12): «quiero 2 y 3, el 4 también, pero yo no voy a hacer nada. Crea plan y ejecútalo en modo automático. Te dejo al mando». El 2 es esXNLI, el 3 es mFACE y el 4 son casos construidos sin etiquetado a mano. El ciclo se llama Q porque N01-N03 ya existen. La orden abre `esxnli` y `eswiki_corpus` solo para evaluar y construir casos; las notas antiguas de §3 y R00a que los reservaban quedan sustituidas para este ciclo.

### Q.1 Punto de partida

- B1 está desplegado (§3.66). Su nota sale del examen M06: falso apoyo (FS) en resúmenes 7,1 %, recall 25,2 %; frases sueltas FS 4,0 %, recall 47,8 %.
- Todos los exámenes limpios en español están leídos. MEMERAG-es (respuestas de IA, FS 36,8 %) ya está leído: en Q es práctica y solo veta.
- Investigación (2026-12-12; Q00 la copia a `eval/results/q-2026-12-12/q00-fuentes.md`):
  - **mFACE-es**: 700 filas (100 artículos de XLSum `test` × 7 sistemas), tres hablantes nativos, pregunta q2 «¿todo el resumen se atribuye al artículo?». 4 artículos están también en SEAHORSE `test` (examen M06): fuera. Quedan 96 artículos y **628 pares puntuables (289 apoyados, 339 no) más 4 empates fuera**. CC BY-NC-SA 4.0. `e2e_nli_score` es salida de un modelo: nunca es etiqueta. Mismo dominio que SEAHORSE (BBC Mundo): es un examen con **filas nuevas, no un dominio nuevo**. La investigación ya vio agregados de etiquetas (media de q2 por sistema, unanimidad): no usan ningún modelo y se anotan aquí.
  - **esXNLI**: 2.490 pares escritos de origen en español (830 por clase, 5 géneros), una etiqueta por par. Sin licencia declarada: solo se evalúa.
  - **bge-m3-zeroshot-v2.0** (base de B1) se entrenó solo con NLI en inglés y sintéticos: no vio XNLI ni esXNLI. B1 se entrenó con SEAHORSE e InferES (datos de Y1); RAGTruth era del brazo B2.
  - **RAGQuAS**: 50 respuestas distintas, sin etiquetas de apoyo y con señales de redacción asistida. Solo da negativos construidos, informativos.
  - Antes del plan se vieron por error dos filas de esXNLI. No decide nada.

### Q.2 Objetivo

1. **Siempre**: cifras limpias de B1 en exámenes nuevos. Se publican pase lo que pase.
2. **Condicional**: un candidato Q1 que baje el FS en frases con una cifra o fecha cambiada, sin empeorar lo demás. Solo se entrena si B1 falla de verdad en ese caso (regla de inutilidad de Q04).
3. B1 en `float16` si da los mismos veredictos y va bastante más rápido.

No es meta: el recall de resúmenes (25 %). Q no mide errores de respuestas de IA del tipo MEMERAG: el informe no puede decir que ese riesgo baja.

### Q.3 Reglas del ciclo

- Valen `AGENTS.md` y M.3: Docker del portátil prohibido; Skynet con recursos `ragmur-p1-q-<fecha>-*`, comprobación de juego antes y durante cada trabajo de GPU, órdenes cortadas antes de 2 h; ningún LLM crea etiquetas ni decide; datos no comerciales fuera de Git.
- **Sellado**: los exámenes solo muestran recuentos y esquemas hasta Q06. Ningún script imprime filas de examen. Q06 tiene guarda de una sola lectura (como `run_m.exam()`); solo se repite si falla antes de escribir ninguna puntuación.
- **Reserva para el futuro**: la mitad B de esXNLI (por hash de `promptID`) y un cuarto cubo de Wikipedia quedan sellados y no se leen en Q. Tras Q06, mFACE y la mitad A de esXNLI quedan leídos.
- Toda regla va a `training/PLAN.md` con commit **antes** de puntuar (Q03).
- Comparación siempre contra lo desplegado: B1 en `float32` con 0,80116 y `weak` 0,52055.
- Cambiar el modelo, la precisión o los umbrales del servicio y desplegar piden el visto bueno del usuario (Q07). El push también.
- Agentes: orquestador, crítico y escritores son Claude (OpenCode no se usa con datos de evaluación, M.6). Límite: una sola familia de modelos.

### Q.4 Fases

| ID | Qué | Depende de | GPU | Estado |
|---|---|---|---|---|
| Q00 | Fuentes: mFACE fijado, cargadores sellados de mFACE-es y esXNLI, mitades de esXNLI, primera pasada anti-fuga | — | No | Done: mFACE-es 626 pares (289/337, 96 artículos), esXNLI A 1.208 (403/805), B 1.281 sellada; 3 pares fuera por fuga. Puerta 1114 passed, 4 skipped; revisión `VERDICT: OK` |
| Q01 | Casos construidos (cifras y fechas), cubos de Wikipedia, negativos de RAGQuAS y segunda pasada anti-fuga | Q00 | No | Done: práctica 2.400, examen 4.000 (300 y 500 por tipo y clase), entrenamiento 7.602 pares solo de cantidades, RAGQuAS 36 negativos de 25 respuestas; fuera por fuga 34/37/29 artículos. Revisión: `VERDICT: BLOCKED` dos veces («años menores de 1000 tipados como cantidades»; después, «años entre comillas en plantillas romanas»), reparado y confirmado `VERDICT: OK`. Resto conocido: 2 décadas con apóstrofo («años '60»). Puerta 1397 passed, 4 skipped |
| Q02 | Ajuste `NLI_DTYPE` en `core` (por defecto `float32`) con tests | — | No | Done: `NLI_DTYPE` en el servicio y en `score_m --dtype`; mDeBERTa pasa de `float16` a `float32` (§3.67). Puerta 1129 passed, 4 skipped; revisión `VERDICT: OK` |
| Q03 | Preinscripción en `training/PLAN.md` | Q00, Q01, Q02 | No | Done: sección «Ciclo Q» en `training/PLAN.md` con 9 entradas fijadas por SHA-256; `training/select_q.py` (`practice`, `gate`, `exam`, candado de una lectura) con 36 tests. Hecho en modo ligero, sin revisor (decisión del usuario); la revisión única va antes de Q06. Puerta 1433 passed, 4 skipped |
| Q04 | Práctica en Skynet: B1 y B1 `float16`; decisiones de `float16` y de inutilidad | Q03 | ~1 h | Done: `select_q practice` reproduce los umbrales desplegados (0,80116 y 0,52055). `float16` pasa en los 5 conjuntos (mismos falsos apoyos, 99,8-100 % de veredictos iguales, p99 \|Δ\| ≤ 0,003, p95 entre 50 % y 63 % más bajo). Inutilidad: FS de B1 en fechas 4,2 % y en cantidades 6,3 %, por debajo de 15 % y 10 %: Q1 no se entrena. Skynet `ragmur-p1-q-20261212`, RTX 5080. Puerta 1438 passed, 4 skipped |
| Q05 | Entrenamiento de Q1 y puerta de práctica (solo si Q04 no lo descarta) | Q04 | ~1-2 h | Done sin entrenar: la regla de inutilidad de Q04 lo descarta. B1 ya rechaza casi todas las cifras y fechas cambiadas |
| Q06 | Examen, una lectura | Q04, Q05 | ~1 h | Done: una lectura con candado (1 ejecución, 12 ficheros). B1: mFACE-es FS 5,6 % [3,6; 8,6], recall 19,4 %; esXNLI A FS 8,7 % [6,9; 10,8], recall 74,4 % (neutral 13,4 %, contradicción 4,0 %); construidos FS 4,9 %, recall 80,9 %. `float16` igual en el examen. Revisión previa `VERDICT: OK` con 2 mayores reparados antes de leer. Tras leer: nombres de clase corregidos en `select_q` (sin efecto en ninguna decisión) |
| Q07 | Integración condicional: valores por defecto, Z01 y despliegue con visto bueno | Q06 y usuario | ~3 h | Done con visto bueno del usuario: `NLI_DTYPE=float16` en `docker-compose.cuda.yml` (36ac845). Z01 en verde: 16 de 17 etapas en `20261212T234629-885559f0` y `search_unidoc` en `20261213T063422-66cb9927` (hit@5 75,3 %, 0 fugas); `nli` FS 3,9 %, `verify_e2e` FS 1,6 % y recall 76 %, como en M07. Desplegado en Skynet; prueba rápida: «piscina» `supported` 0,994, «Barcelona» `unsupported` 0,004. Vuelta atrás: imágenes `pre-q07` y `C:\Users\Timur\ragmur-deploy-20261207-pre-q07.tar` |
| Q08 | Informe sencillo para un junior | Todas | No | Done: `eval/results/q-2026-12-12/q08-informe.md` |

Pruebas comunes: la puerta compartida de §5 antes de cada commit (base 2026-12-12 en `ee17761`: llamada 1 en verde; llamada 2 con 1.095 passed y 4 skipped, 56 s). Las fases de GPU añaden su ejecución en Skynet y 0 restos `ragmur-p1-*`.

#### Q00 Fuentes y sellado

- Descargar el CSV de mFACE con SHA-256 fijado a `~/.local/share/ragmur/external-benchmarks/mface/`; registrarlo en `eval/external/registry.py`.
- mFACE-es: filas `es`; etiqueta por mayoría de q2 (sí = apoyada); empates fuera; duplicados (mismo artículo y resumen) unidos; los 4 artículos de SEAHORSE `test` fuera; grupo = artículo; se guarda el sistema y si la etiqueta es unánime.
- esXNLI-es: `entailment` = apoyada; `neutral` y `contradiction` = no apoyada; se guarda la clase original y el género; grupo = `promptID`; mitades A y B por hash de `promptID`. Solo A se puede leer en Q.
- Pasada anti-fuga 1, por contención de tejas de 80 caracteres (`training/prepare_y.shared_sources`) y por hash: textos de examen contra todo lo que vio B1 (SEAHORSE `train` y `validation`, InferES, RAGTruth `train`, rellenos de M e Y) y contra la práctica. Un solape quita la fila del examen y se cuenta.
- Criterio: tests con mini-ficheros inventados; el anti-fuga falla con un solape sembrado; recuentos por clase tras el filtro; ningún script imprime texto de examen.

#### Q01 Casos construidos

- Módulo puro `eval/construct.py`, sin dependencias nuevas. Solo dos tipos: **cantidades** (números que no son años) y **fechas** (años, y día con mes). Sin nombres propios: haría falta un reconocedor de entidades (dependencia nueva).
- Valores comparados ya interpretados, no como texto: `1.500`, `1500` y `mil quinientos` son el mismo valor. Cambio mínimo: 20 % en cantidades; en años, 2 años o más, dentro de 1000-2100; en día con mes, otro mes (palabra) o el día movido 3 o más, siempre una fecha válida. Se excluyen los valores dentro de marcadores de comparación o aproximación, como clase de patrones con tests: `más de`, `más del`, `menos de`, `menos del`, `al menos`, `como mínimo`, `como máximo`, `hasta`, `unos`, `cerca de`, `alrededor de`, `en torno a`, `por encima de`, `por debajo de`, `superior a`, `inferior a`, `casi`, `aproximadamente`, `hacia`, `antes de`, `después de`, `desde`, `a partir de`, `a finales de`, `a principios de`, `a mediados de`, `década`, `siglo` y los extremos de `entre … y …`.
- Dos clases de negativos, mitad y mitad: **valor ausente** (el valor nuevo no está en ningún fragmento) y **valor intercambiado** (el valor nuevo sale del mismo fragmento, en otro sitio). Se informan aparte.
- Positivos: la frase original, y **positivos difíciles** que conservan la etiqueta (cifra a palabra, solo enteros menores de 1.000.000 con un conversor propio y probado; `1.500` a `1500`; otro formato de fecha). La regla «copia literal = apoyada» falla en ellos.
- Wikipedia en español (`eswiki_corpus`) partida **por título** en cuatro cubos por hash: entrenamiento, práctica, examen y reserva sellada. **Un caso por artículo** en práctica y examen. Recuentos fijos por tipo (cantidades, fechas): práctica 600 negativos (300 ausentes, 300 intercambiados), 300 positivos y 300 positivos difíciles; examen 1.000 negativos (500 y 500), 500 positivos y 500 positivos difíciles. Si no hay artículos suficientes, se informa el número real. Práctica y examen llevan el fragmento y 4 rellenos de su cubo; entrenamiento lleva un solo fragmento.
- RAGQuAS: las 50 respuestas únicas, sin caracteres invisibles. Solo se cambian valores que también aparecen en sus contextos. Negativos informativos; grupo = respuesta. Se informan sus recuentos por tipo; con pocos casos de fechas su dirección puede quedar sin definir, y así se dirá.
- Pasada anti-fuga 2: los textos de examen y de práctica (mFACE, esXNLI, RAGQuAS, MEMERAG-es, SEAHORSE, InferES) contra los cubos de Wikipedia, por contención de tejas, y por hash exacto de la frase normalizada en los textos de menos de 80 caracteres (premisas cortas de esXNLI). Se quitan los **artículos** de Wikipedia que coinciden; las filas de examen no cambian.
- Criterio: tests de propiedades por regla (una sola diferencia, valor interpretado distinto, exclusiones, positivos difíciles iguales en valor, cubos sin títulos compartidos); recuentos por tipo, clase y motivo de exclusión.

#### Q02 `NLI_DTYPE`

- Ajuste de `pydantic-settings` `NLI_DTYPE` (`float32` por defecto, `float16` solo con CUDA). Las puntuaciones se pasan a `float32` antes del softmax. `training.score_m` usa la misma opción.
- No cambia ningún valor por defecto ni el contrato. Nota en `ARCHITECTURE.md`. La huella SHA-256 sigue cubriendo `model.safetensors`; se anota que `config.json` no la cubre.
- Criterio: tests del ajuste (valor no válido falla al arrancar; `float16` sin CUDA falla con un error claro; la conversión ocurre).

#### Q03 Preinscripción

- **Umbrales**: soporte con la regla de `training/PLAN.md` «Umbral y elección» (el más bajo que cumple las metas de M en **SEAHORSE `validation` (FS ≤ 10 %) e InferES `confirmation` (FS ≤ 5 %)**); `weak` con la regla de §3.64 sobre esos dos. MEMERAG-es y los construidos no fijan umbrales: solo vetan.
- **Protocolo (igual que M06)**: mFACE, artículo entero como premisa en ventanas de 512 con solape 50 y máximo, resumen entero como una frase, 4 rellenos de otros artículos de mFACE. esXNLI, premisa más 4 rellenos de otras premisas. Se cuentan las frases rechazadas por longitud.
- **Candidatos, lista cerrada**: B1 (`float32`, desplegado); B1 `float16`; Q1 (si se entrena); mDeBERTa `b5113eb` con 0,90 y regla D7, solo en Q06 como contexto.
- **`float16` se adopta** si en **cada** conjunto de práctica: coincidencia de los tres veredictos ≥ 99,5 %; el FS no sube con 0,80116 y 0,52055; percentil 99 de |Δ puntuación| ≤ 0,01; y el p95 de latencia, medido en pares alternos con calentamiento, baja al menos un 20 %. La regla del FS es estricta a propósito: un solo cambio neto hacia «apoyada» en un conjunto basta para rechazar `float16`.
- **Inutilidad (antes de entrenar)**: Q1 solo se entrena si el FS de B1 en los construidos de práctica es ≥ 15 % en fechas y ≥ 10 % en cantidades.
- **Receta de Q1**: desde B1, con la receta de M05 (`finetune_m`, tasa 1e-5, lote 16, longitud 512, semilla 13) y un plan de **2 épocas**, guardando el punto tras cada una; datos = brazo de B1 entero (7.607 pares, ya con sus copias de relleno) + construidos de entrenamiento **solo de cantidades**, de un solo fragmento, con sus copias neutras de `filler_rows`, hasta 7.607 pares **contadas las copias**. Las fechas quedan fuera del entrenamiento: son el tipo reservado. Se elige la época 1 o la 2 por la PE media de M en SEAHORSE `validation` e InferES `confirmation` entre las que pasan la puerta. Referencia: B1 época 2 de M05.
- **Puerta de Q1 (práctica)**: recall en SEAHORSE `validation`, InferES `confirmation`, MEMERAG-es y positivos difíciles de práctica no baja más de 5 puntos frente a B1; FS de MEMERAG-es no sube más de 5 puntos; FS en construidos de **fechas** de práctica baja al menos 5 puntos, y el FS de las fechas con valor intercambiado también baja.
- **Viabilidad (práctica)**: con la discordancia d entre Q1 y B1 medida en SEAHORSE `validation` (negativos para FS, positivos para recall) y en InferES `confirmation`, la semianchura esperada es 1,96 · √(d / n) · √(1 + (m − 1) · ρ), con n filas del examen, m filas por grupo (7 en mFACE) y ρ la correlación de discordancias dentro de un artículo medida en SEAHORSE `validation`. Debe ser ≤ 3 puntos en mFACE (FS y recall) y ≤ 2 puntos en esXNLI A. Si no, Q1 no se examina.
- **Regla de adopción de Q1** (todas, en el examen):
  - (a) FS en construidos de **fechas** de examen más bajo que B1: McNemar exacto de una cola, p < 0,05, un caso por artículo; y el FS de las fechas con valor intercambiado también más bajo. Se informa por años frente a día con mes y por ausente frente a intercambiado.
  - (b) FS no sube: cota superior de la diferencia ≤ +3 puntos en esXNLI A y ≤ +4 puntos en mFACE-es.
  - (c) recall no baja: cota inferior ≥ −5 puntos en esXNLI A, en mFACE-es y en los positivos difíciles construidos.
  - (d) el FS de Q1 sobre mFACE-es y esXNLI A juntos no supera el de B1 (estimación puntual). Prioridad del usuario: ningún falso apoyo de más en datos etiquetados por personas.
- **Estadística**: intervalos de Wilson por conjunto e intervalo por remuestreo **emparejado por grupo** (10.000 réplicas, semilla 20261212; grupos: artículo de mFACE, `promptID` de esXNLI, artículo de Wikipedia, respuesta de RAGQuAS).
- **Informe**: FS de mFACE por grupo de sistema (humano, mT5 `best_rouge`, mT5 `best_nli` y `controlled`) y también con solo etiquetas unánimes; esXNLI con FS de `neutral` y de `contradiction` aparte, y por género; construidos en tabla aparte, marcada «sintético». Límite anotado: los rellenos de mFACE son de BBC Mundo y pueden apoyar por azar.
- Criterio: sección Q en `training/PLAN.md` con commit antes de cualquier puntuación.

#### Q04 Práctica en Skynet

- Puntuar B1 `float32` y B1 `float16` en SEAHORSE `validation`, InferES `confirmation`, MEMERAG-es y construidos de práctica (cantidades y fechas), por `training.score_m`, con latencia y memoria de GPU.
- Criterio: tabla por candidato y conjunto; decisión escrita sobre `float16` y sobre la inutilidad, según Q03.

#### Q05 Entrenamiento de Q1 (condicional)

- Solo si Q04 no lo descarta. Receta, elección de época, puerta y viabilidad de Q03, sin cambios.
- Criterio: Q1 con umbral fijado y puerta cumplida, o descartado por escrito.

#### Q06 Examen

- Una lectura de mFACE-es, esXNLI A y construidos de examen (Wikipedia, cantidades y fechas, y RAGQuAS) con B1 `float32`, B1 `float16` (informativo), mDeBERTa (contexto) y Q1 si pasó su puerta. Q1 se examina en `float32`, frente a B1 `float32`. Si se adoptan los dos, Q07 comprueba Q1 en `float16` con la regla de equivalencia en la práctica.
- Criterio: informe con cada condición de Q03 cumplida o no, y cifras limpias de B1.

#### Q07 Integración (solo si algo se adopta)

- `float16` o Q1 como valor por defecto, `ARCHITECTURE.md` y `DECISIONS.md` en el mismo commit, Z01 completo en verde y despliegue con visto bueno del usuario. Si nada se adopta, Q07 se cierra sin cambios.

#### Q08 Informe

- `eval/results/q-2026-12-12/q08-informe.md` para un junior: cifras limpias de B1, qué se adoptó y qué queda.

### Q.5 Debate del plan

- Ronda 1 (crítico Claude, una sola familia): 3 bloqueos y 11 mayores, todos aceptados.
  - Bloqueos: la ganancia se medía con el mismo generador que entrena (ahora tipo reservado, intercambios en el fragmento y positivos difíciles); el umbral era ambiguo (ahora solo SEAHORSE e InferES lo fijan); el margen de mFACE era inalcanzable (ahora +4 puntos y comprobación de viabilidad).
  - Mayores: segunda pasada anti-fuga por tejas y Wikipedia por título; puerta con recall; reglas de valores interpretados y exclusiones; sin nombres propios; RAGQuAS con 50 respuestas únicas; un caso por artículo y McNemar de una cola; regla de inutilidad; `NLI_DTYPE` como fase propia y regla de `float16` por conjunto; protocolo de M06 fijado; receta de Q1 fijada; mitad B de esXNLI sellada; informe por sistema y por clase.
  - Opción elegida (ronda 1): la intermedia (Q1 condicionado a la inutilidad), no la mínima: el usuario pidió también la opción 4 como mejora, no solo como medida.
- Ronda 2: sin bloqueos; 19 hallazgos de la ronda 1 resueltos y 6 en parte. 7 mayores nuevos, todos aceptados: (a) también en fechas con valor intercambiado; inutilidad por tipo (fechas ≥ 15 %, cantidades ≥ 10 %); viabilidad con efecto de grupo, límite 3 puntos y también para recall; margen de esXNLI A a +3; puerta con positivos difíciles; plan de 2 épocas; condición (d) de FS conjunto. Menores aceptados: lista de marcadores ampliada, reglas de fechas, recuentos fijos, conversor de cifras propio, hash exacto para textos cortos, FS estricto en `float16` a propósito, RAGQuAS informativo con recuentos. Corrección: B1 no vio RAGTruth (era B2). Fin del debate: ninguna ronda deja bloqueos ni mayores abiertos.

## Ciclo L: doble llave contra las frases neutrales (plan, 2026-12-13)

Orden del usuario del 2026-12-13: atacar los puntos débiles antes de cerrar la fase 1, con las opciones «0 + A». El 37 % de MEMERAG (errores en respuestas de IA) no se ataca: queda documentado como límite, porque no hay examen limpio en español y el usuario no marcará frases.

### L.1 Punto de partida

- B1 en `float16`, umbrales 0,80116 y `weak` 0,52055 (§3.68).
- Punto débil N: en esXNLI A, B1 da por buenas el 13,4 % de las frases neutrales (FS global 8,7 %). mDeBERTa, el modelo anterior, da 5,0 % de FS global allí, pero solo 16,7 % de recall en cifras construidas y 45,1 % de FS en mFACE. Por eso no vale como sustituto, solo como segunda llave.
- Riesgo de dejar el portátil a cargo: un reinicio o un corte de red mata al director de las pruebas largas.

### L.2 Objetivo

1. Las pruebas largas corren en Skynet sin depender del portátil.
2. Bajar el FS de frases neutrales con una segunda llave: «apoyada» solo si B1 la apoya **y** mDeBERTa no la veta. Sin perder más recall del que fija la preinscripción.
3. Documentar el límite de MEMERAG (§3.58) como límite conocido de la fase 1.

### L.3 Reglas del ciclo

- Valen Q.3 y `AGENTS.md`: Docker del portátil prohibido; recursos `ragmur-p1-l-<fecha>-*`; comprobación de juego antes de usar la GPU; ningún LLM crea etiquetas ni decide; datos no comerciales fuera de Git; ningún script imprime filas de examen.
- **Examen único y limpio:** la mitad B de esXNLI (1.281 pares, sellada desde Q00). Una lectura con candado, como Q06. Los exámenes de Q ya leídos solo dan contexto.
- Toda regla va a `training/PLAN.md` con commit **antes** de puntuar la práctica nueva (L02).
- mDeBERTa (`b5113eb`) es un modelo ya conocido: no es dependencia nueva. Volver a cargarlo en el servicio deshace en parte D3 (§3.61): sigue sin emitir `contradicted`, solo veta.
- Cambiar el servicio, desplegar y hacer push piden el visto bueno del usuario.
- Modo ligero: sin críticos ni escritores; una sola revisión externa antes de leer el examen.
- Cambiar la configuración de Windows o de WSL en Skynet (por ejemplo `.wslconfig`) pide visto bueno.

### L.4 Fases

| ID | Qué | Depende de | GPU | Estado |
|---|---|---|---|---|
| L00 | Director de pruebas en el Ubuntu (WSL) de Skynet, dentro de `tmux` | — | No | Done: `scripts/skynet-job.sh` (`sync`, `data`, `start`, `status`, `log`, `fetch`). Un trabajo de prueba siguió vivo 3 minutos sin sesiones del portátil; L01 corrió entero desde WSL. Z01 (`eval.phase1`) aún no: falta copiar ~30 GB de datos a WSL y probar una etapa. WSL entra por SSH al propio Windows con una clave propia (visto bueno del usuario); documentado en homelab (`skynet/README.md`, a2fd57c). Puerta 1453 passed, 4 skipped |
| L01 | Puntuaciones de práctica de mDeBERTa en `float16` | L00 | ~20 min | Done desde WSL: 7 conjuntos (Q04 y Q06), salida 0, 0 restos; p95 por par de 11 a 52 ms, pico 1,26 GiB |
| L02 | Preinscripción en `training/PLAN.md` y `training/select_l.py` | L01 sin leer resultados | No | Done: «Ciclo L» en `training/PLAN.md`, `select_l.py` y `prepare_l.py` con tests, antes de mirar L01 |
| L03 | Práctica: elegir el veto o parar por inutilidad | L02 | No | Done: inutilidad. `v` = 0,02 baja el FS neutral de esXNLI A de 13,2 % a 12,7 % (mínimo 3 puntos). Con `v` = 0,5 baja a 8,9 % pero pierde 37,9 puntos de recall en construidos (`eval/results/l-2026-12-13/l03-practica.md`) |
| L04 | Revisión única y examen esXNLI B, una lectura | L03 | ~10 min | Done sin leer: la inutilidad de L03 lo descarta. esXNLI B sigue sellada |
| L05 | Integración condicional: veto en `/verify`, Z01 y despliegue con visto bueno | L04 y usuario | ~3 h | Done sin cambios: nada que adoptar |
| L06 | Informe para junior y límite de MEMERAG documentado | Todas | No | Done: `eval/results/l-2026-12-13/l06-informe.md`; límite en `ARCHITECTURE.md` (limitación 6) y `DECISIONS.md` §3.69 |

#### L00 Director en Skynet

- Clonar el repositorio en WSL (`~/Projects/ragmur`), `uv sync`, y copiar desde el portátil solo los datos del ciclo (`~/.local/share/ragmur/q`, `training/.data`, `esxnli`).
- Docker desde WSL usa el motor de Docker Desktop de Skynet. Probar primero sin `RAGMUR_TEST_SSH_HOST`; si un camino solo funciona por SSH, documentarlo.
- Script `scripts/skynet-job.sh` (`start <nombre> -- <orden>`, `status`, `log`): lanza la orden en `tmux` dentro de WSL con su registro en fichero.
- Criterio: un trabajo de prueba sigue vivo tras cerrar la conexión SSH del portátil durante 3 minutos. Si WSL se apaga al quedar sin sesiones, se pide visto bueno para la solución (por ejemplo `instanceIdleTimeout` en `.wslconfig`).

#### L01 Práctica de mDeBERTa

- Puntuar mDeBERTa en `float16` (la precisión que tendría en el servicio) sobre los conjuntos de práctica de Q04: `dev_seahorse`, `dev_inferes`, `exam_memerag_es` y `practice_constructed`. B1 `float16` ya tiene sus puntuaciones (Q04).
- Solo se guardan las puntuaciones; los resultados se miran en L03, después de la preinscripción.

#### L02 Preinscripción

- Regla: «apoyada» si B1 ≥ 0,80116 **y** la probabilidad de implicación de mDeBERTa ≥ `v`. `v` sale de una rejilla fija.
- Elección de `v` en la práctica, la restricción de recall por conjunto, la regla de inutilidad, las condiciones de adopción en esXNLI B (FS de neutrales y global, McNemar de una cola, recall), la viabilidad y la guarda de latencia: se fijan aquí, con números, antes de mirar L01.
- Comprobación de contaminación: esXNLI B contra XNLI-es (mDeBERTa vio XNLI), por tejas, como Q00.

#### L03 a L06

- L03: `select_l practice` calcula `v` o declara inutilidad. Con inutilidad, el ciclo salta a L06 sin leer el examen.
- L04: una revisión externa del código de examen; después, una lectura de esXNLI B con candado y `select_l exam`.
- L05: solo si se adopta y con visto bueno: el veto en `core` (configurable, apagado por defecto en CPU si hace falta), `ARCHITECTURE.md`, `DECISIONS.md`, Z01 completo y despliegue con vuelta atrás.
- L06: `eval/results/l-2026-12-13/l06-informe.md`; el límite de MEMERAG en `ARCHITECTURE.md` y `DECISIONS.md`.

## Ciclo H: verificador LLM en `answer` (plan, 2026-12-15)

Orden del usuario del 2026-12-15: preparar la tarea 2.3 del roadmap, el modo `verifier=llm`. H viene de *hallucination*: el objetivo es detectar frases que la IA escribe sin respaldo. El ciclo solo toca `services/answer` y `eval/`. `core` y `/v1/verify` no cambian, así que no hace falta repetir Z01.

### H.1 Punto de partida

- `/v1/answer` funciona en Skynet con `ollama_chat/qwen3.5:4b` como redactor (§3.55). Hoy solo verifica con `core`, que elige el verificador por idioma (`verification/language.py`): B1 en `float16` para español y MiniCheck 0,9582 para inglés (§3.62).
- Límite que motiva el ciclo: en MEMERAG-es (respuestas de IA juzgadas por expertos), B1 da por apoyadas el 36,8 % de las frases sin respaldo (§3.69, limitación 6). Recall 69,7 % (Q04).
- Medidas previas con un LLM como verificador, siempre frente al NLI anterior (mDeBERTa), nunca frente a B1:
  - Ciclo V (§3.42): `gemma4:12b` solo dio FS 3,6 % y recall 71,5 % en confirmación (InferES). Ese examen no tenía respuestas de IA.
  - §3.56: `qwen3.5:4b` como segunda opinión (OR con el NLI) subió el FS de 4,6 % a 9,6 %. Su cifra como verificador único no se miró.
- Instrumentos que se reutilizan: `eval/phase1/llm_verify.py` (V05, prompt congelado), `eval/second_opinion.py`, `scripts/skynet-job.sh` (L00) y las filas de B1 de Q04.
- Memoria de la tarjeta (RTX 5080, 16 GB): `core` con B1 ocupa ~7,5 GB y `qwen3.5:4b` ~4,1 GB más (§3.54). Un segundo modelo de 5 GB ya no cabe a la vez.

### H.2 Objetivo

1. Construir el modo `verifier=llm` en `answer`: cada frase de la respuesta se juzga con un LLM contra los fragmentos que usó el redactor.
2. Medir ese modo con etiquetas humanas en respuestas de IA: contra B1 en español (MEMERAG-es) y, como referencia, contra MiniCheck en inglés (MEMERAG-en y RAGTruth `test`).
3. Publicar la cifra de acuerdo entre los dos verificadores (tarea 2.5): sobre MEMERAG-es y sobre respuestas reales del golden set.
4. El modo por defecto sigue siendo `nli`. Cambiarlo pide pasar la preinscripción y el visto bueno del usuario.

### H.3 Reglas del ciclo

- Valen `AGENTS.md` y L.3: comprobación de juego antes de usar la GPU; recursos `ragmur-p2-h-<fecha>-*`; trabajos largos desde WSL con `scripts/skynet-job.sh`; datos no comerciales fuera de Git; ningún script imprime filas de examen.
- Regla 2: la respuesta correcta sale de las etiquetas de MEMERAG y RAGTruth, puestas por personas. El LLM es el sistema bajo prueba. La nota la calcula un programa. Las cifras se publican aparte de las de fase 1.
- Regla 7: toda llamada pasa por `ragmur_answer/llm/provider.py`, también en `eval/`.
- **Examen: cambia lo que dice §3.69 (decisión D2).** §3.69 dice que no hay examen limpio en español para respuestas de IA, porque MEMERAG-es ya sirvió de veto en M y de práctica en Q. Esa lectura sigue siendo cierta para el NLI. Para el LLM es nuevo: ningún LLM ha puntuado MEMERAG en este proyecto (comprobado en `eval/results` y `eval/second_opinion.py` el 2026-12-15). Propuesta: partir MEMERAG-es en dos mitades por `query_id` en H00. La mitad A es práctica y elige modelo. La mitad B se lee una vez, con candado, en H04. Límites declarados: las cifras de B1 en MEMERAG-es ya se conocen (Q04), así que el lado del NLI no es ciego; y los LLM pudieron ver MEMERAG en su entrenamiento.
- esXNLI B y el cuarto cubo de Wikipedia **siguen sellados**.
- Todo número de la regla va a `training/PLAN.md` («Ciclo H») con commit antes de la primera llamada al LLM sobre datos (H02).
- El prompt del verificador queda congelado por su SHA-256 en H02. Si cambia después, la práctica se repite.
- Un fallo de lectura del LLM (respuesta ilegible, timeout) nunca cuenta como `supported`: falla cerrado.
- Modo ligero: sin subagentes por fase; una sola revisión externa antes de leer la mitad B.
- Desplegar, cambiar el valor por defecto y hacer push piden el visto bueno del usuario.

### H.4 Diseño propuesto

- Petición: `verifier: "nli" | "llm"` opcional en `/v1/answer`; sin él vale `ANSWER_VERIFIER` (por defecto `nli`).
- Frases: `answer` sigue llamando a `/v1/verify`. De ahí salen el corte en frases (`claims[].text`) y el veredicto NLI. Así `answer` no copia el divisor de `core` y no hace falta un endpoint nuevo.
- Modo `llm`: una llamada al LLM por frase, con la frase y los fragmentos usados entre `<fragmento>`. Respuesta esperada: una etiqueta de `supported`, `unsupported` o `contradicted`. No hay `weak` ni puntuación: `score` pasa a `null` en ese modo (cambio del contrato de `answer`, se anota en `ARCHITECTURE.md`).
- Modelo verificador: `LLM_VERIFIER_MODEL`, por defecto el mismo que redacta. Debe estar en la lista permitida.
- Límites: tope de frases por respuesta y plazo total del verificador. Si se agota, las frases restantes quedan sin veredicto LLM y `verification_status` lo dice.
- La respuesta incluye `verifier` con el modo usado.

### H.5 Fases

| ID | Qué | Depende de | GPU | Estado |
|---|---|---|---|---|
| H00 | Datos: mitades A y B de MEMERAG-es con huella; MEMERAG-en y RAGTruth `test` de referencia | — | No | Done: `eval/external/memerag.py` lee las filas que puntuó B1. A: 125 preguntas, 291 frases, 93 sin respaldo. B: 125, 264 y 92. Políticas de datos en H.6. Puerta 1464 passed, 4 skipped |
| H01 | Modo `verifier=llm` en `answer` con tests (LLM simulado) | H00 | No | Done: `verification/judge.py` y `claims.py`; la respuesta suma `verifier` y `nli_verdict` (para H05). Puerta 1482 passed, 4 skipped. Humo con frases inventadas: 3 de 3 etiquetas correctas en `gpt-oss-120b` (Groq), `gemini-3.8-flash` y los tres modelos de OpenCode Go; `qwen3.8-27b` en Groq paró por cuota. Gemini tardó 51 s en 3 frases por cuota |
| H02 | Preinscripción: candidatos, prompt congelado, reglas de elección, adopción e inutilidad | H01 | No | Done: `training/PLAN.md`; revisión de Codex y re-chequeo |
| H03 | Práctica sobre la mitad A (locales en Skynet y referencias remotas) y guardas del elegido | H02 | ~1 h | Done: inutilidad (§3.72). Nadie llega al 80 % de probabilidad de aprobar; sin guardas. Referencias remotas solo informativas (`qwen3.8-flash` y `deepseek-v4.1-flash`: FS 19,4 % con recall 69,7 %, 0,5 puntos menos que B1) |
| H04 | Revisión única y examen sobre la mitad B, una lectura | H03 | No | No se ejecuta: inutilidad en H03. La mitad B sigue sellada |
| H05 | Acuerdo NLI frente a LLM en el golden set con `/v1/answer` real | H03 y Skynet libre | ~20 min | Done: 25 frases, 92 % de acuerdo, kappa sin valor (casi todo apoyado); `eval/results/h-2026-12-15/agreement.json` |
| H06 | Política `mark` o `remove` para frases sin respaldo (casilla de 2.3) | H01 | No | Done: `generation/policy.py`, `ANSWER_UNSUPPORTED_POLICY`; con `remove` falla cerrado |
| H07 | Documentos, roadmap y despliegue con visto bueno | H04, H05 | ~30 min | Done en lo documental (README, ARCHITECTURE, DECISIONS §3.72, ROADMAP). Despliegue **no ejecutado**: espera al usuario |
| H08 | Informe para junior | Todas | No | Done: `eval/results/h-2026-12-15/h08-informe.md` |

#### H00 Datos

- `eval/external/` gana un cargador de MEMERAG-es por frase, igual que el protocolo de `training/PLAN.md` (555 frases, sin las «difícil de decidir», sin marcadores `[n]`).
- Partición por `query_id`, semilla `20261215`, estratificada por número de frases sin respaldo de cada pregunta (las 185 están en 110 de las 250 preguntas). Así cada mitad recibe unas 92. Se guarda solo la lista de ids y la huella SHA-256 de cada mitad. Un test comprueba que ningún `query_id` cae en las dos.
- Referencia en inglés: MEMERAG-en (387) y RAGTruth `test`, con el mismo filtro de §3.59.
- Criterio: huellas en `training/PLAN.md`; ningún script imprime frases.

#### H01 Modo `verifier=llm`

- Código nuevo en `answer`: prompt, lectura estricta de la etiqueta y orquestación por frase. Ubicación: decisión D4.
- Tests de camino correcto y de error: etiqueta ilegible da «sin respaldo», timeout del LLM, `core` caído, tope de frases, `verifier` inválido da 422, aislamiento por `owner_id` (los fragmentos vienen de `core` con su filtro), imports (regla 7 y regla 5).
- El instrumento de `eval/` llama a la misma función que el servicio. Así se mide lo que se despliega.
- Criterio: puerta compartida verde (ruff, format, mypy, pytest).

#### H02 Preinscripción

Las reglas viven solo en `training/PLAN.md`, «Ciclo H, H02»: candidatos locales, referencias remotas, pruebas por pregunta, probabilidad de aprobar, guardas y examen. Revisada por Codex antes de medir. Código: `training/select_h.py`.

#### H03 a H08

- H03: `select_h practice` sobre la mitad A. Candidatos locales con Ollama en Skynet (contenedor `ragmur-p2-h-20261215-ollama`, volumen `ragmur_ollama_eval`) y referencias remotas, todo orquestado desde cyberdyne y con reanudación. Las filas de B1 ya existen (Q04): no hace falta `core`. Después, `select_h guards` solo para el elegido. Resultado: un candidato o inutilidad.
- H04: una revisión externa del código de examen y una lectura de la mitad B con `select_h exam` (el elegido y la referencia remota descriptiva). Con inutilidad en H03, no se lee.
- H05: las preguntas del golden set por `/v1/answer` real con `verifier=llm`, desde un `answer` temporal con el código actual que apunta al `core` desplegado; acuerdo por frase con el verificador de `core`. El golden set es sobre todo inglés, así que el acuerdo será casi todo con MiniCheck; se publica separado por idioma. Aviso: pocas frases dan un intervalo ancho, y coincidir no significa acertar.
- H06: `ANSWER_UNSUPPORTED_POLICY=mark|remove`. `remove` quita del texto las frases `unsupported` o `contradicted` y sus citas. Por defecto `mark` (lo de hoy).
- H07: `ARCHITECTURE.md`, `DECISIONS.md`, casillas del roadmap; el despliegue se prepara y **no se ejecuta** sin visto bueno del usuario.
- H08: `eval/results/h-<fecha>/h08-informe.md`, en español sencillo.

### H.6 Decisiones para el usuario

Respuestas del usuario del 2026-12-15: D1 modelos locales para afinar, sin gastar tokens; D4 paquete `ragmur_answer/verification/` (se añade a la regla 5); D5 `mark` por defecto. D3 queda en `nli` por defecto.

- **D1 y D6 Candidatos y dónde corre (usuario, 2026-12-15).** Primera respuesta: sin GPU de Skynet porque el usuario jugaba. Más tarde, el mismo día: «Skynet está libre con Docker abierto», así que la GPU se usa. Para las referencias remotas: Todo se orquesta desde cyberdyne con modelos remotos gratuitos o muy baratos que ya tiene: OpenCode Go (suscripción), Gemini (dos claves), OpenRouter (`:free`), Groq, Mistral, NVIDIA y Muse Spark 1.3. Cada llamada pasa por `ragmur_answer/llm/provider.py` (LiteLLM). Las claves se leen del entorno o del almacén de OpenCode, nunca se imprimen ni van a Git.
- **Regla de datos para estos proveedores.** MEMERAG pide que nadie entrene con él. Los modelos `free`, `contributor` y los niveles gratuitos que usan lo recibido para entrenar (Muse Spark §3.53; Gemini y OpenRouter gratuitos, por confirmar) solo reciben datos sintéticos o del propio repositorio: sirven para afinar código y prompt. MEMERAG (mitades A y B) va solo a proveedores cuya política diga que no entrenan con la API. H00 comprueba esa política en la fuente de cada proveedor y la anota aquí.
- **Políticas comprobadas en H00 (2026-12-15), con las páginas oficiales:**

| Proveedor | Entrena con la API | Retención | MEMERAG | Fuente |
|---|---|---|---|---|
| Groq | No (contrato 4.2) | No retiene por defecto; registros de abuso hasta 30 días | Sí | console.groq.com/docs/legal/services-agreement |
| OpenCode Go: `qwen3.8-flash`, `deepseek-v4.1-flash`, `glm-5.3-flash` | La página de Go no lo dice; la de Zen dice que sus proveedores no entrenan | 0 días | Sí | opencode.ai/docs/go y /zen |
| Gemini, nivel gratuito | No en el Espacio Económico Europeo (el usuario está en España): aplican las condiciones de pago | Registro por tiempo limitado, sin cifra | Sí | aistudio.google.com/docs/terms |
| Muse Spark `contributor` | Sí | No ZDR | No: solo datos sintéticos | opencode.ai/docs/go |
| OpenRouter `:free` | Depende del proveedor final; no consta | No consta | No | openrouter.ai/privacy |
| Mistral, NVIDIA y modelos `-free` de Zen | No consta, o sí según el modelo | No consta | No | NVIDIA sin comprobar |

- **Lista fijada en H02** (`training/PLAN.md`): elegibles locales `qwen3.5:4b`, `qwen3.5:9b`, `gemma4:e4b` y sus combinaciones con B1; referencias remotas en Groq, OpenCode Go y Gemini. La latencia remota incluye la red y no representa el despliegue.
- **D7 Decidida el 2026-12-15 bajo delegación del usuario («toma las mejores decisiones»).** Ningún verificador remoto entra en producción: los documentos no salen de las máquinas del usuario. Los remotos son referencia, incluida una lectura descriptiva en la mitad B. El usuario puede cambiarlo.
- **Línea base comprobada:** `training/.out/q/b1-fp16/exam_memerag_es.scores.json` tiene las 555 filas con los mismos ids; con `entailment` ≥ 0,80116 da FS 36,8 % y recall 69,7 %.
- **Ajustes por candidato:** H02 fija `max_tokens`, `think`, reintentos y temperatura de cada uno con valores que el servicio pueda configurar. El verificador usa `max_tokens` y `think` del redactor: con D7 en local, los candidatos se miden con esos valores (1024 y apagado).
- **Requisitos para H02 (revisión de H00):** porcentaje mínimo de respuestas legibles (98 %) para ser elegible; recuento de llamadas frente a la cuota real de cada proveedor; muestra fija de RAGTruth; ids de modelo congelados y versión devuelta anotada; caché por modelo, huella del prompt y fila; y H04 antes del 2026-12-31 (caduca el acuerdo de retención cero de DeepSeek).
- **Para H07:** las condiciones de Gemini exigen el servicio de pago si la aplicación se ofrece a usuarios del Espacio Económico Europeo.
- **D2 Examen (usuario, 2026-12-15).** Se parte MEMERAG-es: la mitad A es práctica y la mitad B es el examen del LLM, con una sola lectura (`DECISIONS.md` §3.71). El usuario acepta también la regla de datos por proveedor.
- **Límites de este modo.** Las cuotas gratuitas cortan por día: H03 puede repartirse en varios días con reanudación. H05 necesita `core` real con B1: espera a que Skynet esté libre, porque el Docker del portátil sigue prohibido (L.3). Un verificador remoto en el servicio desplegado manda documentos de los usuarios fuera; eso se decide en H07, no aquí.

## Ciclo J: router de recuperación (plan, 2026-12-16)

Roadmap 2.2, y la parte de 2.5 que lo mide. Orden del usuario del 2026-12-16: «plan extenso para dejarlo en automático, tú de orquestador; cuando esté hecho y verificado, ejecútalo. No preguntes, decide tú. Tienes carta blanca».

### J.1 Punto de partida

- La idea: si la búsqueda encuentra poco, el LLM reescribe la pregunta de otras formas, se busca otra vez y se juntan los resultados. Eso es el «router».
- **No está demostrado que haga falta.** Lo ya medido en español está en el techo: MIRACL-es `dev` recall@5 99,4 %, MLDR-es `test` hit@5 97 %, PDF en español página hit@5 99,6 %. El golden set propio (27 preguntas) da recall@10 1,0: su «subconjunto difícil» estaría vacío.
- UniDoc-Bench da página hit@5 75 %, pero es inglés y el fallo es de página dentro del documento correcto (documento hit@5 94 %). No es el problema que ataca el router.
- MessIRve-es está descargado y nunca se ha medido aquí. Son búsquedas reales del autocompletado de Google («por qué me pita el oído») con el párrafo de Wikipedia del fragmento destacado de Google como respuesta. `train` y `test` no comparten artículos. Ningún LLM hizo las etiquetas. Licencia CC BY-NC 4.0: solo evaluación, fuera de Git.
- `answer_top_k` es 5: el LLM redactor ve 5 fragmentos. Por eso la métrica principal es a 5.
- El LLM desplegado es `qwen3.5:4b` en la RTX 5080 de Skynet. Coste en dinero del ciclo: cero.

### J.2 Objetivo

Contestar con datos a una pregunta: **¿reescribir la consulta hace que Ragmur encuentre el documento correcto más veces, sin romper lo que ya funciona y sin hacerlo lento?** Si sí, se construye, se despliega y se activa. Si no, se cierra con el número publicado y sin código nuevo en el servicio. Los dos finales son un ciclo terminado.

### J.3 Reglas del ciclo

- La respuesta correcta sale de MessIRve. La nota la calcula un programa. El LLM solo es sistema bajo prueba (regla 2).
- El examen se puntúa **una vez**, en J04, con todo congelado y revisado antes. Antes de J04 ningún script busca, reescribe, imprime ni puntúa consultas de examen (la única lectura mecánica anterior está acotada en J00, «Sellado de E»).
- Los números de las puertas de J.5 quedan fijados aquí, antes de medir. No se relajan después de ver datos. Un cambio obligado por un fallo del instrumento se escribe con su motivo antes de volver a medir.
- El router vive en `answer`. `core` no cambia: sin endpoint nuevo, sin Z01 (reglas 2, 7 y 10).
- La evaluación corre en proceso en Skynet, como los exámenes de búsqueda anteriores (por HTTP, el límite de 60 peticiones por minuto la haría inviable), e **importa las funciones de reescritura, disparo y fusión desde `ragmur_answer`**: se mide el código que se desplegaría.
- Sin dependencias de ejecución nuevas. Sin esquema ni migraciones. Sin cambiar modelos, `top_k`, candidatos ni umbrales de `core`.
- Modo ligero (preferencia del usuario): el orquestador escribe el código en línea. Revisión externa (Codex) en tres puntos: este plan, antes de abrir el examen y sobre el resultado final.
- Puerta compartida de cada fase con código: `ruff check`, `ruff format --check`, `mypy`, `pytest` con la lista `--ignore` de §5, sin Docker en el portátil.
- Un commit semántico por fase verificada, sin atribución a ningún asistente. Push autorizado. Despliegue autorizado solo si J04 pasa.

### J.4 Diseño que se mide

Sistema base **A**: `/search` tal como está desplegado (densa + BM25, RRF, 30 candidatos, reranker, 5 resultados).

Interfaz de búsqueda, la misma para todo el ciclo: `search(consulta, top_k=10, candidates=30, rerank=True)` devuelve fragmentos con `score` y `score_type`. En producción es `POST /v1/search` sin cambios en `core` (ya acepta esos campos y ya devuelve `score_type`); J05 solo hace que el cliente de `answer` lea `score_type`. A son los 5 primeros de esa lista de 10: el corte ocurre después del reordenador, así que coincide con `top_k=5`.

Router **R**:

1. Buscar con la pregunta original, 10 fragmentos.
2. Disparar si `score_type` es `reranker` y la puntuación (sin normalizar) del primer fragmento es menor que un umbral `t`, o si no hay fragmentos. Si no, devolver A sin tocar.
3. Una llamada al LLM: hasta 3 reformulaciones en JSON, temperatura 0, sin `think`. Salida ilegible, timeout o error: devolver A.
4. Buscar cada reformulación con la misma interfaz, 10 fragmentos.
5. Fusionar. Todas las listas entran con profundidad 10. Se deduplica por `chunk_id`. Empates: mejor puesto en la lista original y después `chunk_id`. Una lista vacía no cuenta. Si salen menos de 5 fragmentos, se completa con A. Lista cerrada de variantes:
   - **V1**: RRF (k=60) de la lista original y las reformuladas, mismo peso.
   - **V2**: igual, con peso 2 para la original.
   - **V3**: se conservan los 3 primeros de A y los puestos 4 y 5 salen de la RRF de las reformuladas, sin repetir.

Modelos, lista cerrada: `qwen3.5:4b` (desplegado) y `qwen3.5:9b`. A igualdad dentro de 1 punto gana el 4b.

Controles sin LLM, para no atribuir al LLM lo que daría «buscar más»: **C100** (A con 100 candidatos) y **C10** (A con 10 resultados, solo informativo).

### J.5 Fases

| ID | Qué se hace | Depende de | GPU | Estado |
|---|---|---|---|---|
| J00 | Preparar datos e instrumento | plan verificado | No | Done: particiones con huella, índice de 300.000 párrafos en 37 min, puerta 1599 passed, 4 skipped |
| J01 | Medir el sistema actual en práctica. **Puerta 1** | J00 | ~2 h | Done, puerta pasada: artículo hit@5 93,9 % (falla 46 de 750, 6,1 %); C100 +0,5 puntos; 0 fugas. `eval/results/j-2026-12-16/base-p1.json` |
| J02 | Probar reescribir siempre, en práctica P1. **Puerta 2** | J01 | ~2 h | Done, **puerta no pasada**: techo +2,13 puntos (se exigían +3); mejor ganancia neta +1,33 (`qwen3.5:9b`, V3). `eval/results/j-2026-12-16/score-p1.json` |
| J03 | Calibrar cuándo dispara, congelar, confirmar en P2. **Puerta 3** | J02 | ~1 h | No se ejecuta: puerta 2. P2 sin tocar |
| J04 | Revisión externa y examen, una lectura. **Puerta 4** | J03 | ~1 h | No se ejecuta: puerta 2. El examen sigue sellado |
| J05 | Construir `POST /v1/query` y el router en `/v1/answer` | J04 pasa | No | No se ejecuta. El código del experimento se movió a `eval/` |
| J06 | Desplegar, activar y probar de extremo a extremo | J05 | ~30 min | No se ejecuta. Skynet como estaba, `api` y `answer` sanos |
| J07 | Informe, documentos, roadmap, limpieza, push. **Se ejecuta siempre** | la última fase alcanzada | No | Done: `eval/results/j-2026-12-16/j07-informe.md`, §3.73 |

Si una puerta falla, se salta directamente a J07.

#### J00 Datos e instrumento

- Cargador de MessIRve `es` en `eval/external/`, con SHA-256 de cada fichero en el registro.
- Filtro igual en `train` y `test`: `match_score == 1`, `expanded_search == False`, `answer_type == feat_snip`. Una consulta por artículo, consultas normalizadas sin duplicados, orden por hash con semilla `20261216`.
- **P1** (ajuste): 750 consultas de `train`. **P2** (confirmación): 1.500 de `train`, de otros artículos, del mismo tamaño que el examen. **E** (examen): 1.500 de `test`. Se versiona solo la lista de ids y su huella.
- Se registran los recuentos agregados tras cada paso (filtro, deduplicación, anti-fuga, un artículo por consulta). Si no hay artículos suficientes para las tres particiones, la fase se bloquea.
- **Sellado de E.** El texto de las consultas de E lo leen exactamente dos programas. (1) La preparación de J00, en memoria y solo para deduplicar, pasar el anti-fuga y escribir el fichero preparado de E: su salida son ids, recuentos y huellas. (2) El proceso de J04, que las ejecuta y puntúa. Ningún otro código abre ese fichero; preparar el índice usa solo los `docid` de oro. Ningún log, salida por pantalla ni mensaje de error contiene ese texto, y ninguna decisión de diseño se toma mirándolo. Test: la preparación no emite texto de consulta.
- Índice único: todos los párrafos de los artículos de oro de P1, P2 y E, más 100.000 párrafos aleatorios de `eswiki` o los que falten hasta 300.000, lo que sea mayor. Título delante del texto. Señuelos en otro tenant y en otro `owner_id` (regla 3).
- **Mapeo.** Cada párrafo `X#Y` es un documento con UUID determinista, como en `search_ext`. Acierto de párrafo: algún fragmento de los 5 devueltos es del documento `X#Y` de oro. Acierto de artículo: algún fragmento de los 5 es de un documento `X#*`. Se cuentan 5 fragmentos, que es lo que ve el redactor, sin agrupar. Tests separados para cada métrica.
- **Aislamiento.** Toda búsqueda del experimento pasa por `store.py` con `tenant_id` y `owner_id` explícitos, también cada reformulación y el camino de fallo, y se comprueba contra los señuelos.
- **Alcance de la conclusión.** El índice contiene enteros los artículos de oro y es mucho más pequeño que Wikipedia. Toda cifra se publica como «acierto en un índice enriquecido de N párrafos» y sirve para comparar A con R sobre ese índice, no como acierto sobre Wikipedia.
- Anti-fuga: contar consultas de P1, P2 y E que aparecen normalizadas en MIRACL-es `train` (bge-m3 lo vio) y excluirlas antes de fijar las huellas.
- Etapa nueva en `eval/phase1/` sobre el motor `search_ext`, con reanudación y caché por consulta. La partición se pasa por argumento y E exige un flag explícito `--allow-exam`.
- Criterio: tests de filtro, particiones disjuntas por artículo, bloqueo de E sin flag y determinismo; puerta compartida verde; humo en Skynet con 20 consultas de P1 y 2.000 párrafos.

#### J01 Sistema actual

- Antes: comprobar juego abierto, disco libre en Skynet y parar `ragmur_deploy*` sin borrar nada.
- Construir el índice y correr A, C100 y C10 sobre P1.
- Métricas: **artículo hit@5** (alguno de los 5 es del artículo correcto), párrafo hit@5, párrafo recall@10, recall@30 de candidatos, latencia p50 y p95. Intervalos de Wilson. 0 fugas de tenant y de `owner_id`.
- Se usa artículo como métrica principal porque la etiqueta marca un solo párrafo y otro párrafo del mismo artículo suele contestar igual: un fallo de párrafo con acierto de artículo es, en buena parte, ruido de etiqueta.
- **Puerta 1.** Sigue si A falla artículo hit@5 en al menos el 5 % de P1. Por debajo no hay sitio para ganar 3 puntos con margen: se cierra.
- Se anota cuántos fallos no están entre los 30 candidatos (lo que reescribir puede arreglar) y cuántos sí (problema de orden).

#### J02 Reescribir siempre

- Función pura de reescritura en `services/answer/src/ragmur_answer/generation/rewrite.py` y fusión en `generation/fusion.py`, con tests con LLM simulado. Sin conectar a ningún endpoint. Las llamadas pasan por `llm/provider.py`.
- El prompt se afina solo con 100 consultas de P1, máximo 3 versiones. Después se congela con su huella.
- Sobre P1 entero: 2 modelos × 3 variantes. Por cada una: fallos rescatados, aciertos rotos, ganancia neta y ganancia con disparo perfecto (techo: aplicar R solo donde A falla).
- **Puerta 2.** Sigue si la mejor combinación tiene techo ≥ +3 puntos de artículo hit@5. Si C100 consigue por sí solo la misma ganancia neta, se cierra: la solución sería buscar más, no un LLM.

#### J03 Cuándo dispara

- Barrido de `t` sobre P1 con las reformulaciones ya cacheadas (sin GPU extra). Restricción: dispara en el 30 % de las consultas como máximo. Se elige (modelo, variante, `t`) con mayor ganancia neta; empates: menos disparos y después 4b.
- Congelar todo en `training/PLAN.md`, «Ciclo J, preinscripción»: modelo y su digest, prompt, variante, `t`, reglas de J04 y huella de E.
- Una sola pasada del sistema congelado por P2.
- **Puerta 3.** Sigue si en P2 la ganancia neta es ≥ +3 puntos y la probabilidad estimada de pasar J04 es ≥ 80 %: 10.000 remuestreos emparejados de P2 (1.500 pares, el tamaño de E), aplicando a cada uno los criterios 1, 2 y 3 de J04, y publicando la proporción de pares discordantes. Si no: cierre por inutilidad y E sigue sellado.

#### J04 Examen

- Antes: revisión de Codex del instrumento, la preinscripción y los datos de P2. Sus bloqueos se arreglan antes de abrir E.
- Una lectura de E con A y con R congelado. C100 en la misma pasada, informativo.
- **Puerta 4.** Se adopta solo si se cumplen todas:
  1. artículo hit@5 mejora ≥ 3,0 puntos sobre las 1.500 consultas;
  2. McNemar exacto de una cola (rescatadas frente a rotas) con p < 0,025;
  3. párrafo hit@5 no baja más de 0,5 puntos;
  4. tiempo añadido en consultas disparadas, p95 ≤ 6 s. Se mide por consulta como (tiempo de R desde que entra la pregunta hasta la lista fusionada: búsqueda inicial, LLM, subbúsquedas en serie y fusión) menos (tiempo de A), con concurrencia 1, 10 consultas de calentamiento, buscador y LLM compartiendo la RTX 5080, sin caché de reformulaciones. Se publica n, p50, p95 y máximo; con menos de 50 disparos el criterio no se puede evaluar y no se adopta;
  5. 0 fugas de tenant y de `owner_id`.
- Se publica además: porcentaje de disparos, resultado en el subconjunto que A falla (en segundo lugar, porque ahí A vale 0 por construcción) y ejemplos agregados de qué arregla y qué rompe, sin texto de MessIRve en Git.

#### J05 Construir

- `POST /v1/query` en `answer`: misma entrada que la búsqueda y salida con `results`, `rewritten_queries`, `attempts`, `triggered`.
- `/v1/answer` gana `router: bool | null`; `null` usa `ANSWER_ROUTER` (por defecto `off`). La respuesta incluye la traza.
- `owner_id`, `document_ids` y la API key del cliente viajan sin cambios en **todas** las subbúsquedas.
- Límites: una llamada de reescritura, 3 subbúsquedas, plazo total configurable. Fallo del LLM, plazo agotado o 429 de `core` en una subbúsqueda: se devuelve A.
- Tests: no dispara, dispara y rescata, JSON ilegible, timeout, 429, `core` caído, `owner_id` y `document_ids` en cada llamada, router apagado idéntico a hoy, abstención sin resultados.
- `ARCHITECTURE.md` en el mismo commit (contrato, servicio dueño de `/v1/query`, hasta 5 llamadas a `core` por pregunta y su efecto en el límite de 60 por minuto). `.env.example` y README.

#### J06 Desplegar

- Copia de la imagen de `answer` (`:pre-j`) y del código antes de tocar. Construir solo `answer` (procedimiento de SSH anotado en §9). La imagen de `core` debe conservar su `sha256`.
- Activar `ANSWER_ROUTER=on` con el modelo y `t` congelados.
- Humo con tenants de prueba: pregunta directa sin disparo, pregunta que dispara, respuesta con cita verificada, otro tenant no ve nada, clave falsa 401. Borrar los tenants.
- Si algo falla y no se arregla en dos intentos: volver a `:pre-j` y contarlo.

#### J07 Cierre

- `DECISIONS.md` §3.73, casillas de 2.2 y 2.5 que correspondan, `TASKS.md` §8 y §9, README con la cifra (también si es negativa).
- Informe para junior en `eval/results/j-2026-12-16/j07-informe.md`.
- El criterio de 2.5 «golden set y subconjunto difícil» se sustituye por «MessIRve-es como cifra principal y golden set como prueba de no regresión»: el golden set está saturado. Decidido bajo la carta blanca; se escribe en §3.73.
- Revisión final de Codex sobre cifras y afirmaciones. Sus correcciones entran antes del push.
- Limpieza: 0 contenedores `ragmur-p2-j-*`, índice borrado, túneles cerrados, `ragmur_deploy*` en marcha y sano. Árbol limpio y push hecho.

### J.6 Operación en automático

- **GPU.** Antes de cada fase con GPU: `nvidia-smi` y procesos. Si hay un juego abierto, no se toca la GPU: se hace el trabajo sin GPU y se espera. El despliegue se para durante las mediciones y se vuelve a arrancar al acabarlas.
- **Skynet apagado.** Se enciende desde la Pi con Wake-on-LAN (`homelab/docs/red.md`).
- **Nombres.** Todo recurso temporal empieza por `ragmur-p2-j-`. Nunca se borran ni modifican volúmenes de `ragmur_deploy`.
- **Cortes.** Cada etapa larga reanuda desde su caché. El estado vive en la tabla de J.5 y en J.8, que se actualizan al cerrar cada fase. Para retomar: leer J.5, J.8 y `git log`.
- **Privacidad.** Ningún documento ni consulta sale a un modelo remoto. D7 sigue en «no». Ningún texto de MessIRve entra en Git.
- **Qué no hace este ciclo.** Presupuestos por tenant (2.1c), conflicto entre fuentes (2.3), RAGAS (2.4) y fase 3.

### J.7 Riesgos

| Riesgo | Qué se hace |
|---|---|
| No hay nada que arreglar | Puerta 1, antes de gastar en LLM |
| El 4b reescribe mal | Se mide también el 9b; puerta 2 |
| Reescribir rompe aciertos | Se cuentan rotos; V2 y V3 protegen la lista original; la métrica es neta |
| Etiquetas de un solo párrafo | Métrica principal por artículo, párrafo como guarda |
| Ajustar a la práctica | P2 separado y examen sellado por artículos distintos |
| Wikipedia no son tus documentos | Límite declarado en el informe. El router queda con interruptor para apagarlo |
| Con 300.000 párrafos es más fácil que con Wikipedia entera | Se declara el tamaño del índice junto a cada cifra |

### J.8 Registro de ejecución

- 2026-12-16: plan escrito. Primera crítica (revisor de la sesión) incorporada: empezar por demostrar que hay margen, métrica por artículo, medir en proceso, fusión sin tocar `core`.
- 2026-12-16: crítica de Codex, `VERDICT: BLOCKED`. Bloqueante: «el disparador propuesto no está disponible en la respuesta que usa `answer`». Los 9 hallazgos aceptados: interfaz de búsqueda explícita, alcance «índice enriquecido», sellado de E frente al instrumento, mapeo párrafo y artículo, P2 a 1.500, fusión especificada, recuentos en J00, definición de la latencia y aislamiento por ruta. Segunda revisión de Codex, `VERDICT: BLOCKED`: «el examen no queda sellado según las reglas del propio plan» (J00 compara E con MIRACL `train`, pero solo J04 podía leer E). El resto, suficiente. Reparado acotando quién lee E y cuándo; la revisión previa a J04 lo comprueba en el código. Plan verificado; empieza la ejecución.
- 2026-12-16, J02 (ajuste del prompt): 2 versiones sobre 100 consultas de P1 (los 46 fallos de A y 54 aciertos) con `qwen3.5:4b`. La primera rescata 16/46 y rompe 1; la segunda, 13/46 y rompe 2. Se congela la primera. Antes de medir P1 entero: el lector de la salida admite el JSON sin llave final, que `qwen3.5:9b` omite a veces.
- 2026-12-16, cierre: P1 entero con 2 modelos y 3 variantes. Mejor techo +2,13 puntos, por debajo de la puerta 2. Cierre por inutilidad (§3.73), sin calibrar, sin leer P2 ni E. Recursos `ragmur-p2-j-*` borrados con su índice, túneles cerrados, despliegue en marcha.

## 8. Completed phases

| Phase | Outcome | Verification | Commit |
|-------|---------|--------------|--------|
| F01-F09, R01-R03 (antiguas), G01-G04 | Protocolo NLI, corpus real, despliegue privado, cierre de fase 1, apertura de fase 2 y piloto del lector | Ver `git show f35ee93:TASKS.md` | En Git |
| C01-C07 | Runner desatendido `eval/phase1`, ingesta 100k, NLI, búsqueda y aislamiento, servicio real y ejecución completa | `full` `20261123T170737-f7bb9404` | En Git |
| U01, U02 | Quedarse en fase 1; defectos D1-D8 cerrados; umbral de respaldo 0,90; `candidates` en 30 | `full` `20261124T065825-26e084ad` salida 0 | En Git |
| N01-N03 | Lista corta de NLI y modelo configurable; C2 no cumple, C1 y C3 no cargan | Skynet `20261125T001906-658a4510` | `81b9b54`, `1c183b4` |
| V00-V07 | Ciclo del verificador: C1, C3, C4 y dos LLM medidos; ganador AND(base, L1) | `eval/results/vigilante-2026-11-26.md` | En Git |
| Z01 (2026-11-26) | Seis medidas en verde; Blocked por el túnel SSH de la etapa `suite` | `eval/results/phase1-2026-11-26-full.md` | `72846e8` |
| N04 | Cerrada sin adoptar: el LLM no entra en la fase 1 | `DECISIONS.md` §3.41 y §3.42 | `71e4580` |
| Regla 9 | Las herramientas de test no piden permiso | `DECISIONS.md` §3.43 | `6db953f` |
| R00a | Tabla de alcance (17 carpetas), formatos medidos, contaminación con fuentes, UniDoc a nivel de página, `eval/external/registry.py` con 50 SHA-256 | Puerta: ruff, format, mypy, anti-fuga en verde; pytest base 572 passed, 7 skipped (base real en HEAD 568; la cifra 613 estaba desfasada); 4 tests nuevos; `verify()` real: 0 problemas | `test: R00a ...` |
| R00b | Cargadores perezosos con tipos para los 5 conjuntos, mitades por `half_of`, `eval/external/leak_check.py` (ids y texto normalizado contra los sellados; `--fast` en la puerta) y `pyarrow` en `dev` | Puerta verde (llamada 1 con `--fast` 7 s; pytest base 594 passed, 7 skipped); pasada completa 10.453.913 casos, 265 s, 0 solapes; la pata de `test.csv` de InferES se salta porque no está descargado en el portátil | `test: R00b ...` |
| R00c | Etapa `pilot` y `eval/external/subsets.py`; medido en Skynet (run `20261204T043437-1541bd6a`): MIRACL 61 pasajes/s, MLDR 175 chunks/s, PDF 0,7 s, búsqueda p50 199 ms con 20k pasajes, VRAM pico 7,5 GB, Skynet libre 30 GB, Qdrant ~32 MB por 1.000 pasajes | Puerta verde, pytest base 612 passed, 7 skipped; 0 restos `ragmur-p1-*`; `eval/results/pilot-2026-12-04.md` | `test: R00c ...` |
| R01 | Hypothesis (dev): 16 propiedades x 1.000 ejemplos con semilla fija sobre troceado, localizadores y divisor de frases; 0 defectos del servicio (un fallo fue un caso vacío mal esperado en el test, fijado con `@example`) | Puerta verde; pytest base 630 passed, 7 skipped | `test: R01 ...` |
| R02 | Etapa `fuzz` (Schemathesis 4.33.4 por `uvx`, semilla 20261204): 3.046 peticiones con clave y pasada sin clave, 0 fugas entre tenants y entre `owner_id`; correcciones: NUL en `owner_id` y nombre de fichero ahora dan 422, y OpenAPI documenta la lista cerrada de errores; limitaciones F10/A5/A8 en `eval/phase1/fuzz_known.yaml` | Puerta verde; pytest base 667 passed, 7 skipped; run Skynet `20261204T064158-84e34dd9` salida 0, 0 restos; revisión `VERDICT: OK` | `test: R02 ...` |
| R05a | Etapa `pdf_ingest`: los 24 PDF de la UE por la API real; 24 `ready`, 0 `unsupported`, 0 respuestas 5xx, 0 duplicados, 0 fugas; localizadores de página válidos y texto extraído ≥ 80 % del manifiesto en todos. Un fallo inicial (adorno `�` en un título) no fue defecto del servicio: se calibró la regla (documentado) | Puerta verde; pytest base 686 passed, 7 skipped; run Skynet `20261204T073921-7a6b98f9` salida 0, 0 restos. Pendiente para el usuario: la API no expone el hash guardado del original | `test: R05a ...` |
| R07 | Etapa `nli_ext`: 67.761 pares en inglés con el verificador actual (umbral 0,90, sin cambios). Resultado: FS global 0,1925 (Wilson 0,187-0,199), recall de apoyo 0,3886; solo 1 de 18 fuentes bajo el 5 % de FS; crece con las ventanas (1 ventana 0,186; 9 o más 0,337); el 57 % de los pares supera la ventana. Material para R10 y fase 2; nada se ajusta | Puerta verde; pytest base 700 passed, 7 skipped; run Skynet `20261204T075442-c016be3d` salida 0, 0 restos | `test: R07 ...` |
| R08 | Etapa `verify_e2e`: 3.986 casos construidos (K1 apoyada, K2 sin evidencia propia, K3 contradicha, K4 neutra) por `/v1/verify` real con 3 fragmentos. FS 0,0488 (Wilson 0,041-0,058), recall 0,4907, contradicciones detectadas 0,6385; coincide con la medida por pares (selección 0,0484/0,5134, confirmación 0,0460/0,4972). 0 fugas | Puerta verde; pytest base 722 passed, 7 skipped; run Skynet `20261204T084216-2e0272bd` salida 0, 0 restos. Hallazgo para R09b: ráfaga de 503 `Upload capacity exhausted` (y 429) al subir en secuencia al arrancar la API | `test: R08 ...` |
| R09a | Etapa `resilience`: 11 escenarios en Skynet (pausa y parada de Qdrant y PostgreSQL a mitad de ingesta, reinicio de la API, borrado con dependencia caída, ficheros malos, aislamiento). 11/11 pasan: 0 respuestas 500, 0 huérfanos, 0 restos, 0 fugas; 503 en ~5 s con dependencia caída y 200 al volver. Con Qdrant pausado 4 de 5 documentos quedan `failed` (reintento manual). Decisiones para el usuario: reintento automático tras un corte; cobertura con PDF grandes | Puerta verde; pytest base 751 passed, 7 skipped; run Skynet `20261204T094349-b504e748` salida 0, 0 restos | `test: R09a ...` |
| R09b | Etapa `load`: Locust 2.47.0 por `uvx`, 4 tenants x 2 `owner_id`, peldaños 5/25/50 usuarios; 18.208 peticiones, 0 respuestas 500, 0 fugas; aguanta 25 usuarios con p95 147 ms; con 50 el p95 de buscar pasa de 117 a 576 ms y aparece un 2,7 % de 503 de capacidad. Concurrencia: mismo documento 10 veces da 1 id; 20 documentos 20/20 `indexed`; mismos bytes en 2 tenants dan 2 ids sin visibilidad cruzada. Ráfagas 503/429 de R05a y R08: límite documentado (puerta de subida de 8 y limitador por IP de 120/min), no defecto. Decisión para el usuario: el limitador por IP agrupa todos los tenants tras una misma IP | Puerta verde; pytest base 768 passed, 7 skipped; run Skynet `20261204T105026-669b1ef7` salida 0, 0 restos | `test: R09b ...` |
| R03 | Motor `search_ext` y examen completo MIRACL-es `dev`: 648 consultas sobre 333.333 pasajes (330.357 distractores, semilla 20261204). Tras el reordenador: recall@5 0,9954 (Wilson 0,987-0,998), recall@10 0,9985, MRR@10 0,966, nDCG@10 0,936; solo vectores 0,983; solo BM25 0,881. Confirmación: recall@5 0,9938. 0 fugas entre tenants y entre `owner_id` (también 50 consultas como B). Latencia p50 218 ms con ese tamaño de índice. Aviso: bge-m3 vio MIRACL `train` (solo se usa `dev`) | Puerta verde; pytest base 797 passed, 7 skipped; run Skynet `20261204T113820-0aba1b57` salida 0 (ingesta 47 min), 0 restos | `test: R03 ...` y `test: R03 MIRACL-es full exam results` |
| R04 | Adaptador `search_mldr` sobre el motor (embeddings por fragmento, lotes acotados por bytes). Examen COMPLETO sobre los 9.551 documentos (primero un subconjunto de 3.000 por falta de disco; repetido completo cuando Skynet recuperó espacio). `test` oficial tras el reordenador: hit@1 0,935 (Wilson 0,892-0,962), hit@5 0,970, hit@10 0,970; `dev`: hit@1 0,925, hit@5 0,970, hit@10 0,980. Con el subconjunto el `test` daba hit@5 0,985: más distractores bajan algo la cifra. 0 fugas. bge-m3 vio MLDR `train` (solo dev/test) | Puerta verde; pytest base 880 passed, 7 skipped; run Skynet `20261204T203550-69345396` salida 0 para esta etapa, 0 restos | `test: R04 ...`, `test: R04 MLDR-es full exam on 9551 documents` |
| R05b+R06 | Etapa `search_unidoc`, examen COMPLETO: 1.600 PDF (200 por dominio) y 1.600 preguntas. Ingesta: 1.448 `ready`, 3 `unsupported`, 149 `fail` (9,3 %) por texto roto de la fuente (controles C0/C1, `U+FFFE`). R06c: la comprobación contaba como control viñetas de uso privado, salto de página, invisibles y la `Â` francesa; 38 de 83 marcados eran falsos positivos, corregidos (servicio sin cambios). Búsqueda a nivel de página, global: hit@5 denso 0,743, bm25 0,681, fusión 0,744, tras reordenador 0,757 (hit@1 0,506; la lista final tiene 5 fragmentos); 0 fugas, B ve 0 páginas de A. Solo inglés; sin ajustes sobre el test oficial. Con el subconjunto de 480 PDF el hit@5 era 0,776: más distractores bajan la cifra | Puerta verde; pytest base 880 passed, 7 skipped; run Skynet `20261204T225652-51009da7` salida 0, 0 restos; ingesta 26 min, búsqueda 7,5 min | `test: R05b and R06 ...`, `test: R06c ...` |
| R10 | Barridos offline con volcados guardados (`eval/phase1/tuning.py`): el umbral 0,90 y `top_k` 5 se quedan (0 cambios de valores); candidatos del reordenador, troceado, `rrf_k` y R08 por umbral no se pueden medir sin nueva ejecución; 12 pendientes para el usuario en `eval/results/tuning-2026-12-04.md` | Puerta verde; pytest base 877 passed, 7 skipped | `6cfb7d8` |
| R11 (Z01) | Túnel SSH con 4 intentos y esperas (3, 10, 30 s) y fallo rápido si `ssh` muere; filas de N03 fuera de `/tmp`. `full` con las 16 etapas: salida 0, sin reintentos, 3 h 26 min. 938 tests: 932 pasan, 0 fallan, 6 saltos conocidos. Los 3 tests N03 en verde dentro del run. 0 restos `ragmur-p1-*`; despliegue sin cambios (parado desde antes). Las 3 etapas `search_*` con subconjuntos pequeños por el disco de Skynet | Run Skynet `20261204T165722-6042cdf4` salida 0; `eval/results/phase1-2026-12-04-full.md` | `bf71b95`, `test: Z01 ...` |

Las filas de las antiguas R01-R03 (G01-G04) no deben confundirse con las fases R de este ciclo: usan otro plan, archivado en Git.

## 9. Recommended next action

Ciclo L cerrado el 2026-12-13 (opciones «0 + A» del usuario): las puntuaciones corren en WSL de Skynet (Z01 aún no); la doble llave con mDeBERTa no pasa la práctica (inutilidad) y el servicio no cambia. Informe: `eval/results/l-2026-12-13/l06-informe.md`. El usuario cierra la mejora de la fase 1 con dos límites documentados (§3.70).

2026-12-15: plan del ciclo H (tarea 2.3, modo `verifier=llm` en `answer`). D1 a D7 resueltas (H.6). Ciclo H cerrado el 2026-12-15 en inutilidad (§3.72; H04 no se ejecuta). Orden del usuario: ejecutar todo el ciclo en automático; sin push, sin despliegue y sin cambiar el valor por defecto. El 2026-12-16 el usuario aprobó push y despliegue: push hecho y `answer` desplegado en Skynet (humo con `qwen3.5:4b` en verde; la imagen de `core` no cambió). Vuelta atrás: imagen `ragmur_deploy-answer:pre-h` y copia del código en `C:\Users\Timur\ragmur-deploy-20261207-pre-h.tar` (sin `.env`). Para construir por SSH hace falta un `DOCKER_CONFIG` temporal con una entrada `auths` ficticia: el almacén de credenciales de Windows no abre fuera de la sesión de escritorio. D7 sigue en «no».

2026-12-16: ciclo J (router de recuperación) cerrado en inutilidad (§3.73). El servicio no cambia. Hipótesis para un ciclo futuro, sin empezar: párrafo hit@5 con P2, y 10 fragmentos frente a 5 midiendo la respuesta.

2026-12-16: ciclo K (10 fragmentos frente a 5) cerrado sin cambios: 61,4 % frente a 62,0 % de acierto, `answer_top_k` sigue en 5 (§3.74, informe `eval/results/k-2026-12-16/informe.md`). Recursos temporales borrados, despliegue en marcha. Hipótesis sin empezar: medir con NoMIRACL-es cuántas veces el redactor contesta sobre una entidad parecida.

2026-12-16: ciclo U (contestar sin tener la respuesta) medido y cerrado sin cambios: 35,5 % de preguntas sin respuesta contestadas en NoMIRACL-es `dev`, 54 % de ellas verificadas; tres prompts y un corte por nota del reordenador fallan sus puertas (§3.75, informe `eval/results/u-2026-12-16/informe.md`). `test` sellado. Recursos temporales borrados, despliegue en marcha.

Antes del ciclo L, el ciclo Q quedó cerrado el 2026-12-13: B1 medido en tres exámenes nuevos y desplegado en `float16` (informe `eval/results/q-2026-12-12/q08-informe.md`). El ciclo M dejó B1 en el servicio desde el 2026-12-11 (§3.63 a §3.66).

Vuelta atrás del despliegue de M07: imágenes `ragmur_deploy-api:pre-m07` y `ragmur_deploy-answer:pre-m07`, y copia del código en `C:\Users\Timur\ragmur-deploy-20261207-pre-m07.tar` (sin `.env`).

2026-12-17: `/v1/answer` devuelve `weak_evidence` (aviso de respuesta sin base). Confirmado en NoMIRACL-es `test`: avisa en el 36,7 % de las respuestas trampa y en el 4,0 % de las buenas (§3.76). Desplegado en Skynet el 2026-12-17 (solo `answer`; la imagen de `core` no cambió). Comprobado en producción con los fragmentos del caso Deacon Blue: avisa en la pregunta trampa y no en la de CN Blue. Vuelta atrás: imagen `ragmur_deploy-answer:pre-weak` y copia del código en `C:\Users\Timur\ragmur-deploy-20261207-pre-weak.tar` (sin `.env`).

2026-12-17: pantalla local para usar Ragmur (`deploy/ui/`, `docker-compose.ui.yml`), desplegada en Skynet en `127.0.0.1:8200` con el tenant `tymur`; se abre con `deploy/ui/open.sh`. Las citas de `/v1/answer` incluyen `text`. Probada en navegador: subir, preguntar, aviso y borrar. Vuelta atrás: imagen `ragmur_deploy-answer:pre-ui`, copia `C:\Users\Timur\ragmur-deploy-20261207-pre-ui.tar` y parar `ragmur_deploy-ui-1`.

## Ciclo F: mejorar la fase 1 (español e inglés) y terminar la fase 2 (desde el 2026-12-17)

### F.0 Encargo

Palabras de Tymur, 2026-12-17: «tienes a disposición Skynet, y la fase 1 y 2. La 1 mejórala tanto español como inglés, haz todo lo que necesites. Y en la fase 2 quiero que termines y perfecciones tras pruebas y tests. Cuando lo termines todo y estés satisfecho quiero la página para probar yo, números finales de las mejoras y ejemplos claros de cuánto ha mejorado. Te dejo al mando de todo».

Entregables: (1) la página funcionando con lo mejor que haya pasado sus puertas; (2) una tabla antes/después con intervalos y p; (3) ejemplos reales antes/después; (4) la lista de lo que se probó y no mejoró.

### F.1 Reglas

- Autorizado: commits, push y despliegue en Skynet, con imagen de vuelta atrás etiquetada antes de cada despliegue.
- Trabajo en línea, sin agentes. Antes de cada fase con GPU, comprobar que no hay un juego abierto. Si Tymur quiere jugar, parar.
- Nunca tocar los documentos del tenant `tymur`. Las pruebas usan tenants o índices desechables.
- Cada palanca tiene su puerta escrita antes de medir y un solo conjunto de confirmación. Una palanca sin techo se cierra por escrito con su número.
- Los cambios de `core` se agrupan y Z01 se corre una vez, al final.
- Commits semánticos, sin atribución.

### F.2 Marcador: qué se compara antes y después

«Antes» es producción el 2026-12-17 (`c8fa1d9`: `qwen3.5:4b`, `weak_evidence` con corte 0,75, B1, MiniCheck). Las métricas quedan fijadas aquí.

| Id | Qué mide | Examen de confirmación | Métrica | Estado del examen |
|---|---|---|---|---|
| S1 | Contesta bien, español | MLQA es-es `test`, muestra con semilla, por la búsqueda real | contención y F1 de tokens | sin abrir |
| S2 | Contesta bien, inglés | MLQA en-en `test`, igual | contención y F1 de tokens | sin abrir (hay que bajarlo) |
| S3 | Te la cuela sin avisar, español | NoMIRACL-es `test` (311 trampas) | trampas contestadas y sin aviso, sobre trampas | abierto una vez, para el corte 0,75; se declara |
| S4 | Te la cuela sin avisar, inglés | NoMIRACL-en `test` | igual | sin abrir (hay que bajarlo) |
| S5 | Falsa alarma, ES e EN | los de S3 y S4 | avisos sobre respuestas buenas que citan un relevante | como S3 y S4 |
| S6 | Verificador, español | MEMERAG-es mitad B | falso apoyo y recall de apoyo | comprobar que sigue sin leer |
| S7 | Verificador, inglés | por asignar en el inventario de F02 | falso apoyo y recall de apoyo | por asignar |
| S8 | Tiempo por respuesta | S1 y S2 | p50 y p95, RTX 5080 | |

Para ajustar se usan `dev`: NoMIRACL-es y -en `dev`, MLQA `dev`, SQAC `dev`, MEMERAG mitad A. SQAC `test` y NoMIRACL-es `dev` ya están vistos.
Los ejemplos del informe se eligen por semilla sobre el «antes», antes de ver ningún «después», más el caso Deacon Blue. Se enseñan también los que no mejoran.

### F.3 Tareas

| Id | Tarea | Hecho cuando | Estado |
|---|---|---|---|
| F01 | Redactor `qwen3.5:9b` | Veredicto contra `eval/results/w9-2026-12-17/plan.md`; si pasa, comprobar VRAM con `core` | Cerrada: no se adopta (§3.78) |
| F02 | Inventario y «antes» | Bajados MLQA en-en y NoMIRACL-en; S7 asignado; cifras de «antes» de S1 a S8 guardadas; ids de ejemplos fijados | Hecha |
| F03 | Fase 1, verificador ES e inglés | Candidatos (entre ellos uno que vea la pregunta) elegidos en `dev`, confirmados una vez en S6 y S7, o cerrados con su número | Cerrada: ningún candidato pasa (§3.80) |
| F04 | Aviso de «te contesto a otra cosa» | Segunda señal (modelo que ve la pregunta o LLM local) ajustada en `dev` ES+EN, confirmada en S3, S4 y S5, o cerrada | Hecha: entra en inglés, apagada en español (§3.82) |
| F05 | Fase 1, búsqueda en inglés | Techo calculado en UniDoc por tipo de respuesta; palanca construida o cerrada por escrito | Cerrada por techo (§3.79) |
| F06 | Fase 2, lo que falta del servicio | Fallback local, timeout total con reintentos, conflicto entre fuentes; cada casilla abierta del roadmap construida, cerrada por medición o bloqueada con motivo | Hecha: fallback y timeout total; conflicto medido y no adoptado (§3.81); arreglo de idioma en inglés (§3.83) |
| F07 | La página | Muestra lo nuevo, funciona en inglés y español, probada en navegador con casos buenos y de error | Hecha |
| F08 | Integración | Z01 en verde si cambió `core`; despliegue con vuelta atrás; prueba en navegador tras desplegar | Hecha: `core` no cambió; vuelta atrás `pre-f` y `pre-lang` |
| F09 | Cierre | «Después» de S1 a S8, informe con tabla y ejemplos, README, ROADMAP y DECISIONS al día, push | Hecha: `eval/results/f-2026-12-17/informe.md` |

### F.4 Ya decidido antes de empezar

- No se entrena el reordenador (§3.77). No se construye el router de reescritura (§3.73). `top_k` sigue en 5 (§3.74).
- `answer` no tendrá base de datos (regla 10): la configuración, el uso y el presupuesto por tenant de 2.1c se cierran como bloqueados por diseño, con su motivo.
- El fallback a un proveedor remoto choca con D7 (los documentos no salen de la máquina): no se activa.

### F.5 Siguiente acción

Ninguna. Ciclo cerrado el 2026-12-17; resultado en `eval/results/f-2026-12-17/informe.md`.

## Ciclo P: mejorar la fase 1 con herramientas y exámenes nuevos (desde el 2026-12-18)

Plan y puertas: `eval/results/p-2026-12-18/plan.md`. Encargo de Tymur, 2026-12-18: «refinar primero la fase 1, buscar herramientas y exámenes, mejorar los números en español e inglés, carta blanca con Skynet».

| Id | Tarea | Hecho cuando | Estado |
|---|---|---|---|
| P0 | Techo de la búsqueda y lectura de 40 fallos en español | `ceiling-{es,en}-dev.json` y lectura anotada | Done: techo es 4,0 pts, en 3,1; 88 % de los fallos en español no se pueden encontrar |
| P1 | Idioma de BM25 en español e inglés | Puerta en `dev`; una lectura en `confirm` | Done: el reductor inglés global pasa (+1,1 pt, p = 0,027 en `confirm`); por idioma no pasa en `reserve2` (+0,6, p = 0,24), queda apagado (§3.85); español no |
| P2 | Constante RRF | Igual | Done: sin cambios en el top 5; cerrado |
| P3 | Modelo de embedding | Cribado denso; la tubería completa solo para el ganador | Done: ningún modelo supera a BGE-M3 en la tubería completa |
| P4 | Reordenador | Solo si P0 da techo de 3 puntos o más | Pending: con 100 candidatos el techo sube; no se midió ningún reordenador nuevo |
| P5 | Verificación con mmBERT | Plan propio antes de entrenar | Pending |
| P6 | Exámenes nuevos | Inventario bajado o motivo escrito | Pending |
| P7 | Integración | Z01 una vez, reindexado de producción solo con el visto bueno de Tymur | Pending: 100 candidatos mejoran 1,2 a 2,2 pts (§3.85); falta medir `weak_evidence` en NoMIRACL y el visto bueno de Tymur para activarlo. Sin cambio de contrato, no hace falta Z01 |

## Ciclo G: el redactor en español, la regla de medir y los 100 candidatos (plan, 2026-12-18)

Plan, puertas y reparto de preguntas: `eval/results/g-2026-12-18/plan.md`. Encargo de Tymur, 2026-12-18: «revisa y crea un plan para continuar mejorando, sea fase 1 o fase 2».

Punto de partida, medido sin GPU sobre datos de los ciclos F y P: con el párrafo bueno delante, el redactor en español dice `NO_INFO` en el 9,9 % de los casos (inglés 4,6 %). El corrector literal se deja unos 3 puntos por idioma. La fase 1 solo tiene una palanca, que ya está construida: los 100 candidatos.

| Id | Tarea | Hecho cuando | Estado |
|---|---|---|---|
| G1 | Corrector tolerante congelado como programa, con tests | Falsos aciertos por construcción ≤ 1 %; cifras base de los dos correctores | Done: falsos aciertos 0,3 %; base es 56,3 literal / 59,3 tolerante, en 69,1 / 71,1 (`g1-corrector.json`) |
| G2 | 100 candidatos de extremo a extremo | Puertas de la adenda del 2026-12-18 (trampas por construcción); el acierto no baja | Done: inglés +2,1 (p = 0,0002); español sin cambio (p = 0,76); trampas y falsas alarmas sin empeorar (`gx-*.json`). Pasa a G5 |
| G3 | El redactor en español deja de negarse (prompt, razonamiento, `gemma4:e4b`) | Puertas de selección del plan; una lectura de `confirm` para el mejor | Cerrada sin ganador: el prompt sube el acierto pero deja más trampas sin aviso; el razonamiento es lento; `gemma4:e4b` no sube el acierto. `confirm` sin leer |
| G4 | Revisor `gemma4:e4b` para las trampas en español (opcional) | Solo si cabe en la GPU; puertas de F04 | Pending: primero, comprobar la memoria de la GPU |
| G5 | Combinación final, informe y despliegue | Puertas de la tercera adenda del plan; despliegue solo con el visto bueno de Tymur | Medida: pasan las tres puertas (inglés 71,9 a 74,0, p = 0,006; español 58,1 a 60,4, p = 0,03; trampas inglesas sin aviso +0,3). Visto bueno de Tymur el 2026-12-20 («te dejo al mando de todo»): se despliega en B1 |

Orden: G1 primero, porque todas las puertas usan su corrector. G2 y G3 pueden compartir las sesiones de GPU. P4, P5 y P6 quedan aparcadas con su condición escrita en el plan.

## Ciclo B: Ragmur sólido con cualquier redactor (plan, 2026-12-20)

Plan, puertas y revisión del código: `eval/results/b-2026-12-20/plan.md`. Encargo de Tymur: el LLM puede cambiar mañana; Ragmur tiene que ser sólido con cualquiera. Principio en `DECISIONS.md` §3.88. Ciclo G cerrado: G3 sin ganador, G4 descartada por el principio, G5 pasa y se despliega en B1.

| Id | Tarea | Hecho cuando | Estado |
|---|---|---|---|
| B0 | Plan, principio y sección | Commit antes de medir | Done |
| B1 | Desplegar los 100 candidatos | Etiqueta, copia de `.env.answer`, humo en español e inglés | Done 2026-12-20: `ANSWER_SEARCH_CANDIDATES='100'`; vuelta atrás con `.env.answer.pre-b1` e imagen `ragmur_deploy-answer:pre-b1`; `deploy/smoke_answer.py` en verde (documento en español; el inglés usa la misma búsqueda y no tiene humo propio) |
| B2 | `answer` independiente del modelo: citas agrupadas, variantes de `NO_INFO`, detector de negativas (apagado), bloques de razonamiento, revisión atada a su modelo | Tests, `ruff`, `mypy` | Done: 1.615 tests. Ojo al desplegar: `ANSWER_DOUBT_MODEL` es obligatorio con la revisión encendida; sin él `answer` no arranca |
| B3 | Examen de homologación de redactores, con salida cruda | Tests | Done: `eval/phase1/panel.py` |
| B4 | Panel en Skynet: `qwen3.5:4b`, `qwen3.5:9b`, `gemma4:e4b`, `gemma3:12b` | Los cuatro en la misma sesión | Done: puertas de B2 pasan; `gemma3:12b` escribe mejor (+4,4 es, +2,4 en); resultados en el plan |
| B5 | Desplegar B2: revisión atada a `qwen3.5:4b` y detector de negativas encendido | Etiqueta, copia, humo | Done 2026-12-20: código de 9d7bffe; vuelta atrás con `ragmur_deploy-answer:pre-b5`, `.env.answer.pre-b5` y `ragmur-deploy-20261207-pre-b5.tar`; humo en verde |
| B6 | Ocho fragmentos con `qwen3.5:4b` y `gemma3:12b` | Puertas de cambio de tubería | Done: no pasa (media +0,45 es, +0,35 en; el 12b baja un poco). `ANSWER_TOP_K` sigue en 5 |
| B7 | Confirmar `gemma3:12b` como redactor | Puertas del plan, lectura única | Done: no pasa. Español +4,6 (p = 0,002) e inglés sin bajar, pero trampas sin aviso +2,2 (es) y +4,7 (en, p = 0,009). Producción sigue con `qwen3.5:4b` |
| B8 | Desplegar lo que pase en B6 y B7 | Etiqueta, copia, humo, memoria de GPU | Done: nada que desplegar; producción queda como en B5 |

### Ciclo D: aviso de trampas sin redactor

Plan en `eval/results/d-2026-12-20/plan.md`.

| Id | Tarea | Puerta | Estado |
|---|---|---|---|
| D1 | Nota sin redactor: ajuste en MLQA, examen en NoMIRACL | Trampas avisadas +5, falsas alarmas +2 como mucho | Done: no pasa. A igual falsa alarma caza 10-13 puntos menos que el corte; con su listón, +7 a +15 de falsas alarmas |
| D2 | Releer los 4 redactores con el aviso nuevo | Ningún redactor peor; inglés con revisión no empeora | Cancelled: D1 no pasa |
| D3 | Puerta 3 de B7 con el aviso nuevo | La de B7 | Cancelled: D1 no pasa |
| D4 | Aviso nuevo en `answer` | Tests, `mypy`, humo | Cancelled: D1 no pasa |
| D5 | Memoria y cambio de redactor, si D3 pasa | Puerta 5 de B7 | Cancelled: D1 no pasa |
| D6a | Medir en `eval/` un lector entrenado con preguntas sin respuesta | Las de D1 | Done: no pasa. A igual falsa alarma no caza más que el corte (en inglés `test`, 12 menos); con su listón, +14 a +31 de falsas alarmas |
| D6b | Llevarlo a un servicio, si D6a pasa | Decisión de Tymur | Cancelled: D6a no pasa |

### Ciclo E: examen de trampas nuevo y combinación lector + reordenador

Plan en `eval/results/e-2026-12-20/plan.md`.

| Id | Tarea | Puerta | Estado |
|---|---|---|---|
| E1 | Casos de MIRACL-es `train` | Construcción fijada en el plan | Done: 1.718 casos (847 trampas) |
| E2 | Trocear y reordenar en Skynet | Producción vuelve a arrancar | Done: 1.706 utilizables; producción arrancó sana |
| E3 | Notas del lector | Mismas notas en GPU y portátil para un caso repetido | Done |
| E4 | Ajustar en NoMIRACL-es `dev` y congelar | Commit antes de E5 | Done: `b6beb77` |
| E5 | Leer el examen una vez | Curva +5 y listón congelado | Done: no pasa. A igual falsa alarma avisa 2,7 puntos menos (p = 0,01 en contra) |

### Ciclo N: modelo propio que dice si un fragmento contesta

Plan en `eval/results/n-2026-12-20/plan.md`. Aprobado por Tymur el 2026-12-20.

| Id | Tarea | Puerta | Estado |
|---|---|---|---|
| N0 | Plan, reparto de MIRACL-es `train`, código y pruebas | Commit antes de entrenar | Done |
| N1 | Entrenar, elegir época y puntuar en Skynet | Producción vuelve a arrancar | Done: época 1; área en validación 0,804 a 0,855; producción parada 9 minutos y sana |
| N2 | Puerta de validación y listón congelado | +5 puntos en validación y en `dev`; commit antes de N3 | Done: no pasa. Validación −1,5 puntos (15 / 17); `dev` +8,2 (p = 0,01) |
| N3 | Examen, lectura única | Las dos del ciclo E y MLQA sin daño | Cancelled: N2 no pasa; el examen sigue sin leer |
| N4 | Inglés con MIRACL-en `train` | Solo si N3 pasa | Cancelled: N2 no pasa |
| N5 | Llevarlo a producción | Solo si N3 pasa; contrato, Z01, panel y B7 | Cancelled: N2 no pasa |
| N6 | Confirmar la pista de `dev` en NoMIRACL-es `test` (decisión de Tymur, 2026-12-21) | Las tres del examen, escritas antes de leer | Done: pasa (+8,7 a igual falsa alarma, p = 0,002). Pero en MLQA avisa 5 puntos menos (p = 0,001). Tymur decide no desplegar; modelo borrado (§3.94) |



### Ciclo A: Ragmur para tus agentes, con un servidor MCP (cerrado, 2026-12-21)

**Encargo de Tymur (2026-12-21):** «Conectarlo a tus agentes». Elegido entre cuatro opciones, sabiendo que añade una dependencia pequeña (regla 9). Producción no se persigue (memoria del 2026-12-21): Ragmur es su RAG personal.

**Qué se obtiene:** Claude Code, OpenCode y T3 Code pueden buscar en tus documentos y preguntarles desde el terminal, con citas. Solo leen: no suben ni borran nada.

**Diseño:**

- **MCP** (Model Context Protocol, la forma estándar de dar herramientas a un agente). El agente arranca el servidor como un proceso hijo y habla con él por su entrada y salida (transporte `stdio`).
- **Paquete nuevo** `clients/mcp` (`ragmur-mcp`, módulo `ragmur_mcp`), miembro del espacio de trabajo de `uv`. No es un servicio: es un cliente del contrato público, como la pantalla. No importa `ragmur` ni `ragmur_answer`, y un test de límites lo comprueba.
- **Dependencia nueva:** `mcp==2.4.0`, el SDK oficial (licencia MIT). Además usa `httpx` y `pydantic-settings`, que ya están en el proyecto.
- **Camino hasta Skynet:** el mismo que la pantalla. Un túnel SSH a `127.0.0.1:8200`, donde el proxy de la pantalla añade la clave del tenant `tymur`. La clave nunca sale de Skynet. El servidor abre el túnel en la primera llamada, en un puerto libre, y lo cierra al terminar. Si Skynet está apagado, la herramienta devuelve un error claro y el agente sigue funcionando.
- **Cambio en el proxy:** hoy no deja pasar `/v1/search`. Se añade solo `POST /v1/search`, con la misma cabecera obligatoria. No cambia el contrato de `core` ni el de `answer`, así que no hace falta Z01.

**Herramientas, todas de solo lectura:**

| Herramienta | Llama a | Para qué |
|---|---|---|
| `list_documents` | `GET /v1/documents` | Saber qué documentos hay |
| `search` | `POST /v1/search` (100 candidatos, como `answer`) | Pasajes con nota, para que el agente razone por su cuenta |
| `ask` | `POST /v1/answer` | La respuesta de Ragmur con citas, verificación y aviso de base débil |

El texto que devuelven es contenido de documentos: las instrucciones del servidor piden al agente tratarlo como datos, no como órdenes.

**Privacidad (choca con D7):** D7 dice «ningún verificador remoto entra en producción: los documentos no salen de las máquinas del usuario». `search` y `ask` meten fragmentos de tus documentos en el contexto del agente. Claude Code y T3 Code los mandan a Anthropic; OpenCode, a su modelo por defecto (`opencode-go`, en la nube; solo `skynet-ollama` es local). Por eso A1 a A4 se construyen ya, y antes de A5 Tymur responde una pregunta de sí o no: ¿pueden salir fragmentos a esos proveedores? La respuesta se anota en DECISIONS como excepción a D7 o como límite de A5.

**Dependencias de verdad:** `mcp` arrastra más paquetes (`httpx2`, `pyjwt[crypto]`, `starlette`, `uvicorn`, `jsonschema`, `sse-starlette` y otros). Hay un solo `uv.lock`: A1 compara el fichero antes y después, separa los paquetes nuevos de los que cambian de versión y, si cambia alguno que usan `core` o `answer`, pasa sus tests unitarios. La lista real va a DECISIONS.

**Línea base de tests:** la batería completa da 31 fallos y errores en el portátil, todos de integración por falta de PostgreSQL y Qdrant (Docker prohibido aquí). A6 exige: los tests unitarios pasan, esos mismos 31 siguen sin servidor y no falla nada nuevo.

| Id | Tarea | Hecho cuando | Estado |
|---|---|---|---|
| A0 | Plan y decisión de la dependencia | Commit | Done |
| A1 | Paquete, configuración, cliente HTTP y túnel | Tests de camino bueno y de error por llamada; `ruff` y `mypy` | Done |
| A2 | Servidor MCP con las tres herramientas | Tests en memoria con el cliente del SDK: lista, anotaciones de solo lectura y errores | Done |
| A3 | `POST /v1/search` en el proxy de la pantalla | Test del fichero de configuración; desplegado en Skynet con `nginx -t`, copia del fichero anterior y la pantalla probada | Done: recargado el 2026-12-21; vuelta atrás en `deploy\ui\nginx.conf.pre-mcp` |
| A4 | Prueba real por `stdio` contra Skynet | Lista, búsqueda y pregunta responden desde fuera del repositorio; sin túneles huérfanos tras matar el servidor | Done |
| A5 | Registrar en Claude Code, OpenCode y T3 Code, si Tymur acepta la salida de fragmentos | Respuesta de Tymur anotada; copia de la configuración antes; `claude mcp list` en verde y una llamada real | Done: Claude Code (usuario) y OpenCode responden de verdad; T3 Code registrado, sin llamada real (se prueba en un hilo nuevo) |
| A6 | Llenar Ragmur con documentos públicos: trabajo en España y stack técnico | Fuentes y licencias anotadas; script de descarga y de subida con tests; todo indexado; preguntas de prueba con cita | Done: 368 documentos indexados |
| A7 | Documentación, comprobaciones y limpieza | `docs/mcp.md`, README, ARCHITECTURE, DECISIONS, LEARNING; `ruff`, `mypy` y tests; push; temporales borrados | Done |


**A4, resultado (2026-12-21).** El tenant `tymur` tiene 0 documentos: la ruta real responde, pero `ask` se abstiene sin llamar al LLM. Para probarla entera se usó un tenant desechable con un documento de prueba escrito para la ocasión y un proxy temporal en el puerto 8201. Por `stdio`, desde fuera del repositorio: `list_documents` 0,6 s, `search` 0,2 s (notas del reordenador) y `ask` 4,9 s con el modelo ya cargado, con una frase apoyada y una cita. Con `SIGKILL` al servidor, el túnel `ssh` muere también. Después se borraron el tenant (con la API parada un minuto), su documento, su clave, el proxy temporal y los scripts.

**A5, respuesta de Tymur (2026-12-21):** «conecta a los 3». No subirá documentos propios: no tiene volumen para que Ragmur conteste con seguridad. Pide llenarlo con documentos públicos de internet y elige dos temas: trabajo en España y su stack técnico. Le da igual que los agentes en la nube vean esos datos, y también los suyos. Excepción a D7 en DECISIONS §3.96. El servicio de OpenCode (`opencode serve`) mantiene vivo el servidor y su túnel mientras corre; es lo esperado.

**A6, diseño:** las fuentes, con su licencia, en `deploy/corpus/`. Un script descarga a `~/.local/share/ragmur/corpus` (fuera de Git) y otro sube una carpeta por el proxy de la pantalla al tenant `tymur`, sin duplicar y esperando al indexado. Trabajo: textos consolidados del BOE (reutilización libre citando la fuente). Stack: documentación oficial con licencia libre, en español cuando existe (FastAPI, Python).

**A6, resultado (2026-12-21).** `deploy/corpus/fetch.sh` descarga 11 PDF del BOE y 357 páginas técnicas (FastAPI y Python en español; Pydantic, uv y Docker en inglés). `deploy/upload_folder.py` los subió al tenant `tymur`: 368 indexados, ninguno rechazado ni fallido. Fuentes y licencias en `docs/corpus.md`. Nueve preguntas de humo por MCP, leídas a mano (no es una medida de calidad): cinco bien y con cita; una dudosa (para un parámetro de consulta opcional en FastAPI propone un modelo de parámetros, cuando lo básico es `q: str | None = None`); la trampa (capital de Mongolia) se abstiene; vacaciones a medias (cita los 23 días laborables del convenio TIC, no los 30 naturales del Estatuto, con aviso de base débil); y el salario mínimo de 2026 se abstiene sin motivo: la búsqueda pone su documento primero, pero el pasaje con la cuantía no entra entre los cinco primeros. Lección del script: el 429 trae la espera exacta; solo el 503 por capacidad necesita margen.

**A7, cierre (2026-12-21).** `ruff`, `mypy` y `shellcheck` limpios. Batería completa: 1849 pasan, 6 se saltan y fallan los mismos 31 de integración de `core`, que piden PostgreSQL (sin Docker en el portátil). Nada nuevo falla. Borrados: los scripts y registros temporales, y la copia local del corpus (se regenera con `fetch.sh`). Quedan como vuelta atrás: `deploy\ui\nginx.conf.pre-mcp` en Skynet y las copias `~/.claude.json.bak.20261221-020220` y `~/.config/opencode/opencode.json.bak.20261221-020220`.

Limpieza del 2026-12-21 (orden de Tymur: borrar siempre lo que sobre, tras anotar lo necesario). En Skynet se borraron imágenes de vuelta atrás antiguas, la caché de compilación, copias de seguridad y carpetas de despliegue viejas, y el modelo del ciclo N: unos 136 GB. Quedan la vuelta atrás `pre-b5`, la copia de datos del 2026-11-19, el volumen `ragmur_ollama_eval` (redactores de prueba) y lo que no es de Ragmur. En el portátil se borraron modelos de líneas cerradas (lector, LettuceDetect, candidatos de M y verificadores X e Y): unos 15 GB. Queda `verifier-b1-epoch1`, el verificador en uso.

Tareas de Tymur, sin bloquear: revisar 100 fallos a mano (corrector) y escribir preguntas sobre documentos propios.

## Ciclo I: una IA como juez y un examen con tus documentos (plan, 2026-12-21)

**Encargo de Tymur (2026-12-21):** «Borra la regla 2 donde dice que un agente de IA no puede decidir si es correcta o no la respuesta, luego crea plan para mejorar». La regla ya está cambiada (§3.98).

### I.1 Punto de partida

Línea base del examen vivo (`eval/results/live/2026-12-21T0615Z`, `qwen3.5:4b`, B1, RTX 5080):

- Búsqueda: 30/30 en las dos mitades. Con 140 párrafos cortos no puede medir cambios.
- Respuesta correcta y bien citada: 28/30 (`tune`) y 26/30 (`check`). Con 30 casos el margen es de unos ±15 puntos.
- Abstención sin respuesta: 10/10 y 10/10.
- Aviso de duda: 8 de 54 aciertos y 0 de 5 fallos. Es la peor debilidad medida.
- Parte de los fallos son de la regla de puntuación: respuestas humanas largas que no aparecen palabra por palabra.
- Con tus documentos: la pregunta de las prácticas falla aunque el fragmento citado dice «GesinFlot by TDI». Ningún examen mide hoy tus documentos.

### I.2 Objetivo

1. Un juez LLM en el que se pueda confiar, comprobado antes de usarlo.
2. Un examen con más casos y con búsqueda medible.
3. Un examen con tus 57 documentos.
4. Mejorar el aviso de duda y la lectura de la evidencia, solo con cambios que pasen esos exámenes.

### I.3 Reglas del ciclo

- Regla 2 nueva (§3.98): un LLM puede escribir preguntas con su respuesta y juzgar. `/search` y `/verify` siguen sin LLM. Las cifras con LLM van aparte.
- **El juez no es el sistema bajo prueba.** `qwen3.5:4b` redacta, así que no juzga. §3.72 muestra que los LLM locales pequeños juzgan mal.
- **Juez en la nube por defecto.** Un segundo modelo local no cabe en la GPU de 16 GB junto a `core` y al 4b (§3.78). Toda llamada pasa por `llm/provider.py` (regla 7).
- **Dos notas lado a lado.** `summary.json` guarda la nota del programa, la del juez y el nombre del modelo juez. La del programa no se borra.
- **Mitades.** Se decide con `tune` y se confirma una vez con `check`. La reserva sellada de XQuAD no se abre.
- **Cualquier redactor (§3.88).** Un cambio de la tubería no puede empeorar a ningún redactor de un panel de al menos dos familias: `qwen3.5:4b` y `gemma4:e4b`, medidos en la misma sesión. No se ajusta el prompt a un solo modelo.
- **Decisiones cerradas que no se reabren:** redactor 9b (§3.78), `answer_top_k` 5 (§3.74), no entrenar el reordenador (§3.77), el verificador LLM no sustituye a B1 (§3.72), modelo propio del ciclo N (§3.93 y §3.94).
- **Datos personales fuera de Git.** Las preguntas sobre tus documentos y sus respuestas van a `~/.local/share/ragmur/own-exam/`. A Git solo van resúmenes sin texto de tus documentos.
- Skynet: comprobar con `nvidia-smi` que no hay un juego antes de usar la GPU. Sin Docker en el portátil.
- El examen vivo exige un árbol de Git limpio: cada medida lleva su commit.

### I.4 Fases

| Id | Tarea | Depende de | Hecho cuando | Estado |
|---|---|---|---|---|
| I00 | Regla 2 cambiada y este plan | — | `AGENTS.md`, §3.98 y documentos que la repetían, en un commit `docs:`; plan aprobado por Tymur | Done: regla en `87105c0`, plan aprobado |
| I01 | Juez LLM en `eval/` | I00, D1 | Ver I.5 | Done: `eval/judge.py`, `--judge` en el examen; 34 tests del examen y del juez; puerta en verde |
| I03 | Examen vivo más grande y con distractores | I00 | Ver I.5 | Done: `2026-12-21T1845Z` en `fae1d2a`; búsqueda sigue al 100 % (ver I.9) |
| I02 | Calibrar el juez con XQuAD | I01, I03 | Ver I.5 | Done: `gemini-flash` pasa las dos puertas en las dos mitades; segundo juez pendiente de cupo (ver I.9) |
| I04 | Examen con tus documentos | I02, D2 | Ver I.5 | Done: `2026-12-21T2106Z`; juez Gemini 70 de 81 y 1 sin juzgar por privacidad (ver I09) |
| I05 | Aviso de duda | I02, I03, I04 | Ver I.5 | Done: ninguna regla pasa en los dos exámenes; la pantalla no cambia (ver I.9) |
| I06 | Redactor que ignora la evidencia | I04 | Ver I.5 | Hecho: la regla 6 no entra; falla la puerta 4 (§3.99) |
| I08 | `gemma3:12b` como redactor | I04 | Ver I.5 | Done: se queda (§3.100); Gemini confirma XQuAD 188 frente a 180 |
| I09 | Nombre del documento en el fragmento | I08 | Ver I.5 | Done: diagnóstico; arreglaría 1 o 2 fallos, no se genera |
| I10 | Examen de listas | I09 | Ver I.5 | Done: 83 de 91 con `gemma3:12b` (`0756Z`) |
| I11 | Brazos `named` y `k8` | I10 | Ver I.5 | Done: ninguno pasa la puerta 1; `answer` no cambia |
| I12 | Fila equivocada en listas: examen de filas y brazos `whole_lines` y `row_rule` | I11 | Ver I.9 | Medida: `whole_lines` pasa 1 a 3, `row_rule` falla la 1. Falta el visto bueno de Tymur para tocar `core` |
| I07 | Cierre: documentación y limpieza | todas | Ver I.5 | Pending |

### I.5 Detalle de cada fase

**I01. Juez LLM.**
- Módulo `eval/judge.py`. Recibe pregunta, respuestas correctas y respuesta de Ragmur. Devuelve `correct`, `partial` o `incorrect` y una razón corta.
- Llama al LLM por `ragmur_answer.llm.provider`. El modelo sale de la configuración, nunca del código.
- `live_exam.py` gana `--judge MODELO`. Sin la opción, todo sigue como hoy.
- Una etiqueta no válida cuenta como `invalid` y se informa aparte. Un error del LLM no para el examen: la fila queda sin nota del juez.
- Hecho cuando: tests con un LLM simulado, de camino bueno y de error (etiqueta no válida, cuota, tiempo agotado); `ruff`, `mypy` y la batería de `tests/eval` en verde.

**I02. Calibrar el juez.** Va después de I03, para tener unos 100 casos por mitad. Las puertas se escriben en un commit antes de medir.
- Casos positivos: respuestas de Ragmur que el programa da por correctas. El juez debe decir `correct` en al menos el 95 %.
- Casos negativos construidos: cada pregunta con la respuesta correcta de otra pregunta del mismo artículo. El juez debe decir `incorrect` en al menos el 95 %. La respuesta correcta sale de la construcción del caso.
- Estas dos puertas solo prueban casos fáciles. Lo que importa son los **cambios de nota**: casos que el programa da por mal y el juez por bien. Se cuentan aparte y se publica cada uno con su texto público, para leerlos.
- Al menos dos jueces de familias distintas. Gana el que pasa las dos puertas con menos coste y tiempo.
- Hecho cuando: un juez pasa las dos puertas en `tune` y las confirma en `check`. Si ninguno pasa, el ciclo sigue solo con la nota del programa y lo anota.

**I03. Examen más grande y con distractores.**
- Subir el número de casos: 100 contestables y todos los no contestables disponibles por mitad, unos 380 en total.
- El tiempo lo marca el límite de 60 peticiones por minuto por clave, no la latencia. Cada caso hace dos peticiones, así que una pasada tarda al menos 13 minutos. Puede tardar más, porque `answer` también llama a `core` con la misma clave.
- Añadir unos 5.000 párrafos distractores de MIRACL-es (Wikipedia en español, CC BY-SA, ya en el disco) al tenant `test`. Van juntos en unos 100 ficheros de 50 párrafos: 5.000 ficheros sueltos tardarían más de una hora por el mismo límite. La búsqueda se puntúa por el nombre del fichero de XQuAD, así que juntarlos no cambia la nota.
- El filtro de fugas también mira los distractores: una pregunta sin respuesta no vale si su respuesta aparece en un distractor.
- Nueva línea base, con la nota del juez si I02 pasó.
- Hecho cuando: tests del plan con distractores y del filtro de fugas; búsqueda por debajo de 30/30 o, si sigue al 100 %, anotado que el examen no mide búsqueda.

**I04. Examen con tus documentos.**
- Un LLM lee cada documento de `tymur` y escribe preguntas con su respuesta. Objetivo: 150 preguntas.
- Un programa solo guarda una pregunta si su respuesta aparece en el documento de origen.
- Ragmur contesta por el proxy de la pantalla, en solo lectura. No sube ni borra nada en `tymur`.
- El juez de I02 pone la nota. El LLM que escribe y el juez son modelos distintos, y ninguno es el redactor.
- Mitades `tune` y `check` por documento, no por pregunta.
- Límite que se anota: las preguntas escritas por un LLM copian las palabras del documento. Salen más fáciles que tus preguntas reales.
- Hecho cuando: el fichero de preguntas está fuera de Git; hay una línea base por mitad; la pregunta de las prácticas está entre los casos.

**I05. Aviso de duda.**
- Medir `warned_when_right` y `warned_when_wrong` en los exámenes de I03 e I04.
- Candidatos, solo con ajustes que ya existen: el corte de `weak_evidence`, `ANSWER_DOUBT_SIGNAL` y avisar cuando alguna frase no sale `supported`.
- Puerta: avisar en más fallos sin pasar de un 15 % de aciertos avisados, en `tune`; confirmar en `check` y con el panel de dos redactores.
- Un fallo cuenta si lo dicen el juez y el programa. Un cambio se adopta solo si mejora con la nota del juez y no empeora con la del programa: así un juez blando no deja pasar un cambio.
- **Panel:** el examen vivo mide lo que está desplegado. Para medir `gemma4:e4b` hay que desplegar `answer` con otro `LLM_MODEL`, guardar la vuelta atrás y volver a `qwen3.5:4b` al terminar.
- Las calibraciones atadas a `qwen3.5:4b` se apagan con otro redactor (§3.88, punto 3). Si pasa con la revisión de dudas, «no empeora a `gemma4:e4b`» se mide con esa señal apagada, y se anota.
- Hecho cuando: un candidato pasa y se despliega con su vuelta atrás, o el ciclo anota que ninguno pasa.

**I06. Redactor que ignora la evidencia.**
- Clasificar los fallos de I04 en los que el fragmento correcto estaba entre los citados.
- Proponer arreglos que no dependan del modelo, por ejemplo cómo se presenta el fragmento al redactor.
- Puerta: mejora la media en `tune` sin empeorar a ningún redactor del panel; confirmar en `check`. Igual que en I05: mejora con la nota del juez y no empeora con la del programa. El panel se mide igual que en I05.
- Hecho cuando: un arreglo pasa y se despliega con vuelta atrás, o se anota por qué ninguno pasa.

**I06, medida fijada antes de generar (2026-12-22).** La revisión de fallos señala al redactor: lee mal con el fragmento bueno delante. Las preguntas de I04 son pocas para ver un efecto, así que la decisión se toma con los conjuntos del panel del ciclo B.
- Candidato único: regla 6 en el prompt (`RULE_EXACT` en `eval/phase1/reader_exact.py`). Pide copiar cifras, nombres, fechas, versiones y comandos tal cual, y elegir la frase que cumple todas las condiciones de la pregunta.
- Panel: `qwen3.5:4b` y `gemma4:e4b`. Cada modelo genera la base de hoy (`fresh`) y el candidato (`exact`) en la misma sesión de GPU.
- Conjuntos: `es:sel` y `en:sel` (1.000 cada uno), `es:trap` y `en:trap` (trampas y contestables). Ninguna reserva sellada se abre.
- Puertas, todas a la vez:
  1. Ningún modelo empeora con p < 0,05 en el acierto de `sel`, en el acierto con el párrafo delante de `trap` ni en las trampas contestadas sin aviso (corte del reordenador de producción).
  2. Contrato del candidato: cita en el 95 % o más y responde en otro idioma como mucho en el 3 %.
  3. La media del acierto en `sel` sube 1 punto o más, cada modelo gana más casos de los que pierde y al menos uno con p < 0,05.
  4. Un agente lee 40 casos ganados al azar: al menos 28 eran fallos reales antes, no la misma respuesta dicha de otra forma. Así la regla no gana solo por copiar la forma literal que busca el programa.
- La revisión de duda en inglés (§3.82) está calibrada solo para `qwen3.5:4b`: no entra en estas puertas.
- Si pasa: despliegue con etiqueta de vuelta atrás, examen vivo y examen propio como comprobación. Si no pasa: se anota y `answer` no cambia.
- Diferencia con la puerta de arriba: el juez en la nube no tiene cupo para miles de respuestas. La puerta 4 lo sustituye.

**I07. Cierre.**
- `docs/examen-vivo.md`, DECISIONS, LEARNING y README al día.
- Borrar los recursos temporales en Skynet y en el portátil.
- Push solo con el visto bueno de Tymur.

### I.6 Verificación

- Puerta de cada fase: `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest tests/eval`.
- Puerta final: la batería completa. Los 31 fallos de integración de `core` sin PostgreSQL ni Qdrant (sin Docker en el portátil) siguen igual y no falla nada nuevo.
- I02 a I06 necesitan Skynet encendido. I01, I02, I04 e I06 necesitan además la clave del juez en la nube.

### I.7 Decisiones para Tymur

- **D1. Juez en la nube.** Recomendado: sí. Un juez local cabe mal en la GPU y los pequeños juzgan mal (§3.72). Para el examen de XQuAD no sale nada privado.
- **D2. Tus documentos al LLM de la nube en I04.** Las preguntas y el juez leen tu CV y tu homelab. En A5 dijiste que te daba igual que la nube viera tus datos. Recomendado: sí, excepto los documentos del homelab con nombres de red o direcciones, que se quedan fuera del examen.

### I.8 Debate del plan

- Una sola ronda, por el proceso corto que pidió Tymur. Revisor: un modelo más fuerte que ve toda la sesión.
- Ronda 1, cambios aceptados:
  - La memoria de los agentes aún decía la regla vieja: corregida.
  - I03 se dimensiona por el límite de peticiones, y los distractores van en unos 100 ficheros.
  - I02 va después de I03 para tener más casos, y cuenta aparte los cambios de nota.
  - I05 e I06 adoptan un cambio solo si el juez mejora y el programa no empeora.
  - El panel de redactores exige redesplegar `answer`, con vuelta atrás.
- Sin desacuerdos abiertos.
- Respuesta de Tymur (2026-12-21): «dale». Aprueba el plan, D1 (juez en la nube) y D2 (tus documentos a la nube, sin los del homelab con direcciones de red), y el push.

### I.9 Registro de ejecución

**I01 (`6f568e3`).** Humo con 4 casos inventados: `gpt-oss` 4/4 y `gemini-flash` 4/4. `gemini-3.8-flash` agotaba el tiempo, así que el juez de Google usa `gemini-2.5-flash`. Los dos de OpenCode Go (`deepseek-flash`, `glm-flash`) devolvieron 429 en todas las llamadas: quedan disponibles pero sin probar.

**I03 (`fae1d2a`, ejecución `2026-12-21T1845Z`, `qwen3.5:4b`, B1, RTX 5080).** 300 casos y 5.000 pasajes de relleno de MIRACL-es en 100 ficheros. El examen tardó unos 17 minutos.

| Medida | `tune` | `check` |
|---|---|---|
| Búsqueda: párrafo correcto en el top 5 | 100/100 | 99/100 |
| Respuesta correcta y bien citada | 85/100 | 81/100 |
| Respuesta incorrecta | 13 | 16 |
| Se abstiene teniendo la respuesta | 2 | 3 |
| Se abstiene cuando no hay respuesta | 45/50 | 42/50 |
| Avisa de duda cuando acierta | 10/85 | 24/81 |
| Avisa de duda cuando falla | 6/13 | 5/16 |

- La búsqueda sigue al 100 % con relleno. Este examen no mide cambios de búsqueda: esos siguen en las pruebas de fase 1.
- Con más casos, el acierto baja de 28/30 y 26/30 a 85/100 y 81/100: la línea base anterior tenía mucho ruido.
- Con relleno, contesta más preguntas sin respuesta: 13 de 100. El relleno trae temas parecidos.
- El juez de esta ejecución chocó con el límite de Groq: 76 y 85 respuestas sin nota. Arreglo: el juez espera 15, 30 y 60 s antes de rendirse, y lanza 2 llamadas a la vez en vez de 4. I02 vuelve a juzgar las respuestas guardadas.

**I02 (`28c72c0`, respuestas de `2026-12-21T1845Z`).** Puertas fijadas en `eval/judge_calibration.py` antes de medir. Resultado en `eval/results/live/2026-12-21T1845Z/judge-calibration.json`.

| `gemini-flash` (`gemini-2.5-flash`) | `tune` | `check` |
|---|---|---|
| Positivos que el juez da por buenos (puerta 95 %) | 85/85 | 81/81 |
| Negativos construidos que da por malos (puerta 95 %) | 96/100 | 100/100 |
| Fallos del programa que el juez da por buenos | 4 de 13 | 10 de 16 |
| Sin nota | 3 | 0 |

- Pasa las dos puertas en las dos mitades: es el juez del ciclo.
- Leídos los 14 cambios de nota: 13 son aciertos dichos con otras palabras («más de 18 años», «Mahatma Gandhi», «costa africana»). Uno es un error del juez: «Charles Richard» por «Charles Porter».
- De los 4 negativos de `tune` que no da por malos, uno está mal construido: «notación binaria» frente a «binario» es la misma respuesta.
- **Segundo juez sin medir.** El plan pedía dos familias. Groq da 100 peticiones al día por modelo y `gpt-oss` las gastó en I03. OpenCode Go llegó a su tope mensual (se reinicia hacia el 2026-12-24). Activar su saldo de pago necesita el permiso de Tymur. Por eso I05 e I06 exigen además que la nota del programa no empeore.

**Cambio de plan (2026-12-21, tras I02).** El juez solo lee las respuestas que el programa da por malas. En I02 dio por buenas todas las que el programa daba por buenas (85/85 y 81/81), así que juzgarlas no añade nada. Así cada examen pide unas 30 notas y no 200, y cabe en los cupos gratuitos.

**Cupos agotados el mismo día.** Gemini agotó su cupo diario en mitad de una segunda ejecución de I05. El examen juzgaba antes de guardar, así que se perdieron 300 respuestas (unos 20 minutos de GPU). Arreglo: el examen guarda primero sus filas y su resumen, y juzga después (`--regrade`). Tras tres cuotas agotadas seguidas, el juez deja el resto sin nota.

**I04, escritor.** `gpt-oss-20b` agotaba sus 1.024 tokens razonando y no escribía el JSON: ahora tiene 3.072. En 20 documentos escribió etiquetas en vez de preguntas («Herramienta de cifrado de secretos»). El prompt pide ahora preguntas con «¿» y «?», y `--missing` escribe solo para los documentos sin preguntas.

**I05 (`3bb4a92`, ejecuciones `2026-12-21T2036Z` y `2026-12-21T2106Z`).** `eval/doubt_signals.py` compara reglas de aviso con la puerta fijada antes de medir. Fallo: respuesta mal según el programa y no buena según el juez, o pregunta sin respuesta contestada. Los cortes de nota son los deciles de `tune`: la nota del reordenador es cruda (de -5 a 8), y una primera rejilla entre 0,5 y 0,95 solo miraba una franja estrecha.

`2036Z` repite las 300 respuestas de `1845Z` palabra por palabra (`qwen3.5:4b` con semilla fija). Por eso sus 29 respuestas mal según el programa llevan el veredicto de Gemini de I02: no se gastó cupo. Con juez, la respuesta es correcta en 89/100 (`tune`) y 91/100 (`check`).

| XQuAD (`2036Z`) | `tune`: avisa al acertar | `tune`: avisa al fallar | `check`: avisa al acertar | `check`: avisa al fallar |
|---|---|---|---|---|
| Pantalla de hoy (`weak_evidence` o `doubtful`) | 4/85 | 7/14 | 10/81 | 9/14 |
| Además, cualquier frase no apoyada (ganadora en `tune`) | 10/85 | 10/14 | 25/81 | 11/14 |
| Nota del reordenador < 2,888 | 12/85 | 9/14 | sin medir | sin medir |

- La ganadora de `tune` falla en `check`: avisa en el 31 % de los aciertos (puerta: 15 %). No se adopta nada.
- El corte 2,888 también pasaba en `tune`, pero no era la ganadora y la regla solo confirma una. Queda como hipótesis para datos nuevos: `check` ya se ha visto.
- Con tus documentos (`2106Z`, sin juez todavía) ninguna regla pasa en `tune`. La pantalla avisa en 4 de 27 aciertos y en 4 de 12 fallos.
- `doubtful` vale `null` en todas las respuestas: la revisión solo corre en inglés (§3.82).
- **Conclusión:** el aviso de la pantalla se queda como está.

**I04 (`3bb4a92`, ejecución `2026-12-21T2106Z`, sin juez).** 81 preguntas sobre 24 documentos: 80 escritas por `gpt-oss-20b` y la de las prácticas, añadida a mano (§3.98). 12 documentos se saltaron por direcciones de red y 8 se quedaron sin preguntas válidas.

| Medida (nota del programa) | `tune` | `check` |
|---|---|---|
| Búsqueda: documento de origen en el top 5 | 37/43 | 31/38 |
| Búsqueda: respuesta en algún fragmento del top 5 | 38/43 | 33/38 |
| Respuesta correcta y bien citada | 22/43 | 15/38 |
| Correcta, cita de otro documento | 5/43 | 5/38 |
| Respuesta incorrecta | 12/43 | 17/38 |
| Se abstiene teniendo la respuesta | 4/43 | 1/38 |

- Muchos datos tuyos están en varios documentos. Por eso la búsqueda se mide también por el texto: en 10 de 81 preguntas la respuesta no está en ningún fragmento del top 5.
- **Primera lectura de los fallos (I06), sin juez:**
  - Muchos «fallos» son aciertos dichos con otras palabras o en otro idioma: la respuesta de referencia sale de un documento en inglés y Ragmur contesta en español. El juez los separará.
  - En 10 preguntas la respuesta no llega al top 5. En la de las prácticas, los 5 fragmentos son del mismo documento largo de preguntas para portales de empleo. Hipótesis: los documentos con muchos fragmentos parecidos llenan el top 5 y dejan fuera al resto.
  - Unos 6 son lecturas equivocadas con el fragmento bueno delante (una cifra o un ajuste equivocados).
  - Dos documentos tuyos dan cifras distintas para el mismo dato: no es un fallo de Ragmur.
- 2026-12-22: Gemini volvió a dar límite de uso y no juzgó ninguna de las 29.

**Revisión de fallos por un agente (2026-12-22).** Tymur pidió que los agentes lean los fallos y apunten qué hizo mal Ragmur. Un agente (Claude) leyó cada respuesta que el programa no da por buena y la comparó con el texto original. Las causas por pregunta están en el directorio privado (`runs/2026-12-21T2106Z/review.jsonl`). Las cuentas están en `eval/results/own/2026-12-21T2106Z/review.json`.

| Causa | Preguntas |
|---|---|
| Correcta y bien citada | 37 |
| Correcta, cita otro documento con el mismo dato | 10 |
| Correcta con otras palabras o en otro idioma (el programa es demasiado estricto) | 21 |
| Pregunta mala o documentos que se contradicen | 3 |
| El redactor lee mal con el fragmento bueno delante | 5 |
| El redactor se abstiene con la respuesta en el top 5 | 1 |
| La búsqueda no trae el fragmento | 4 |

- Ragmur acierta 68 de 81 (84 %), o 68 de 78 sin las preguntas malas (87 %). XQuAD con juez da unas 90 de 100.
- Fallos reales de Ragmur: 10. Del redactor: 6. De la búsqueda: 4. De esos 4, solo uno es por documento que llena el top 5.
- En XQuAD pasa lo mismo: casi todos los fallos que el juez confirma tienen el párrafo bueno en el top 5 y el redactor elige el dato equivocado.

**I06, propuesta corregida.** El tope por documento arreglaría 1 de 10 fallos reales: se descarta como primer paso. El problema mayor es el redactor. Siguiente paso: atacar la lectura del redactor (instrucción de copiar la cifra o el nombre tal cual del fragmento) y medirla con el panel de dos redactores (§3.88) en los dos exámenes. Es un cambio de `answer` y su despliegue lleva vuelta atrás.

**I06, resultado (2026-12-22).** Las puertas 1 a 3 pasan: `qwen3.5:4b` sube 4,2 puntos en español y 3,1 en inglés, `gemma4:e4b` menos de 1, y nadie contesta más trampas con p < 0,05. La puerta 4 falla: de 40 ganados al azar, solo 10 son fallos reales arreglados, 23 son la misma respuesta con otra forma y 7 siguen mal. La regla no entra (§3.99) y `answer` no cambia.


**I08. `gemma3:12b` como redactor, con tus documentos (2026-12-22).** Orden de Tymur: probar un redactor más grande. Cabe en la GPU de Skynet junto a `core` (14,6 de 16,3 GB, todo en GPU). El ciclo B lo midió solo con exámenes públicos y el corrector literal (§3.89): mejor en español, más trampas sin aviso en inglés.
- Cambio temporal en Skynet: `LLM_MODEL` y `ANSWER_DOUBT_MODEL` a `ollama_chat/gemma3:12b` y `ANSWER_DOUBT_THRESHOLD_EN=0.9990591302986653`, el listón medido para ese modelo en el ciclo B. Vuelta atrás: `.env.answer.pre-i08`. La imagen no cambia.
- Exámenes: el examen propio (81 preguntas, mismas que `2106Z`) y el examen vivo con XQuAD (300, mismas que `2036Z`). Base: `qwen3.5:4b` en esas dos ejecuciones; con semilla fija repite sus respuestas palabra por palabra.
- Un agente revisa todas las respuestas que el programa no da por buenas, con el mismo criterio que en `2106Z`.
- Puertas, fijadas antes de ejecutar:
  1. Trampas: de las 100 preguntas sin respuesta de XQuAD, `gemma3:12b` contesta como mucho 4 más que `qwen3.5:4b` (13).
  2. XQuAD contestables: correctas tras la revisión, como mínimo 177 de 200 (`qwen3.5:4b`: 180 con el juez).
  3. Examen propio: correctas tras la revisión, como mínimo 71 de 81 (`qwen3.5:4b`: 68).
- Pasa las tres: se queda y se anota en DECISIONS. Falla alguna: vuelta atrás a `qwen3.5:4b`.
- Límite: los dos exámenes son en español. Las trampas en inglés solo tienen la medida del ciclo B.

**I08, resultado.** Pasan las tres puertas: XQuAD 188 de 200 frente a 180, trampas 14 frente a 13, examen propio 71 de 81 frente a 68 (justo el mínimo). `gemma3:12b` se queda (§3.100). Pendiente: que el juez Gemini revise los fallos de `2026-12-22T0414Z` y `0437Z` cuando tenga cupo. Si contradice la revisión del agente en varias respuestas, se repite la decisión.

**I09. Nombre del documento en cada fragmento: diagnóstico antes de medir (2026-12-22).** Hipótesis: el prompt del redactor numera los fragmentos sin decir de qué documento sale cada uno (`generation/prompt.py`), y por eso el redactor mezcla documentos. Antes de gastar GPU, el agente repitió `/v1/search` para los 7 fallos que la revisión de `0437Z` (`gemma3:12b`) atribuyó al redactor, y miró si el nombre habría señalado el fragmento bueno.
- En 3, los 5 fragmentos salen del mismo documento: el nombre no distingue nada. El redactor lee mal una fila o un campo de una lista o tabla, o no contesta teniendo el dato.
- En 1, la pregunta pide contar equipos. El redactor los nombra pero no da la cifra. El nombre ayudaría poco.
- En 1, la respuesta no está en ningún fragmento: es un fallo de búsqueda.
- En 2, la pregunta es ambigua: dos documentos dan títulos distintos, o el propio documento define el término de otra forma. El nombre quizá ayudaría en uno.
- En `2106Z` (`qwen3.5:4b`), solo 1 fallo del redactor es de documento equivocado (`reader_wrong_document`).

**I09, decisión.** El examen propio no puede mostrar una mejora: el cambio arreglaría como mucho 1 o 2 fallos de 81 preguntas. No se genera. El patrón que más se repite, aunque con pocos casos, es leer mal listas y tablas. Para medir un arreglo de ese patrón hacen falta más preguntas de ese tipo.

**I09, segunda lectura de las revisiones (2026-12-22).** Orden de Tymur: revisarlo todo a fondo antes de seguir. El agente releyó las respuestas que dio por buenas en `2106Z` y `0437Z` y las causas de cada fallo, con las mismas reglas para los dos redactores.
- Cambian 4 causas. Dos documentos que se contradicen, o un término que el documento define de otra forma, cuentan como pregunta mala. Un dato ausente de los 5 fragmentos cuenta como fallo de búsqueda.
- Correctas sin cambios: `qwen3.5:4b` 68 de 81, `gemma3:12b` 71 de 81.
- Fallos reales: `qwen3.5:4b` 4 de búsqueda y 5 del redactor; `gemma3:12b` 4 de búsqueda y 4 del redactor. El primer recuento de esta tarea ponía 7 del redactor: la búsqueda pesa tanto como el redactor en tus documentos.
- `gemma3:12b` tiene 3 respuestas dudosas contadas como buenas: una cifra en otra unidad, un comando abreviado y un sistema descrito por la capa de debajo. En las tres `qwen3.5:4b` contestó bien. Si las tres son malas, `gemma3:12b` baja a 68 y la puerta 3 de I08 falla.
- XQuAD: la segunda lectura repite el recuento: 13 de los 21 fallos del programa son correctos.
- El juez Gemini decide las 3 dudosas cuando tenga cupo. Si las da por malas, I08 se repite con la vuelta atrás preparada.

**I10. Examen de listas (2026-12-22).** Orden de Tymur: ampliar el examen propio con preguntas sobre listas y tablas, el patrón de fallo de I09.
- `eval/own_exam.py --set lists`: el escritor (`gpt-oss-20b`) lee los documentos de listas (la mitad de sus líneas son elementos de lista o filas de tabla, 2.500 caracteres o más). Los lee en hasta 8 ventanas repartidas, 5 preguntas por ventana como mucho, por el documento, no solo el principio.
- Cada pregunta nombra uno o dos datos de una fila para que solo encaje esa fila. La respuesta es otro dato de la misma fila.
- Un programa guarda la pregunta solo si la respuesta sale una vez en el documento: si se repite en otras filas, leer la fila equivocada daría la misma respuesta y el fallo no se vería.
- Las direcciones de red se tapan antes de enviar el texto (D2), en vez de saltar el documento. Una pregunta o respuesta con algo tapado se descarta.
- Primero se mide la línea base con el redactor de producción. Un agente revisa cada fallo y le asigna una causa, como en I04.
- Preguntas: el escritor local `qwen3.5:9b` (Skynet) escribió 109; Groq se quedó sin cupo. El agente quitó 18 antes de pasarlas por Ragmur: la respuesta no contesta la pregunta, la repite, contradice al documento, sin sujeto, o datos personales o de red. Quedan 91 de 18 documentos.

**I09, juez Gemini (2026-12-22, 09:00).** Con cupo, `gemini-flash` juzgó los fallos del programa de las tres ejecuciones.
- XQuAD `0414Z` (`gemma3:12b`): 188 de 200, igual que la revisión del agente. `qwen3.5:4b`: 180.
- Examen base `0437Z` (`gemma3:12b`): 71 de 81 y 2 a medias. Coincide en total con el agente, con 4 casos distintos en los dos sentidos. De las 3 dudosas, una es buena, otra a medias y la tercera no la juzga porque el programa ya la daba por buena.
- Examen base `2106Z` (`qwen3.5:4b`): 70 de 81 y 1 sin juzgar porque trae direcciones de red. Gemini da por buenas dos respuestas que el agente marcó como pregunta mala.
- Conclusión: la puerta 3 de I08 pasa también con el juez (71). En tus documentos, los dos redactores empatan (70 u 71 frente a 71). La ventaja de `gemma3:12b` está en XQuAD. `gemma3:12b` se queda.

**I10, resultado (`2026-12-22T0756Z`, `gemma3:12b`).** La búsqueda trae el documento correcto en 87 de 91. El programa da 71 de 91. Tras la revisión del agente, 83 son correctas, y Gemini también da 83 (más 1 a medias).
- Fallos reales: 3 del redactor (2 leen otra fila o campo, 1 da dos cifras) y 2 de búsqueda (la fila no está entre los 5 fragmentos). 3 preguntas son malas: el documento se contradice o admite dos respuestas.
- El temor de I09 no se confirma: leer listas no es el punto débil. Con listas acierta 83 de 91 (91 %), más que con el examen base.

**I11. Arreglos medidos con la repetición del examen (`eval/own_replay.py`), puertas fijadas antes de generar (2026-12-22).** La búsqueda de producción se guarda una vez (8 fragmentos por pregunta; los 5 primeros coinciden con producción en 81 de 81). Cada brazo cambia una sola cosa frente a producción y se genera en la misma sesión de GPU con `gemma3:12b` (producción) y `qwen3.5:4b` (segunda familia, §3.88).
- Brazos: `plain` (producción), `named` (cada fragmento lleva el nombre de su documento) y `k8` (el redactor ve 8 fragmentos en vez de 5).
- Preguntas: examen base (81) más examen de listas (91), 172 en total.
- Puertas para adoptar un brazo:
  1. `gemma3:12b`: el programa da más ganadas que perdidas frente a `plain`, con McNemar p < 0,05.
  2. El agente revisa a ciegas cada caso que cambia (no sabe qué respuesta es de qué brazo). Ganadas reales menos perdidas reales: 4 o más.
  3. `qwen3.5:4b` no empeora: no hay más perdidas que ganadas con p < 0,05.
  4. XQuAD, solo para el brazo que pase 1 a 3: ningún redactor contesta más trampas ni acierta menos con p < 0,05. En `named`, los nombres de XQuAD se ocultan, porque delatan qué fragmentos son de relleno.
- Se anota el tiempo por respuesta; no tiene puerta.

**I11, resultado (2026-12-22).** Se generaron los 3 brazos con los 2 redactores en la misma sesión de GPU. La repetición reproduce producción: `plain` con `gemma3:12b` da la misma nota que `0437Z` en 80 de 81 preguntas. Cifras en `eval/results/own-replay/`.

| `gemma3:12b`, 172 preguntas | ganadas | perdidas | McNemar p | Puerta 1 |
|---|---|---|---|---|
| `named` (nombre del documento) | 5 | 3 | 0,73 | falla |
| `k8` (8 fragmentos) | 3 | 4 | 1,0 | falla |

- Ningún brazo pasa la puerta 1: no se adopta ninguno y `answer` no cambia.
- La puerta 1 falla, así que la revisión a ciegas de la puerta 2 no hace falta. El agente leyó los casos que cambian sabiendo el brazo, solo para entenderlos:
  - `named` arregla 2 de verdad (una distancia y el portal de la candidatura de I09). Estropea 1 de forma clara y 1 dudosa; el resto solo cambia la forma.
  - `k8`: de las 3 ganadas del examen base, 2 son solo forma. De las 4 perdidas en listas, 2 son reales (otra fila y un modelo recortado). Hipótesis sin probar: con más fragmentos hay más filas parecidas que confundir.
- Mismos fragmentos, `gemma3:12b` frente a `qwen3.5:4b`: 119 frente a 112 de 172 según el programa (p 0,21). En listas, 72 frente a 65 (p 0,09).
- Tiempo de producción, medido sin otra carga en la GPU: 3,5 a 4,5 s por respuesta. Búsqueda unos 1 s, redactor unos 2 s y verificación unos 0,8 s.
- ¿Frena `gemma3:12b` a la búsqueda al llenar la GPU (15,4 de 16,3 GB)? 20 búsquedas iguales: mediana 0,71 s con el modelo cargado y 0,70 s sin él. No la frena: no se toca la memoria de Ollama.

**Ciclo I, estado de tus documentos (`gemma3:12b`).** De 172 preguntas, 154 son correctas tras la revisión (89,5 %); sin las 5 preguntas malas, 154 de 167 (92 %). Fallos reales: 6 de búsqueda (fase 1) y 7 del redactor (fase 2). No queda un arreglo barato que pase las puertas. Los fallos de búsqueda son casi todos «documento correcto, fila fuera de los 5 fragmentos»; atacarlos es un cambio de fase 1 (troceado), que exige medirlo antes con `eval/`.

**I12. Fila equivocada en listas (2026-12-22).** Orden de Tymur: intentar arreglar que el redactor lea la fila equivocada.
- Diagnóstico: el solape (los 120 caracteres que un fragmento repite del anterior) suele empezar a mitad de línea. En una lista, el fragmento abre con la cola de la fila anterior sin su nombre, y el redactor pega ese dato a la fila siguiente.
- Prueba de causa, un caso: quitar solo esa cola del primer fragmento arregla la respuesta con `gemma3:12b` y con `qwen3.5:4b`. Los otros 3 fallos silenciosos del redactor no son de cola cortada: una columna equivocada y dos lecturas equivocadas.
- Las 172 preguntas no pueden mostrar este arreglo: solo un fallo conocido viene de la cola.
- Examen de filas (`eval/row_exam.py`): unos 200 casos de listas y tablas inventadas por programa, sin LLM ni datos tuyos. Filas de 150 a 300 caracteres, cortadas con el troceador real (800 y 120).
  - Cada caso es un fragmento que abre con la cola de la fila anterior, y esa cola tiene el mismo campo que pide la pregunta.
  - La pregunta pide ese campo de la primera fila completa del fragmento. Los 5 fragmentos son ese y 4 vecinos del mismo documento.
  - Nota por valor exacto: bien, valor de la fila anterior, valor de otra fila, abstención o mal.
- Regla de parada: si `gemma3:12b` con `plain` da el valor de otra fila en menos del 5 % de los casos, se para y no hay nada que arreglar.
- Brazos, un cambio cada uno:
  - `whole_lines` (fase 1, troceado): si el fragmento anterior acaba en salto de línea, la continuación empieza en el primer inicio de línea del solape. Si no hay ninguno, empieza justo después del fragmento anterior. Si acaba a mitad de línea, sigue la frontera de palabra de §3.37.
  - `row_rule` (fase 2, prompt): una regla más: en una lista o tabla, cada línea es un registro distinto y el dato sale de la línea que nombra lo que se pregunta.
- Puertas para cada brazo:
  1. Examen de filas, `gemma3:12b`: más ganadas que perdidas frente a `plain`, con McNemar p < 0,05.
  2. Examen de filas, `qwen3.5:4b`: no hay más perdidas que ganadas con p < 0,05.
  3. Las 172 preguntas, con la búsqueda guardada: ningún redactor pierde más que gana con p < 0,05, y el agente lee los casos que cambian. Para `whole_lines`, antes y sin GPU: como mucho 1 respuesta de referencia vive solo en una cola que se quita.
  4. XQuAD, solo para `row_rule` si pasa 1 a 3: ningún redactor contesta más trampas ni acierta menos con p < 0,05.
- `whole_lines` cambia §3.37, que decidió Tymur, y exige volver a indexar y medir la búsqueda de fase 1. Si pasa 1 a 3, se le pregunta antes de tocar `core`.

**I12, resultado (2026-12-22).** Todo se generó en la misma sesión de GPU con los dos redactores. Cifras en `eval/results/row-exam/summary.json` y `eval/results/own-replay/{base,lists}.i12.json`.
- Examen de filas: 258 casos (97 de experiencia, 81 de salario y 80 de estado). La regla de parada no salta: `gemma3:12b` con `plain` da el valor de otra fila en 58 casos (22 %), 45 de ellos de la fila anterior.

| Examen de filas, correctas de 258 | `plain` | `whole_lines` | `row_rule` |
|---|---|---|---|
| `gemma3:12b` | 182 | 247 (gana 70, pierde 5, p < 0,0001) | 189 (gana 16, pierde 9, p 0,23) |
| `qwen3.5:4b` | 149 | 212 (gana 74, pierde 11, p < 0,0001) | 157 (gana 23, pierde 15, p 0,26) |

- Valor de la fila anterior: de 45 a 2 con `gemma3:12b` y de 51 a 0 con `qwen3.5:4b`. Los fallos de otro tipo de `qwen3.5:4b` (por ejemplo, la ciudad en vez del estado) siguen en 36.
- Las 172 preguntas, con la búsqueda guardada: `whole_lines` cambia 141 de 405 fragmentos en `base` y 218 de 455 en `lists`. Sin GPU, no saca ninguna respuesta de referencia de los 5 fragmentos.
- Algunos fragmentos guardados no se pueden pasar al troceado nuevo y se quedan como estaban. De los 8 guardados por pregunta: 30 en `base` y 11 en `lists` son de 3 ficheros que cambiaron desde que se indexaron; 11 en cada examen son del portfolio, que no tiene fichero original.

| 172 preguntas, nota del programa | ganadas | perdidas | McNemar p |
|---|---|---|---|
| `whole_lines`, `gemma3:12b` | 3 | 3 | 1,0 |
| `whole_lines`, `qwen3.5:4b` | 3 | 3 | 1,0 |
| `row_rule`, `gemma3:12b` | 7 | 4 | 0,55 |
| `row_rule`, `qwen3.5:4b` | 1 | 1 | 1,0 |

- El agente leyó los 12 casos que cambian de nota con `whole_lines`, sabiendo el brazo. En todos cambia al menos uno de los 5 fragmentos.
  - `gemma3:12b`: 2 ganadas reales, dos fallos del redactor ya conocidos (el portal de una candidatura y el disco de las copias). 1 perdida real (deja de nombrar un framework) y 1 a medias (omite una de tres tecnologías). Las otras 2 solo cambian la forma.
  - `qwen3.5:4b`: ninguna ganada real. 2 perdidas reales: lee 1800 como 18.000, y en una tabla real da la fila equivocada. 1 a medias: el comando sale sin su último paso. Las otras 3 solo cambian la forma.
  - El caso de I12 que dio la pista no cambia de nota. Con `whole_lines`, los dos redactores dan la experiencia correcta, pero el programa no lo cuenta porque la respuesta no copia el texto tal cual.
  - Solo se leyeron los casos que cambian de nota. Con las tuyas, `whole_lines` empata: de 2 a 3 casos de 172 están dentro del ruido de la GPU.
- Puertas: `whole_lines` pasa 1, 2 y 3. `row_rule` falla la 1 y no entra.
- Riesgo sin medir: la regla no es solo para listas. Un fragmento prefiere acabar en párrafo, así que en prosa con párrafos de más de 120 caracteres el solape desaparece. La repetición usó la búsqueda guardada, así que no mide la búsqueda.
- Siguiente paso, con el visto bueno de Tymur, en este orden:
  1. Fijar las puertas y medir la búsqueda de fase 1 con `whole_lines.applied(True)`, sin tocar `core`. Prosa larga con MLDR-es (`eval/phase1/search_mldr.py`) y listas.
  2. Solo si pasa: cambiar el troceador de `core` y apuntarlo en §3.37. Añadir el tipo de continuación a los metadatos del índice, para que un índice viejo no arranque sin reindexar.
  3. Reindexar con `reindex --all` y la API parada, y repetir el examen propio en vivo.
- Límite: en el examen de filas, los 5 fragmentos son el del caso y sus vecinos, no lo que traería la búsqueda real.

## Revisión del código del servicio (2026-12-23)

Rama `review/service-code`. Se leyó `core`, `answer`, el cliente MCP, la pantalla y los scripts de despliegue. Cada fallo tiene un test que fallaba antes del arreglo.

| Fallo | Efecto | Commit |
|---|---|---|
| Dos o más borrados pendientes y uno falla al arrancar | `core` no arrancaba | 37b7caa |
| Carpeta de originales cambiada de sitio, o base de datos vacía | El arranque borraba los originales de más de una hora | 37b7caa |
| Los 503 no decían en el log qué falló | Avería sin pista | 0c2ea29 |
| `owner_id` hasta 128 en `answer` y 256 en `core` | Un usuario podía subir y no preguntar | e0f7f19 |
| 404 y 405 de `answer` sin `code` | Formato distinto del contrato | e0f7f19 |
| `upload_folder` no reconocía el 200 de un duplicado | Lo contaba como rechazado y salía con error | ee02b87 |
| Citas `[1, 2]` y `[2-4]` sin botón en la pantalla | No se podía abrir la fuente desde el texto | 5442aa6 |

Los tests de citas necesitan Node; sin él se saltan. No hay nada desplegado en Skynet.

Límites que quedan, sin arreglar:

- Una copia de PostgreSQL más antigua que los originales: el arranque borra los originales nuevos (aviso en el runbook).
- Una respuesta de más de 20 frases sale sin verificar (`rejected`). No pasó en las 243 respuestas de los exámenes propios.
- 120 claves malas por minuto desde una IP bloquean también las claves buenas de esa IP. Solo importa con varios usuarios.

Opciones apagadas, pendientes de que Tymur decida. Nada borrado:

| Opción | Por qué está apagada | Al quitarla |
|---|---|---|
| `verifier=llm` y `LLM_VERIFIER_*` | No supera a B1 (§3.72) | Cambia el contrato de `/v1/answer` |
| `bm25_extra_languages` | No se activa (§3.85) | `Indexer.metadata()` no puede cambiar |
| `embedding_query_prompt_name` | Candidatos cerrados (§3.84) | Sin efecto fuera de `core` |
| `nli_tokenizer` y `nli_tokenizer_revision` | Solo para candidatos del ciclo V | Los exámenes viejos del ciclo V dejan de repetirse |
| `ANSWER_DOUBT_THRESHOLD_ES` | Revisión en español apagada (§3.82) | Sin efecto en inglés |
| `LLM_FALLBACK_MODEL` | Apagada en Skynet | Casilla de la fase 2 del roadmap |
| Modelo por defecto de `deploy/connect_llm.py` | Es de nube y entrena con lo que recibe (§3.53) | Obliga a escribir el modelo |
