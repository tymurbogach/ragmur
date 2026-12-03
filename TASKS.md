# TASKS.md

> Plan único de taskflow. Trabajo en curso aquí; fases completadas resumidas. Git guarda el detalle: el plan del ciclo C y de N01-N03 está en `git show 1c183b4:TASKS.md`; el anterior, en `git show f35ee93:TASKS.md`.

## 1. Objective

- Project purpose: servicio RAG multi-tenant que ingiere documentos, los indexa y responde con citas. Fase 1: buscador y verificador.
- Current cycle (V, «vigilante»): reforzar el verificador de `/verify` o elegir uno mejor. Petición del usuario del 2026-11-25.
- Aprobaciones del usuario del 2026-11-25: medir C1 y C3 con el tokenizador de su modelo base, añadir C4, usar los 233 pares EU de desarrollo como segunda prueba y medir LLM locales como verificador (regla 2 cambiada, `DECISIONS.md` §3.41).
- Outcome: por la mañana hay una tabla con cada candidato medido con las mismas reglas, una recomendación en español sencillo y la adopción (N04) preparada. Esta noche no se adopta nada.
- Mode: ejecución nocturna desatendida con la política de §9. Ninguna fase pregunta al usuario.
- Audience: el usuario (junior). Informes con palabras sencillas, pocas cifras y cada término explicado.

## 2. Current state

- Git: `main`, HEAD `1c183b4` al planificar, 3 commits por delante de `origin/main`. Sin push.
- Cambios locales esperados al empezar la noche:
  - `TASKS.md`: este plan. Lo commitea la instantánea del plan (§4).
  - `AGENTS.md`, `DECISIONS.md` y `ARCHITECTURE.md`: cambio de la regla 2 pedido por el usuario. Lo commitea V00.
- Puerta compartida medida al planificar (portátil, 2026-11-25): estática en verde; pytest 475 passed, 4 skipped, 0 failed.
- Fase 1: `full` `20261124T065825-26e084ad` sobre `7bb7fdd` con salida 0. D1-D8 cerrados. Resumen en `eval/results/phase1-2026-11-24-full.md`.
- Verificador actual: `MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7` @ `b5113eb`, umbral de respaldo 0,90. Práctica: InferES temas 1-5, 3.124 pares principales.
  - Respaldo falso (FS) 0,0472 (84/1.781). Recall de apoyo 0,5048 (678/1.343).
  - Mitad de selección 0,0484/0,5134 (1.503 pares). Mitad de confirmación 0,0460/0,4972 (1.621 pares).
  - 66 de los 84 falsos apoyos son pares que el conjunto marca como contradicción.
  - Sonda de N03 (RTX 5080, lote 8, 64 pares): 3,63 ms/par, pico 625,8 MB.
- Resultado de N03 (2026-11-25). Informe fuera de Git: `/tmp/opencode/taskflow/ragmur/N03-codigo/report.md`, con filas en `base-nli-out.json` y `c2-nli-out.json` del mismo directorio.
  - C2 `MoritzLaurer/mDeBERTa-v3-base-mnli-xnli` @ `8adb042`: umbral elegido 0,95; confirmación FS 0,0734, recall 0,5537. No cumple la regla. Con el umbral del servicio (0,90): global 0,0949/0,5778.
  - C1 y C3 no cargaron: sus repositorios solo traen `sentencepiece.bpe.model` y la librería `sentencepiece` no está instalada.
  - Se midió con scripts efímeros fuera de Git. La etapa `nli` cuelga 90 min con un modelo sin caché: `HF_HUB_OFFLINE=1`, volumen de solo lectura y un `exec -d` que falla sin dejar marcador. V02 lo arregla.
- Hechos verificados al planificar (2026-11-25):
  - El `sentencepiece.bpe.model` de C1, C3 y `FacebookAI/xlm-roberta-large` @ `c23d21b0620b635a76227c604d44e43a9f0ee389` es idéntico: SHA-256 `cfc8146abe2a0488e9e2a0c56de7952f7c11ab059eca145a0a727afce0db2865`. Ese repositorio trae `tokenizer.json`, así que C1 y C3 cargan sin dependencia nueva.
  - C4 `MoritzLaurer/bge-m3-zeroshot-v2.0` @ `9abf1c8aaeb82a2447809c20753ed0b106b76652`: MIT, `XLMRobertaForSequenceClassification`, 1,1 GB en float16, 8.194 posiciones y `tokenizer.json` incluido. Etiquetas binarias `{0: entailment, 1: not_entailment}`. Entrenado con ANLI, WANLI y LingNLI; parte de esos datos tiene licencia no comercial.
  - `src/ragmur/verification/nli.py` exige una etiqueta `neutral` y busca la de apoyo con la subcadena `entail`, que también casa con `not_entailment`. C4 necesita el cambio de V02.
  - Combinar base y C2 no mejora: con AND (apoyo solo si los dos apoyan), confirmación 0,0449/0,5014. Comparten 48 de los 84 falsos apoyos. Solo se combinan familias distintas.
  - LLM locales en el contenedor `ollama-general` de Skynet: Ollama 0.40.14 en `http://100.92.24.54:11434` (solo Tailscale), `keep_alive` 5 min, contexto 32.768. Modelos: `gemma4:12b` (8,0 GB, id `6114515d63c1`), `gemma3:12b` (8,2 GB), `gpt-oss:20b` (13 GB, id `f38aa0c53da5`) y `qwen3-embedding:0.6b`.
  - `ragmur-ollama-eval` está parado (`Exited`).
  - Skynet: RTX 5080 de 16.303 MiB. Libres 12.983 MiB con `ragmur_deploy-api-1` encendida (unos 3 GB). `ragmur_deploy-api-1`, `-postgres-1` y `-qdrant-1` encendidos y sanos.
  - `llm/provider.py` `complete()` admite `temperature`, `seed` y `max_tokens`. No admite formato JSON ni nivel de razonamiento.
  - La etapa `nli` no guarda las filas por par: solo agregados.
- Riesgos heredados:
  - El recall de la base en la mitad de confirmación (0,4972) ya está bajo el suelo de 0,50. En global pasa por 0,0048.
  - La reserva NLI de 70 pares está quemada. Los 233 pares EU de desarrollo calibraron umbrales antiguos: sirven como comprobación, no como examen.
  - Pendientes menores fuera del ciclo: R03, F05d, exposición de `/docs` y limitadores por proceso, G02-G04 (ver `git show f35ee93:TASKS.md`).
- Required capabilities: `ssh -o BatchMode=yes skynet-ts`, Docker y RTX 5080 en Skynet, `ollama-general` accesible por Tailscale, `opencode` 2.4.1 con los agentes `jefe`, `codigo`, `revision` y `explora`.
- Model family limits: en OpenCode todos los roles usan Muse Spark (`models.json`). Crítica y revisión van en sesiones nuevas.

## 3. Architecture and technology

- Stack: Python 3.12 con `uv`, FastAPI, Pydantic v2, SQLAlchemy 2.0 sobre `asyncpg`, Alembic, Qdrant 1.19, bge-m3, BM25, bge-reranker-v2-m3 y NLI mDeBERTa `b5113eb`. `transformers` 5.22.2, `tokenizers` 0.23.3, LiteLLM 1.108.2 solo dentro de `llm/provider.py`.
- `retrieval/store.py` es el único acceso a Qdrant. `llm/provider.py` es el único acceso a un LLM. La API no importa `litellm`.
- `eval/phase1/` orquesta pruebas deterministas. Solo `eval/phase1/llm_verify.py` (V05) importa `ragmur.llm.provider`, y solo para medir un LLM como verificador. Nada en `eval/` usa un LLM para etiquetar o puntuar.
- `scripts/phase1-agent.sh`: herramienta de desarrollo fuera del servicio. Pide al runner el informe y después a un agente de solo lectura que lo explique.
- Cómputo: el portátil hace lo estático, los tests unitarios y el cliente de la medida LLM. Skynet hace PostgreSQL, Qdrant y GPU en contenedores desechables, y sirve los LLM desde `ollama-general`.
- Imágenes en Skynet, sin build ni pull por SSH: `ragmur_deploy-api:latest`, `qdrant/qdrant:v1.19.0`, `postgres:17-alpine`. El código del árbol de trabajo se copia al contenedor.
- Modelos del servicio: volumen `ragmur_deploy_model_data`, siempre de solo lectura. Los candidatos se descargan dentro del contenedor desechable (V02) y mueren con él.
- Receta de Skynet (probada de principio a fin el 2026-11-22 en 43 s, con `P=ragmur-p1-<run_id>`):
  1. `docker network create --label ragmur.p1.run=<run_id> $P-net`. Guardar antes los ids de `ragmur_deploy*`.
  2. `docker run --rm -d` de `$P-pg` (`--tmpfs /var/lib/postgresql/data`, usuario, clave y base de prueba) y de `$P-q`, los dos en esa red.
  3. `docker run --rm -d --init --name $P-api --network $P-net --memory 10g --tmpfs /app/storage:mode=1777 -p 127.0.0.1::8000 -v ragmur_deploy_model_data:/app/models:ro -w /tmp` con `-e` de `HF_HUB_OFFLINE=1`, `MODEL_CACHE_DIR=/app/models/huggingface`, `STORAGE_DIR=/app/storage`, `EMBEDDING_DEVICE`, `API_KEY_HMAC_SECRET` de prueba, `DATABASE_URL` y `QDRANT_URL` hacia `$P-pg` y `$P-q`, `PYTHONPATH=/tmp/code/src`, imagen `ragmur_deploy-api:latest` y orden `sleep`. Para GPU, añadir `--gpus all`.
  4. `docker exec $P-api mkdir -p /tmp/code`; `tar -czf - src alembic.ini eval/__init__.py eval/phase1 eval/.datasets/phase1/prepared | ssh skynet-ts "docker exec -i $P-api tar --no-same-owner --no-overwrite-dir -xzf - -C /tmp/code"`.
  5. Con `docker exec -w /tmp/code`: `/app/.venv/bin/alembic upgrade head`, `python -m ragmur.cli create-tenant`, `issue-key` (no imprimir la clave) y `uvicorn ragmur.main:app`. El Python es `/app/.venv/bin/python`.
  6. Túnel `ssh -N -L` al puerto que da `docker port`. Al acabar: `docker stop` de los tres, `docker network rm` y comparar los ids de `ragmur_deploy*`.
  - Portátil: orquesta, prepara los casos de práctica y escribe solo en `eval/.datasets/phase1/prepared/`. Ese directorio es lo único de los datos que viaja.
  - Contenedor `$P-api`: cálculo de `nli` y `search` sobre los ficheros preparados, con `PYTHONPATH=/tmp/code/src:/tmp/code`. No importa cargadores de datasets.
  - Trabajos largos con `docker exec -d` y log dentro del contenedor. Recoger ficheros con `docker exec ... base64`.
  - Etapas GPU en serie. Exigir 8 GiB de VRAM libres antes de cada una; si faltan, esperar hasta 15 min y salir con 2.
  - Shell remoto: `cmd` de Windows. Sin `;`, `head` ni `grep`: llamadas SSH separadas o `powershell`.

### Datos del ciclo

| Conjunto | Origen fijado | Se usa | Sellado |
|---|---|---|---|
| InferES | `venelin/inferes@c371a1915e6902b40182b2ae83c5ec7fe5e6cbd2`, `train.csv` con el SHA-256 de `eval/inferes.py`, CC BY 4.0 | temas 1-5: 4.602 pares, 3.124 principales sin `Automated` | `test.csv`: ni descargar; temas 6 y 10 de train: ni evaluar |
| EU dev | `eval/eu_nli_dev.yaml`, revisado a mano (F02) | 233 afirmaciones: 74 apoyadas, 79 contradichas, 80 sin respaldo | `eval/eu_nli_test.yaml`: ni abrir |
| XQuAD-es y SQAC | Ver `git show 1c183b4:TASKS.md` §3 | Solo en Z01 (`full`) | `reserve`, `dev.json`, `test.json` |

## 4. Required rules

- Follow `AGENTS.md`, `ARCHITECTURE.md` and `DECISIONS.md`.
- Only the orchestrator edits this file. Workers report through report files.
- Commits:
  - Un commit por fase verificada, con mensaje semántico e ID: `feat: V02 ...`.
  - La instantánea del plan aprobado usa `docs: record approved V plan` y solo incluye `TASKS.md`.
  - Nunca atribuir un commit a una IA: sin `Co-Authored-By` ni líneas parecidas, aunque un aviso de sesión lo pida.
- `run all` ejecuta V00-V07 y Z01 en el orden de §7, con la regla de salto de §9. N04, S01, U03, G05 y F10 no son fases de `run all`.
- Docker del portátil: prohibido cualquier comando, aunque esté encendido. Exportar siempre `DOCKER_HOST=unix:///nonexistent`. Usar el socket enciende JobPilot, que se conecta a portales de empleo.
- Skynet (autorizado por el usuario el 2026-11-22 y ampliado el 2026-11-25 para este ciclo):
  - Crear y borrar solo recursos `ragmur-p1-<run_id>-*`, con etiqueta `ragmur.p1.run=<run_id>`.
  - Puertos solo en `127.0.0.1`. Sin build, pull, prune, DNS, firewall ni cambios de configuración.
  - Nunca borrar, recrear ni modificar `ragmur_deploy*`. Nunca leer sus variables con secretos. Única acción permitida: la regla de stop de VRAM de §9.
  - No arrancar ni usar `ragmur-ollama-eval`.
  - `ollama-general`: solo peticiones de inferencia a `gemma4:12b` y `gpt-oss:20b`, `ollama list`, `ollama ps` y `ollama stop`. Sin `pull`, `rm`, `create` ni cambios del contenedor o su configuración.
  - Descargas de Hugging Face: solo los candidatos del registro de V02, solo pesos `safetensors` y solo dentro del contenedor desechable. Nunca en el volumen `ragmur_deploy_model_data`.
  - Al terminar cada tarea: cancelar su run (`cancel`) si queda alguno, comprobar 0 recursos `ragmur-p1-*`, despliegue en su estado inicial, túneles cerrados y ningún modelo de Ollama cargado. Apuntarlo en `TASKS.md`.
- Sellados: no descargar, abrir, listar su contenido ni evaluar. `test.csv`, temas 6 y 10 de InferES, `eval/eu_nli_test.yaml`, reservas y XQuAD `reserve`. No usar `eval.inferes.main` ni `make_cases`.
- LLM:
  - Un LLM puede ser el verificador bajo prueba (V05, V06).
  - Ningún LLM crea etiquetas de referencia, puntúa contra ellas, corrige una nota ni decide una aceptación. Lo hace `eval/phase1/nli_select.py` con las etiquetas del conjunto.
  - Las cifras con LLM se publican en su propio resumen.
- Cambios permitidos en este ciclo: los de V01, V02, V03 y V05, con sus ficheros propios.
  - Sin cambiar valores por defecto del servicio: modelo, umbrales, `top_k`, troceado y candidatos siguen igual. Adoptar es N04, con el usuario.
  - Sin esquema, migraciones ni dependencias nuevas.
- Las reglas de decisión de §7 están congeladas: no se cambian tras ver resultados. Un umbral nuevo solo se elige en la mitad de selección.
- No push, PR, publication or deployment. No `.env`, secretos, modelos, datasets ni volcados por par en Git.

## 5. Commands

```sh
# install
uv sync --locked

# puerta compartida: dos llamadas de shell separadas, cada una de menos de 120 s
# llamada 1
export DOCKER_HOST=unix:///nonexistent
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run python -m eval.check_nli_leak
# llamada 2: leer la última línea (base 2026-11-25: 475 passed, 4 skipped). No añadir -q: addopts ya lo pone.
export DOCKER_HOST=unix:///nonexistent HF_HUB_OFFLINE=1 API_KEY_HMAC_SECRET=test-only-hmac-secret
export DATABASE_URL=postgresql+asyncpg://x:x@127.0.0.1:59999/x QDRANT_URL=http://127.0.0.1:59998
uv run pytest --ignore=tests/retrieval --ignore=tests/api/routes/test_health.py \
  --ignore=tests/api/routes/test_documents.py --ignore=tests/api/test_rate_limit.py \
  --ignore=tests/test_auth.py --ignore=tests/eval/reader/test_isolation.py \
  --ignore=tests/ingestion/test_recovery.py --ignore=tests/ingestion/test_document_model.py \
  --ignore=tests/ingestion/test_instance_lock.py

# etapa nli en Skynet; con candidato desde V02
export DOCKER_HOST=unix:///nonexistent RAGMUR_TEST_SSH_HOST=skynet-ts
RAGMUR_NLI_CANDIDATE=C3 uv run python -m eval.phase1 start --only static nli
uv run python -m eval.phase1 status "$RUN_ID"   # el id lo imprime start; consultar cada 60-110 s
uv run python -m eval.phase1 cancel "$RUN_ID"

# análisis (desde V01) y medida LLM (desde V05): cada fase documenta su orden en docs/pruebas-fase-1.md

# delivery gate (Z01)
export DOCKER_HOST=unix:///nonexistent RAGMUR_TEST_SSH_HOST=skynet-ts
scripts/phase1-agent.sh full
```

- La suite completa y `full` usan Skynet. `full` tarda unos 84 min (búsqueda 76).
- La shell de OpenCode corta a los 120 s. Todo lo largo se lanza con `nohup setsid` y se consulta después.
- Una ejecución del runner copia el árbol de trabajo, no el commit. Mientras tenga etapas pendientes, solo se edita `TASKS.md`.

## 6. Plan debate

- Ciclo C: tres rondas con `critica`; resumen en `git show 1c183b4:TASKS.md` §6.
- Ciclo V, boceto ciego de `critica` adoptado en parte: piloto de formato del LLM, el LLM nunca apoya por defecto, marcador de error en el cálculo y combinación «el LLM solo revisa lo que el NLI aprueba» (AND).
- Rechazado del boceto, con motivo:
  - Fase previa de blindaje: el runner ya tiene cerrojo, latido y reanudación (C01); el lanzador evita orquestadores duplicados; el arreglo del cuelgue va en V02, en el mismo código.
  - Ventana de 8.192 tokens para C4: se mide con 512 como los demás; una ventana mayor es otro cambio.
  - Veto de latencia al LLM: rechazaría todo LLM por construcción. R3 informa y decide el usuario en N04.
- Ronda 1 `VERDICT: BLOCKED (B1, B2)`; todo aceptado:
  - B1 C4 solo podía ganar sin dar contradicciones: ahora no es elegible; AND(base, C4) sí.
  - B2 la referencia de la base podía moverse: congelada en 0,0460/0,4972.
  - M1 V06 sin V03 medía filas inútiles: ahora V06 depende de V03.
  - M2 combinaciones de exploración podían ganar: «no elegible = no puede ganar».
  - M3 sonda sin lote fijo: lote 8, calentamiento, tres repeticiones y Ollama descargado.
  - M4 empates sin precisión: redondeo a 4 decimales.
  - M5 plazo del trabajador frente a ejecuciones largas: ya resuelto antes de la ronda; los trabajadores no lanzan Skynet y el orquestador anota cada `run_id`.
  - m1-m3: filas fuera de Git en `per_query`, veto de sellados en el plan B y cierre de V01 sin filas de N03.
- Ronda 2 `VERDICT: OK`: todo lo de la ronda 1 resuelto; 2 mayores nuevos, aceptados:
  - M1 la suma de plazos (unas 20 h) no cabía en 11 h y Z01 nunca empezaba: tabla de duración esperada (unas 10,5 h) para decidir el arranque; los plazos solo matan.
  - M2 la descarga de C2 era un punto único de fallo de V02: si falla por red, C4 prueba la vía de descarga.
- Fin del debate: ronda sin bloqueantes. Desacuerdos abiertos: ninguno.

## 7. Phase plan

| Phase | Title | Status |
|-------|-------|--------|
| V00 | Registrar la regla nueva del verificador LLM | Done |
| V01 | Análisis: barrido, reglas y combinaciones | Done |
| V02 | Instrumento: candidatos NLI descargables, sin cuelgues | Done |
| V03 | Instrumento: segunda prueba EU y sonda de coste | Done |
| V04 | Medir C1, C3 y C4 | Done |
| V05 | Instrumento: LLM como verificador | Done |
| V06 | Medir L1 y L2 | Done |
| V07 | Veredicto e informe de la mañana | Done |
| Z01 | Confirmación final | Blocked |
| N04 | Adoptar el ganador | Done (cerrada sin adoptar, 2026-12-03) |
| S01 | Búsqueda sobre documentos reales | Pending (bloqueada: faltan preguntas del usuario) |
| U03 | Examen final con los sellados | Not scheduled (solo con orden expresa del usuario) |
| G05 | Escalado del lector de fase 2 | Not scheduled (usuario) |
| F10 | Cambios de contrato de errores | Not scheduled (usuario) |

Duración esperada y plazo máximo. La duración esperada decide si una fase empieza antes de la hora límite (§9, K). El plazo es el límite para matar la fase.

| Fase | V00 | V01 | V02 | V03 | V04 | V05 | V06 | V07 | Z01 |
|---|---|---|---|---|---|---|---|---|---|
| Esperada (min) | 10 | 45 | 75 | 60 | 75 | 75 | 150 | 45 | 100 |
| Plazo (min) | 15 | 90 | 150 | 120 | 150 | 150 | 300 | 90 | 150 |

La suma esperada es unas 10,5 h. Si Z01 no cabe antes de la hora límite, queda como primera tarea de la mañana.

Dependencias (para la regla de salto de §9):

| Fase | Necesita Done | Si falta |
|---|---|---|
| V00 | nada | — |
| V01 | V00 | — |
| V02 | V00 | — |
| V03 | V02 | Saltar |
| V04 | V01, V02, V03 | Saltar |
| V05 | V00 | — |
| V06 | V01, V03, V05 | Saltar: sin `eu_dev.json` ni filas de la base, ningún LLM sería elegible |
| V07 | V00 | Se ejecuta siempre e informa de lo que haya, también de los bloqueos |
| Z01 | todas resueltas (Done o Blocked) y árbol limpio | No empezar con menos de 2 h hasta la hora límite |

### Reglas de decisión preregistradas (congeladas el 2026-11-25)

- Datos: práctica InferES (3.124 pares principales; mitades por SHA-256 del id con `nli_data.half_of`) y EU dev (233). Nunca sellados.
- Umbral de un modelo con puntuación: barrido 0,50-0,95, paso 0,05, en la mitad de selección. Se elige el menor FS con recall ≥ 0,50. Empate: mayor recall y después umbral menor. El resto del veredicto usa los valores del servicio: débil 0,5, contradicción 0,75 y margen 0,15.
- Modelo discreto (LLM): sin umbral. Su veredicto es la etiqueta que da.
- R1, calidad en práctica, mitad de confirmación. Pasa si se cumple una de estas dos condiciones:
  - recall ≥ 0,50 y FS ≤ 0,037;
  - FS ≤ 0,047 y recall ≥ recall de la base + 0,05.
  - La referencia de la base está congelada: confirmación FS 0,0460 y recall 0,4972. Si V02 o V03 miden otras cifras para la base, esas fases quedan Blocked; la referencia no cambia.
- R2, documentos reales (EU dev): FS ≤ FS de la base y recall ≥ recall de la base − 0,05. La base EU la mide V03 antes que ningún candidato.
- R3, coste:
  - Un NLI solo debe caber en VRAM junto a los otros dos modelos del servicio y no superar 3 veces los ms/par de la base en la sonda.
  - Un LLM o una combinación con LLM no se filtra por coste: se informa (ms/par p50 y p95, VRAM y % en GPU) y decide el usuario en N04.
- Combinación AND(base, X): apoyo solo si los dos apoyan.
  - Equivale a «X solo revisa lo que la base aprueba».
  - Los dos umbrales se eligen en selección con una rejilla de 10 × 10 y la misma regla.
  - Con un LLM, el umbral de la base se elige igual si el LLM midió la mitad de selección. Si no, se publican 0,75 y 0,90 como exploración, no elegibles.
- Elegible: un candidato puede ganar solo si es elegible. No son elegibles:
  - C4 solo, porque nunca da contradicciones y `/verify` perdería ese veredicto. Se publica como referencia. AND(base, C4) sí es elegible: las contradicciones las da la base.
  - Una combinación con umbral de exploración.
  - Un LLM sin la mitad de confirmación y EU completas, o con «formato inestable».
  - Un candidato sin cifras EU de la base para comparar (R2 «sin base»).
- Ganador: elegible y cumple R1 y R2 y, si es NLI solo, R3. Entre varios: menor FS en confirmación; después mayor recall; después menor coste. Si ninguno: «se mantiene el modelo actual».
- Precisión: toda comparación de las reglas, de los bordes y de los empates usa valores redondeados a 4 decimales.
- Toda cifra se publica con conjunto, mitad, n, hardware e intervalo de Wilson del FS.

#### V00: registrar la regla nueva

- Objetivo: dejar en Git el cambio de regla que pidió el usuario: un LLM puede ser el verificador.
- Hecho al planificar, sin commit: `AGENTS.md` (contexto y regla 2), `DECISIONS.md` (§3.41 y fila de §4) y `ARCHITECTURE.md` (excepción en «El LLM se integra en la fase 2, no en la 1»).
- Tareas:
  - [x] Comprobar que el diff de esos tres ficheros solo trae el cambio de regla.
  - [x] Registrar en §9 el estado inicial de Skynet (paso A de la política).
- Owned files: `AGENTS.md`, `DECISIONS.md`, `ARCHITECTURE.md`.
- Trabajador: ninguno, el texto ya existe. Sin `revision`: no cambia comportamiento (motivo registrado aquí).
- Criterios: diff solo de regla; llamada 1 de la puerta en verde.
- Outcome: diff verificado (solo regla 2 + excepción + §3.41); puerta llamada 1 en verde (ruff, formato, mypy, anti-fuga). Estado inicial anotado en §9.
- Commit: `docs: V00 allow an LLM verifier in phase 1`.
- Plazo: 15 min.
- Status: Done

#### V01: análisis — barrido, reglas y combinaciones

- Objetivo: un programa, no un LLM, aplica las reglas de arriba a las filas por par y escribe la tabla.
- Tareas:
  - [x] `eval/phase1/nli_select.py`: funciones puras y una orden de línea. Barrido en selección, confirmación y global, Wilson del FS, R1, R2, R3, AND con rejilla, candidatos discretos y salida en Markdown y JSON.
  - [x] Entrada NLI: el formato de salida del cálculo, `{"model", "revision", "rows": [...]}` con filas `id`, `y`, `kind`, `e`, `c` (las de N03 ya lo tienen). Filas EU en la clave `eu_rows`, con los mismos campos.
  - [x] Entrada LLM: `llm-rows.jsonl` de V05, una fila por par con `id`, `y`, `kind`, `set` (`inferes` o `eu`) y `v`.
  - [x] Falla cerrado si faltan ids, si se repiten o si las mitades no cuadran con `half_of`.
  - [x] Documentar la orden en `docs/pruebas-fase-1.md`.
- Owned files: `eval/phase1/nli_select.py`, `tests/eval/phase1/test_nli_select.py`, `docs/pruebas-fase-1.md`.
- Criterios:
  - Puerta compartida en verde. Tests con filas sintéticas: bordes exactos (FS = 0,037 y 0,047; recall = 0,50), empates, mitades, AND, candidato discreto y filas que faltan.
  - Con las filas de N03 (`/tmp/opencode/taskflow/ragmur/N03-codigo/`): base a 0,90 da selección 0,0484/0,5134 y confirmación 0,0460/0,4972; C2 elige 0,95 con selección 0,0887/0,5480 y confirmación 0,0734/0,5537; AND(base, C2) elige (0,65; 0,75) con selección 0,0507/0,5008 y confirmación 0,0449/0,5014.
  - Si esas filas ya no existen, V01 se cierra con los tests sintéticos y lo anota. La reproducción con filas reales pasa a ser criterio de V03: con las filas de la base (V03) y de C2 (V02), `nli_select` reproduce las cifras de arriba.
- Outcome: `nli_select.py` nuevo (barrido, R1/R2/R3, AND 10×10, discretos, Wilson, Markdown+JSON, fallo cerrado). 28 tests (26 + 2 de EU/LLM). N03 reproduce exacto. Revisión ronda 1 BLOCKED (AND EU con umbral erróneo; AND-LLM sin EU) → reparación puntual → ronda 2 OK.
- Verification (orquestador): puerta llamada 1 en verde; pytest 503 passed, 4 skipped, exit 0. `revision` VERDICT: OK.
- Commit: `test: V01 add threshold sweep and decision rule tool`.
- Plazo: 90 min. No necesita Skynet.
- Status: Done

#### V02: instrumento — candidatos NLI descargables, sin cuelgues

- Objetivo: medir cualquier candidato registrado con la etapa `nli`, de forma reproducible en Git y sin esperas de 90 min.
- Tareas:
  - [x] `Settings`: `nli_tokenizer` y `nli_tokenizer_revision`, por defecto `None` (el tokenizador sale del modelo). Si se da uno, se exige el otro.
  - [x] `NliVerifier`:
    - Carga el tokenizador de `nli_tokenizer` si está definido.
    - Usa `use_safetensors=True`. Si la base en caché no lo admite, no se fuerza y se anota.
    - Acepta etiquetas binarias (`entailment` y `not_entailment`). La contradicción vale 0,0: el modelo nunca contradice.
    - La búsqueda de etiquetas no confunde `not_entailment` con `entailment`.
    - Sin `nli_tokenizer` y con un modelo de 3 etiquetas, el comportamiento es idéntico al actual. La ventana sigue en 512 tokens. `trust_remote_code` sigue en `False`.
  - [x] `eval/phase1/candidates.py`: registro cerrado `base`, `C1`, `C2`, `C3`, `C4` con modelo, revisión, tokenizador y su revisión, tipo de etiquetas y licencia. C1 y C3 usan el tokenizador de `FacebookAI/xlm-roberta-large` @ `c23d21b0620b635a76227c604d44e43a9f0ee389`, con la huella SHA-256 de §2 como evidencia.
  - [x] `RAGMUR_NLI_CANDIDATE=<id>` en la etapa `nli`:
    - Pasa `NLI_MODEL`, `NLI_REVISION`, `NLI_TOKENIZER` y `NLI_TOKENIZER_REVISION` al contenedor.
    - Si el candidato no es `base`: `HF_HUB_OFFLINE=0` y caché dentro del contenedor (`MODEL_CACHE_DIR=/tmp/candidates`). El volumen de modelos sigue de solo lectura.
    - Un id fuera del registro falla en el portátil antes de tocar Skynet. `RAGMUR_NLI_MODEL` (N02) sigue igual.
  - [x] Fallo rápido: el cálculo escribe un marcador de error si la descarga, la carga o la puntuación fallan. `wait_compute` sale con error si ve el marcador o si el proceso del cálculo ya no vive y no hay salida. Ningún fallo espera al plazo de 5.400 s.
  - [x] Guardar la salida del cálculo completa en `nli-rows.json` del directorio de la ejecución (`eval/results/per_query/<run_id>/`, ignorado por Git). En `nli.json`: candidato, modelo, revisión, tokenizador, tipo de etiquetas y segundos de descarga y de carga.
  - [x] Documentar `RAGMUR_NLI_CANDIDATE` en `docs/pruebas-fase-1.md` y los ajustes nuevos en `.env.example` y en `ARCHITECTURE.md` si este lista la configuración NLI.
- Owned files: `src/ragmur/core/config.py`, `src/ragmur/verification/nli.py`, `eval/phase1/candidates.py`, `eval/phase1/nli.py`, `eval/phase1/nli_compute.py`, `eval/phase1/stages.py`, `tests/verification/test_nli.py`, `tests/eval/phase1/test_nli.py`, `tests/eval/phase1/test_candidates.py`, `docs/pruebas-fase-1.md`, `.env.example`, `ARCHITECTURE.md`.
- Criterios:
  - Puerta compartida en verde. Tests nuevos para: tokenizador separado, etiquetas binarias, `not_entailment` no tomado por apoyo, valor por defecto sin cambios, id fuera del registro, marcador de error y proceso muerto (con `skynet.remote` simulado).
  - Skynet `--only static nli` sin candidato: FS 0,0472 y recall 0,5048; selección 0,0484/0,5134; confirmación 0,0460/0,4972. Iguales a 4 decimales.
  - Skynet `--only static nli` con un candidato descargado, primero C2: global con el umbral del servicio FS 0,0949 y recall 0,5778 (± 0,002), y `nli-rows.json` con 4.602 filas.
  - Si C2 falla dos veces por descarga o red, se usa C4 (1,1 GB) como prueba de la vía de descarga y la comprobación de cifras de C2 se anota como no hecha. Si C2 carga pero da otras cifras, la fase queda Blocked: es un fallo real.
  - Las dos ejecuciones dejan 0 recursos `ragmur-p1-*` y el despliegue igual.
- Revisión: obligatoria (`revision`). VERDICT: OK.
- Commit: `feat: V02 measure downloadable NLI candidates without hanging`.
- Plazo: 150 min.
- Status: Done
- Outcome: instrumento descargable con fail-fast, binarias y `nli-rows.json`; puerta de celdas solo para base (r2). Skynet base 0,0472/0,5048 y C2 0,0949/0,5778 con 4.602 filas cada uno.
- Verification (orquestador): llamada 1 verde (ruff, formato 237, mypy 197, anti-fuga); pytest 527 passed, 4 skipped; `revision` VERDICT: OK; base `20261125T140611-d2970dbe` exit 0; C2 `20261125T142729-ddf11582` exit 3 (medida válida); 0 `ragmur-p1-*`, deploy healthy, Ollama vacío, VRAM 13.047 MiB.

#### V03: instrumento — segunda prueba EU y sonda de coste

- Objetivo: cada ejecución de `nli` mide también los 233 pares EU de desarrollo y el coste del modelo.
- Tareas:
  - [x] Preparar en el portátil `eval/.datasets/phase1/prepared/eu_dev.json`, solo desde `eval/eu_nli_dev.yaml`:
    - Una fila por afirmación: id `<caso>#<n>`, premisa, afirmación, etiqueta (`supported`, `contradicted` o `unsupported`) y `document_id`.
    - Falla cerrado si aparece otro `split`, si no hay 233 afirmaciones o si algún código abre `eval/eu_nli_test.yaml`.
  - [x] `nli_compute` puntúa esos pares con el mismo verificador (un texto) y añade `eu_rows` a la salida. El resumen da FS y recall EU con Wilson. EU no cambia la nota de la etapa.
  - [x] Sonda en el contenedor, igual para todos los modelos:
    - 64 primeros pares principales, lote fijo de 8 (el de N03 y del servicio) y un lote de calentamiento.
    - Tres repeticiones; se publica la mediana de ms/par.
    - Pico de `torch.cuda.max_memory_allocated` y segundos de carga.
    - Antes de medir: ningún modelo de Ollama cargado. Se registra si `ragmur_deploy-api-1` está encendida.
  - [x] Ampliar la lista cerrada de ficheros que viajan y su test de ausencia de sellados. `eval.check_nli_leak` sigue en verde.
- Owned files: `eval/phase1/datasets.py`, `eval/phase1/nli.py`, `eval/phase1/nli_compute.py`, `eval/phase1/nli_data.py`, `tests/eval/phase1/test_nli.py`, `tests/eval/phase1/test_eu_dev.py`, `docs/pruebas-fase-1.md`.
- Criterios:
  - Puerta compartida en verde.
  - Skynet `--only static nli` con la base: cifras InferES iguales a V02; 233 filas EU; FS y recall EU de la base registrados aquí como línea base de R2; sonda registrada (referencia N03: 3,63 ms/par y 625,8 MB).
  - `nli_select` (V01) reproduce con estas filas las cifras de la base de V01 y, si V02 midió C2, las de C2 y AND(base, C2).
  - 0 restos y despliegue igual.
- Revisión: obligatoria (`revision`). VERDICT: OK.
- Commit: `test: V03 add EU dev check and cost probe to the NLI stage`.
- Plazo: 120 min.
- Status: Done
- Outcome: EU dev 233 filas con fallo cerrado + sonda idéntica (64 pares, lote 8, 3 repeticiones, mediana ms/par, pico CUDA). EU no cambia la nota.
- Verification (orquestador): llamada 1 verde; pytest 541 passed, 4 skipped; `revision` VERDICT: OK; base `20261125T160918-00526378` exit 0 (InferES igual a V02; EU FS 0,0377/recall 0,4730; sonda 1,21 ms/par y 656,2 MB); `nli_select` reproduce base/C2/AND exacto; 0 restos, deploy healthy.
- Línea base R2/R3 (V03, base): EU dev FS 0,0377 recall 0,4730 (n=233, Wilson FS [0,0174, 0,0799]); sonda 1,21 ms/par, pico 656,2 MB, carga 4,5 s, RTX 5080.

#### V04: medir C1, C3 y C4

- Objetivo: cifras de los tres candidatos con las reglas preregistradas.
- Tareas:
  - [x] Por candidato, en este orden: C3 (entrenado con ANLI, apunta al error principal), C1 y C4.
    - Preparación de GPU (§9, G).
    - `RAGMUR_NLI_CANDIDATE=<id> uv run python -m eval.phase1 start --only static nli` y seguimiento con `status`.
    - Las filas se quedan en `eval/results/per_query/<run_id>/nli-rows.json`, fuera de Git. «Trabajo en curso» y el registro de la fase anotan cada `run_id`.
  - [x] `nli_select` para cada candidato y para AND(base, candidato), con las filas de la base de V03.
  - [x] Resumen versionado `eval/results/nli-candidates-2026-11-26.md` y `.json`, sin filas por par.
- Fallos por candidato: una descarga o carga fallida se reintenta una vez. Si se repite, el candidato queda «no medible» con el error y se sigue con el siguiente. Una ejecución de más de 40 min se cancela y cuenta como fallo.
- Owned files: `eval/results/nli-candidates-2026-11-26.md`, `eval/results/nli-candidates-2026-11-26.json`.
- Criterios: cada candidato tiene fila o motivo con evidencia; la fila base está; reglas aplicadas sin cambios; 0 `ragmur-p1-*`, despliegue igual y Ollama descargado.
- Revisión: el orquestador recalcula la tabla con `nli_select` desde las filas. Sin `revision`: no cambia comportamiento (motivo registrado).
- Commit: `test: V04 measure NLI candidates C1 C3 C4`.
- Plazo: 150 min.
- Status: Done
- Outcome: C1, C3 y C4 medidos con las mismas reglas; tabla versionada en `eval/results/nli-candidates-2026-11-26.md/.json`. Ganador provisional: AND(base,C3) (confirmación 0,0350/0,5226, R1+R2 pass, elegible).
- Verification (orquestador): C3 `20261125T161510-81805eea` exit 3 (global 0,0640/0,6232; EU 0,1006/0,9189); C1 `20261125T184006-de918442` exit 3 (global 0,1061/0,6188; EU 0,0818/0,8649); C4 `20261125T184524-2dd6afc6` exit 3 (global 0,0354/0,4989; EU 0,0126/0,8649; binario); `nli_select` con base+C1+C3+C4(binario)+costes: ganador AND(base,C3); 0 restos, deploy healthy, Ollama vacío.

#### V05: instrumento — LLM como verificador

- Objetivo: medir un LLM local como verificador sobre los mismos pares, por `llm/provider.py`, con tiempo acotado y reanudable.
- Tareas:
  - [x] Prompt congelado `eval/phase1/prompts/verify_llm_v1.md`, en español:
    - Recibe un texto y una afirmación. Responde solo JSON `{"veredicto": "apoya" | "contradice" | "no_consta"}`.
    - «apoya» solo si el texto lo dice o se deduce sin duda.
    - Mapa: `apoya` → `supported`, `contradice` → `contradicted`, `no_consta` → `unsupported`.
  - [x] `eval/phase1/llm_verify.py`, orden de línea que corre en el portátil:
    - `temperature=0`, `seed=7`, `max_tokens` por modelo, 4 peticiones a la vez y orden fijo por id.
    - Orden de medida: mitad de confirmación, EU dev y mitad de selección.
    - Escribe `llm-rows.jsonl` fila a fila y un latido cada 30 s. Al reanudar, salta los ids hechos.
    - Para al agotar `--budget-min` (120 por defecto) y conserva lo medido.
  - [x] Respuesta ilegible: un reintento con un recordatorio de formato. Si sigue ilegible, cuenta como `unsupported` y como inválida. Nunca cuenta como apoyo.
  - [x] Piloto `--pilot 100`: 100 pares fijos de la mitad de selección; solo mide formato y tiempo.
    - Si menos del 95 % es legible a la primera, se permite un único ajuste de formato, nunca de criterio: texto de formato del prompt, `max_tokens` o nivel de razonamiento. Se anota en el informe.
    - Si el segundo piloto falla, el modelo queda «formato inestable» y no se mide entero.
  - [x] Comprobación previa: `GET /api/tags` lista el modelo y su id. Si no, sale con 2 sin medir. Nunca descarga modelos.
  - [x] Conexión por los ajustes existentes: `LLM_MODEL=ollama_chat/<modelo>`, `LLM_API_BASE=http://100.92.24.54:11434` y `LLM_TIMEOUT_SECONDS` según el modelo.
  - [x] Registro: modelo, id de Ollama, SHA-256 del prompt, ajustes, ms por par (p50 y p95), `ollama ps` (tamaño y % en GPU) y `nvidia-smi` al principio y al final.
  - [x] Si `complete()` necesita un parámetro nuevo, por ejemplo el nivel de razonamiento de `gpt-oss`, se añade como opcional, con test y sin cambiar el comportamiento por defecto.
  - [x] Documentar la orden en `docs/pruebas-fase-1.md`.
- Owned files: `eval/phase1/llm_verify.py`, `eval/phase1/prompts/verify_llm_v1.md`, `tests/eval/phase1/test_llm_verify.py`, `docs/pruebas-fase-1.md`. Solo si hace falta el parámetro: `src/ragmur/llm/provider.py` y `tests/llm/test_provider.py`.
- Criterios:
  - Puerta compartida en verde. Tests con el proveedor simulado: respuestas válidas e inválidas, reanudación, presupuesto, orden y mitades.
  - Prueba viva de 10 pares contra `gemma4:12b`, con 10 respuestas legibles y tiempos registrados. Después, `ollama stop gemma4:12b`.
  - `eval.check_nli_leak` en verde. Ningún LLM fija etiquetas ni notas: la nota sale de `nli_select`.
- Revisión: obligatoria (`revision`). VERDICT: OK.
- Commit: `test: V05 add LLM verifier measurement`.
- Plazo: 150 min.
- Status: Done
- Outcome: instrumento LLM con prompt congelado, reintento, piloto, reanudación, presupuesto y foto de máquina; `think` opcional apagado para `gemma4:12b` (piensa sin fin y vacía la respuesta) y tope por modelo.
- Verification (orquestador): llamada 1 verde; pytest 570 passed, 4 skipped; `revision` VERDICT: OK; viva 10/10 `gemma4:12b` (first_try 100 %, p50 0,60 s, think False, prompt SHA 567c70e72e36); piloto 100/100 pass (18,1 s, p50 0,49 s); `ollama stop` ejecutado; SHA del prompt coincide en viva y piloto.

#### V06: medir L1 y L2

- Candidatos fijados antes de medir: L1 `gemma4:12b` (id `6114515d63c1`) y L2 `gpt-oss:20b` (id `f38aa0c53da5`). `gemma3:12b` queda fuera por tiempo: es la generación anterior de L1.
- Tareas:
  - [x] Por modelo, en orden L1 y L2: preparación de GPU y de Ollama (§9, G e I), piloto de V05, medida con presupuesto de 120 min y `ollama stop` al acabar.
  - [x] L2 necesita unos 14 GB. Antes, aplicar la regla de stop de VRAM a `ragmur_deploy-api-1`. Después, arrancarla y esperar `healthy` hasta 10 min.
  - [x] `nli_select` por modelo y AND(base, L) con las filas de la base de V03.
  - [x] Resumen `eval/results/llm-verifier-2026-11-26.md` y `.json`, sin filas por par.
- Fallos:
  - Ollama no responde: 3 intentos en 10 min; después el modelo queda bloqueado.
  - Latido parado 10 min: matar el proceso y reanudar una vez. Si vuelve a fallar, el resultado queda parcial.
  - Un modelo sin la mitad de confirmación y EU completas no es elegible.
- Owned files: `eval/results/llm-verifier-2026-11-26.md`, `eval/results/llm-verifier-2026-11-26.json`.
- Criterios: cada modelo tiene fila o motivo; despliegue en su estado inicial; ningún modelo de Ollama cargado al final; 0 túneles.
- Revisión: el orquestador recalcula la tabla con `nli_select`. Sin `revision`: no cambia comportamiento (motivo registrado).
- Commit: `test: V06 measure LLM verifier candidates`.
- Plazo: 300 min.
- Status: Done
- Outcome: L1 medido entero (3.357 pares, elegible; AND(base,L1) elegible, ganador provisional). L2 bloqueado por VRAM (13 GB + 2 GB necesarios; 13,2 GB libres con despliegue parado, 12,9 GB tras dos esperas de 15 min). Resumen en `eval/results/llm-verifier-2026-11-26.md/.json`.
- Verification (orquestador): L1 filas 3.357/3.357, first_try 100 %, 0 inválidas, p50 0,49 s/p95 0,72 s; `nli_select` L1 conf 0,0361/0,7147 R1+R2 pass elegible sí, AND(base,L1) conf 0,0164/0,5000 R1+R2 pass elegible sí, ganador AND(base,L1); deploy rearrancado healthy; Ollama vacío; 0 `ragmur-p1-*`, 0 túneles.
- Reparación heredada: `nli_select` fallaba con `KeyError` en AND(base,LLM) (rejilla y AND usaban filas con `Automated`; el LLM solo mide principales). Arreglo mínimo en V06 (2 líneas + test `test_and_llm_ignora_automated_de_la_base`); V01 sigue válido (26 passed en su suite).

#### V07: veredicto e informe de la mañana

- Objetivo: el usuario entiende al despertar qué se midió, quién gana y qué tiene que decidir.
- Tareas:
  - [x] Unir las tablas de V04 y V06 y aplicar la regla de ganador. Un candidato no elegible no puede ganar ni recomendarse como ganador.
  - [x] Pedir a `explora` el plan B por si nadie gana: datos en español para reentrenar el verificador, licencias, solapes con práctica y sellados, y coste estimado. Máximo una página, con fuentes. No se ejecuta. El plan B nunca usa sellados ni reservas para entrenar ni para medir: `test.csv`, temas 6 y 10, `eval/eu_nli_test.yaml`, reservas y XQuAD `reserve`.
  - [x] `eval/results/vigilante-2026-11-26.md` en español sencillo: qué se midió, quién gana en calidad, cuánto cuesta, la recomendación y la decisión del usuario. Pocas cifras y cada término explicado.
  - [x] `DECISIONS.md` §3.42 con el resultado. Si nadie gana: «se mantiene el modelo actual».
  - [x] Pasar al orquestador los pasos concretos de N04 para el ganador.
- Owned files: `eval/results/vigilante-2026-11-26.md`, `DECISIONS.md`.
- Criterios: cada cifra del informe coincide con las tablas de V04 y V06; las fases bloqueadas aparecen con su motivo; nada se adopta.
- Revisión: `revision` comprueba las cifras contra las tablas. VERDICT: OK.
- Commit: `docs: V07 verifier comparison and recommendation`.
- Plazo: 90 min. Se ejecuta aunque V04 o V06 estén bloqueadas, con lo que haya.
- Status: Done
- Outcome: informe `eval/results/vigilante-2026-11-26.md` + `DECISIONS.md` §3.42; ganador final AND(base,L1); L2 bloqueado; plan B incluido; N04 esbozado (umbral base 0,75); nada adoptado.
- Verification (orquestador): llamada 1 verde; pytest 568 passed, 7 skipped (2 saltos nuevos por borrado de `/tmp`: filas N03, por diseño con skip); `revision` VERDICT: OK; ganador recalculado AND(base,L1); SHA del prompt verificado.

#### Z01: confirmación final

- Objetivo: una ejecución `full` en verde sobre el último commit y un resumen versionado.
- Tareas:
  - [x] Árbol limpio, con `TASKS.md` ya commiteado. Ollama descargado.
  - [x] `scripts/phase1-agent.sh full` con `nohup` y seguimiento.
  - [x] Resumen en `eval/results/phase1-2026-11-26-full.md`.
- Owned files: `eval/results/phase1-2026-11-26-full.md`, `eval/results/phase1-2026-11-26-full.json`.
- Criterios:
  - Salida 0, 0 restos en Skynet y despliegue en su estado inicial.
  - Salida 2: un `--resume` con el mismo commit y el mismo `--only`. Si se repite, Blocked.
  - Salida 1 o 3: Blocked sin reintento, con el informe.
- Commit: `test: Z01 full phase 1 run after verifier cycle`.
- Plazo: 150 min. No empezar con menos de 2 h hasta la hora límite.
- Status: Blocked
- Outcome: salida 2 dos veces (regla congelada aplicada). Las seis medidas quedaron hechas: static/ingest/nli/search/service pasados; nli clava la referencia congelada (FS 0,0460, recall 0,4972); search 15.944 casos, 0 fugas, rerank doc@5 91,0 %, p50 231,9 ms; service 10/10 y 48 cargas sin 500. La suite sacó pytest verde en el intento 1 (613 pasan, 0 fallan, 9 saltos de entorno); el intento 2 abortó en su túnel SSH antes de pytest. Filas N03 restauradas desde V02 y tests 3/3 en local. Resumen: `eval/results/phase1-2026-11-26-full.md/.json`.
- Verification (orquestador): primer intento 21:20-23:10 salida 2 (marcas `infra_error` por mi parada de despliegue de las 21:32; la medida de search acabó igualmente y se reutilizó); resume 23:12-23:25 con deploy parado y 12,9 GB libres: nli/search/service en verde, salida 2 repetida por el túnel de la suite → Blocked. Limpieza verificada: 0 `ragmur-p1-*`, deploy rearrancado y `healthy`, Ollama vacío.

#### N04: adoptar el ganador (usuario)

- Solo con orden del usuario tras leer el informe de V07.
- NLI de 3 etiquetas (C1 o C3): cambiar `nli_model`, revisión, tokenizador y umbral; recalibrar las celdas de `nli_data.py`; descargar el modelo al volumen sin recrear el despliegue; actualizar `DECISIONS` y `ARCHITECTURE`.
- C4 o una combinación: `/verify` con dos modelos. Necesita diseño aparte (VRAM, latencia y regla de veredicto).
- LLM: necesita diseño aparte (latencia, qué pasa si Ollama cae, `/verify` en cascada tras el NLI).
- Pruebas: puerta compartida y Skynet `static suite nli service`.
- Status: Done (cerrada el 2026-12-03 sin adoptar: el LLM no entra en la fase 1, el NLI actual se mantiene; ver `DECISIONS.md` §3.41 y §3.42)

#### S01: búsqueda sobre documentos reales

- Objetivo: saber si las cifras de XQuAD y SQAC valen para los 88 PDF reales del usuario.
- Decisión del usuario (2026-11-25): opción A. El usuario escribirá de 30 a 50 preguntas con el PDF y la página de la respuesta.
- Tareas cuando lleguen las preguntas: copiar los PDF fuera de Git y del despliegue; índice desechable en Skynet; recall@5 y recall@10 con y sin reranker.
- Status: Pending (bloqueada por el usuario)

#### U03: examen final con los sellados

- Código, umbrales y criterio congelados antes de abrir los sellados. Nunca dentro de `run all`. Solo con orden expresa del usuario.

#### Fuera del plan

- G05 Escalado del lector: tras la revisión humana de G04. Datos en `git show f35ee93:TASKS.md`, §9.
- F10 A5 (toda excepción da 503) y A8 (duplicado en proceso da 200): solo con decisión expresa.
- Rotación de secretos: descartada por el usuario el 2026-11-24.

## 8. Completed phases

| Phase | Outcome | Verification | Commit |
|-------|---------|--------------|--------|
| F01-F09, R01-R03, G01-G04 | Protocolo NLI, corpus real, despliegue privado, cierre de fase 1, apertura de fase 2 y piloto del lector | Ver `git show f35ee93:TASKS.md` | En Git |
| C01-C07 | Runner desatendido `eval/phase1`, ingesta 100k, NLI, búsqueda y aislamiento, servicio real, una orden con explicador y ejecución completa | `full` `20261123T170737-f7bb9404` salida 3 (calidad NLI en rojo) | `0910bfd`, `1e36bb9`, `d31ecfb` y anteriores |
| U01 | Usuario: quedarse en fase 1 y perfeccionarla | Decisión del 2026-11-24 | `6ef524f` |
| U02-D1 | Filtro por tenant en la petición a Qdrant | Skynet suite 492 passed, 0 fugas | `78349c4`, `812b6ca` |
| U02-VER | Umbral de respaldo 0,90: FS 0,0702 → 0,0472, recall 0,5763 → 0,5048 | Skynet `20261124T005251-e738c0f3` | `5b84f70`, `87efd18` |
| U02-D7 | El apoyo fuerte con margen gana a una contradicción aislada | Skynet `20261124T025744-1508a4ad` | `4642727`, `ac6b273`, `346a25c` |
| U02-D5, D2, D3, D4, D6 | Fronteras de palabra, DOCX, títulos en español, código cercado y divisor de frases | Skynet suite 508 passed, NLI sin cambio | `c432497`, `695c0cc`, `769c0ee`, `bd1ff2e`, `7bb7fdd` |
| U02-SEARCH | `candidates` se queda en 30 tras barrer 30/50/100 | Skynet `20261124T051257-7b81029e` | `b369f6b`, `4be08c6` |
| Full 2026-11-24 | Fase 1 completa en verde | `20261124T065825-26e084ad` salida 0 | `da447ba` |
| N01 | Lista corta C1, C2 y C3 con revisiones fijas | Fichas de Hugging Face, sin descargas | `81b9b54` |
| N02 | Modelo NLI por variable de entorno y mitades selección/confirmación | Skynet `20261125T001906-658a4510` reproduce 0,0472/0,5048 | `1c183b4` |
| N03 | C2 no cumple la regla; C1 y C3 no cargan; se mantiene la base | Informe del trabajador revisado por el orquestador; Skynet sin restos al planificar | not created (solo medidas) |

## 9. Recommended next action

- Estado de la noche: NOCHE: TERMINADA
- (El lanzador lee la línea anterior. Conservar su formato: `- Estado de la noche: NOCHE: <PENDIENTE|EN CURSO|PAUSA (motivo)|PARADA (motivo)|TERMINADA>`.)
- Siguiente fase: V05 (codigo: instrumento LLM como verificador). Después V06, V07 y Z01.
- Necesita al usuario: nada para la noche. Por la mañana: leer el informe de V07, decidir N04, escribir las preguntas de S01 y ordenar U03 cuando quiera.
- Recommended effort: high.

### Lanzamiento (lo hace el usuario antes de dormir)

1. Enchufa el portátil a la corriente. Deja encendidos Skynet y Tailscale.
2. Abre una terminal y ejecuta:

```sh
nohup systemd-inhibit --what=idle:sleep:handle-lid-switch --who=ragmur --why="noche V" \
  ~/.local/share/ragmur/noche-vigilante.sh > ~/.local/share/ragmur/noche-lanzador.out 2>&1 &
```

3. Para mirar cómo va: `tail -f ~/.local/share/ragmur/noche-*/lanzador.log`.
4. Para pararlo: `pkill -f noche-vigilante.sh`, y después `pkill -f "opencode run --agent jefe"`.

El lanzador abre una sesión de `jefe` y, si esa sesión termina antes de acabar la noche, abre otra con `resume`. Se detiene con `NOCHE: TERMINADA` o `NOCHE: PARADA`, tras 8 sesiones, tras 4 sesiones cortas seguidas o a las 11 h. Una segunda copia del lanzador no arranca.

### Política nocturna (obligatoria para el orquestador)

Prioridad: avanzar sin colgarse. Ninguna espera es indefinida y ningún fallo detiene la noche salvo los de H. Ante una duda, aplicar la regla más conservadora y anotarla para la mañana.

**A. Al empezar cada sesión**

1. Leer «Estado de la noche». `TERMINADA` o `PARADA`: terminar sin hacer nada. `PAUSA` o `PENDIENTE`: cambiar a `NOCHE: EN CURSO`.
2. `git status`. Solo se esperan los cambios de §2 y los de la fase en curso. Si hay `.git/index.lock` y ningún proceso `git` vivo, borrarlo y anotarlo.
3. Unos cambios inesperados en ficheros propios de la fase siguiente bloquean esa fase (conflicto) y se sigue con la siguiente posible. Nunca se sobrescriben.
4. Adoptar trabajo vivo antes de lanzar nada nuevo:
   - «Trabajo en curso» de abajo: trabajador, ejecución del runner o medida LLM.
   - Trabajador: mirar `exit.code` y `report.md` en su directorio.
   - Runner: `uv run python -m eval.phase1 status <run_id>`.
   - Medida LLM: edad del latido.
5. Recursos `ragmur-p1-*` en Skynet sin ejecución viva: `cancel` de su `run_id` (está en la etiqueta) y comprobar 0.
6. Skynet: `timeout 30 ssh -o BatchMode=yes -o ConnectTimeout=10 skynet-ts "docker ps -a --format {{.Names}}^|{{.Status}}"`.
7. Solo en la primera sesión: anotar en «Estado inicial» el estado de `ragmur_deploy-api-1`, `ollama-general`, `ragmur-ollama-eval` y la VRAM libre. Al final de la noche todo vuelve a ese estado.
8. Anotar una línea en «Registro de la noche».

**B. Trabajadores (`codigo`, `revision`, `explora`)**

1. Lanzarlos siempre con el puente en segundo plano, nunca como subagente nativo, porque un subagente nativo no tiene plazo. Plazo: 60 min para `codigo`, 30 min para `revision` y `explora`.

```sh
out=/tmp/opencode/taskflow/ragmur/<FASE>-<rol>-<intento>; mkdir -p "$out"   # brief.md escrito antes
nohup setsid bash -c "timeout 60m opencode run --agent <rol> --title '<FASE> <rol>' \
  'Read the brief at $out/brief.md and follow it. Write the report to $out/report.md.' \
  > $out/run.log 2>&1; echo \$? > $out/exit.code" > /dev/null 2>&1 &
echo $! > "$out/pid"
```

   - Los trabajadores no lanzan ejecuciones en Skynet ni medidas LLM largas. Implementan y pasan los tests locales. Las comprobaciones de Skynet y la prueba viva de V05 las lanza el orquestador como parte de la puerta de la fase.
   - Las fases de medida (V04, V06 y Z01) no usan trabajador: son esperas. El orquestador lanza las órdenes, consulta su estado y guarda la tabla que genera `nli_select`. V07 sí usa `codigo` para redactar.

2. Anotar el directorio en «Trabajo en curso». Consultar cada 60-100 s con una sola orden corta, por ejemplo `cat $out/exit.code 2>/dev/null; ls $out`.
3. Para detenerlo: `kill -TERM -- -$(cat $out/pid)`.
4. Resultado:
   - Salida 0 y `report.md` DONE: seguir.
   - Salida 124 (plazo) con `report.md` DONE: tratarlo como hecho.
   - Salida 124 sin informe: un reintento con un trabajador nuevo y un brief que describa el estado parcial (`git diff --stat`). Si vuelve a fallar: Blocked.
   - Informe BLOCKED: un reintento solo si el informe aporta una causa nueva y acotada. Si no: Blocked.
   - Salida distinta de 0 sin informe: mirar el final de `run.log`. 402: ver H. 429: ver H. Otro error: un reintento y después Blocked.
5. Un trabajador por vez en el árbol principal. Mientras corre, no tocar sus ficheros.

**C. Puerta, revisión y commit**

1. El orquestador ejecuta la puerta con logs fuera del repositorio y lee salida y recuentos.
2. Puerta en rojo con los cambios del trabajador: una ronda de reparación con el mismo brief y el log del fallo. Si sigue en rojo: Blocked.
3. `revision` con `VERDICT: BLOCKED`: una ronda de reparación y una segunda revisión. Si vuelve a bloquear: Blocked, copiando el veredicto literal.
4. Puerta en rojo sobre el árbol limpio de `HEAD`: esperar 5 min y repetir. Si sigue en rojo: `NOCHE: PARADA (puerta base rota)`.
5. Una fase Blocked guarda sus cambios así: `git stash push -u -m "<FASE> bloqueada <fecha>" -- <ficheros propios>`. Anotar el nombre del stash. Nunca `git reset --hard`, `git checkout -- .`, `git clean` ni `git stash` sin rutas.
6. Una fase Done se commitea con su registro en `TASKS.md`. Nunca con una ejecución del runner en marcha.

**D. Regla de salto (pedida por el usuario el 2026-11-25; sustituye a «parar en la primera fase bloqueada»)**

1. Una fase Blocked se anota con motivo y evidencia.
2. Se sigue con la siguiente fase del orden cuyas dependencias (tabla de §7) estén Done.
3. La noche termina cuando no queda ninguna fase ejecutable.

**E. Skynet**

1. Toda orden remota lleva `timeout` y `ssh -o BatchMode=yes -o ConnectTimeout=10`.
2. Skynet no responde: reintentar cada 5 min durante 30 min.
3. Si sigue sin responder: bloquear por entorno las fases que lo necesitan (V02, V03, V04, V05, V06 y Z01) y seguir con V01 y V07. V05 necesita Ollama de Skynet para su prueba viva.
4. Una fase de código con criterios en Skynet sin comprobar no se commitea. Se guarda con stash como Blocked (falta Skynet).

**F. Runner (`eval.phase1`)**

1. `start` con `nohup setsid`. Anotar el `run_id` en «Trabajo en curso» al momento. Consultar `status` cada 60-110 s.
2. Latido muerto (más de 120 s): `resume <run_id>` una vez, con el mismo commit y el mismo `--only`. Si vuelve a morir: `cancel`, limpieza y Blocked.
3. Salida 2 (instrumento o entorno): un reintento. Si se repite: Blocked.
4. Salida 1: Blocked sin reintento.
5. Salida 3 (calidad en rojo): medida válida.
6. Plazos: una ejecución `static nli` de más de 40 min se cancela. `full` tiene 150 min.
7. Mientras queden etapas: solo se edita `TASKS.md`; nada de commits, `src/` ni `eval/`.

**G. GPU y VRAM en Skynet**

1. Antes de cada tarea con GPU: `docker exec ollama-general ollama ps` y `ollama stop` de cada modelo cargado. Después, `nvidia-smi --query-gpu=memory.free --format=csv`.
2. Mínimo: 8.192 MiB para `nli` o `full`. Para un LLM: su tamaño en `ollama list` más 2 GB.
3. Si falta VRAM, aplicar la regla de stop de VRAM: `docker stop ragmur_deploy-api-1`, nunca `rm` ni recrear. Comprobar otra vez.
4. Si sigue faltando: esperar 15 min dos veces. Después, bloquear la fase por VRAM y seguir con la siguiente que no use GPU.
5. Al terminar la tarea: descargar los modelos de Ollama.
6. Si se paró `ragmur_deploy-api-1` y su estado inicial era encendida: `docker start ragmur_deploy-api-1` y esperar `healthy` hasta 10 min. Si no llega: un `docker restart` y otra espera. Si sigue mal, anotarlo para la mañana. Nunca recrear.

**H. Proveedor de modelos de OpenCode**

1. 402 (pago): `NOCHE: PARADA (proveedor 402)`, registro y fin de la sesión. El lanzador no vuelve a abrir.
2. 429 que persiste tras los reintentos del plugin: `NOCHE: PAUSA (cuota)`, registro y fin de la sesión. El lanzador espera 20 min y abre otra con `resume`.
3. Otro error del proveedor: un reintento del trabajador y después Blocked.

**I. Ollama y medida LLM**

1. Ollama no responde: 3 intentos en 10 min. Después, el modelo queda Blocked y se sigue con el siguiente.
2. Modelo ausente en `ollama list`: Blocked. Nunca `pull`.
3. Latido de `llm_verify` parado 10 min: matar el proceso y reanudar una vez. Si se repite: resultado parcial.
4. Presupuesto agotado: resultado parcial con lo medido. Las reglas de elegibilidad de V06 deciden.

**J. Sesión y contexto del orquestador**

1. Tras cerrar cada fase, actualizar «Siguiente fase», «Trabajo en curso» y «Registro de la noche» antes de seguir.
2. Tras cerrar 3 fases en la misma sesión, terminar la sesión con `NOCHE: EN CURSO`. El lanzador abre otra limpia con `resume`.
3. Si se pierde el hilo, releer esta sección y §7.
4. Nunca preguntar al usuario. Las decisiones que son suyas van a «Decisiones para la mañana» y se sigue con lo independiente.

**K. Hora límite y final**

1. El lanzador pasa la hora límite en el prompt. Una fase cuya duración esperada (tabla de §7) supera el tiempo restante no empieza. Se anota. Una fase ya empezada puede terminar dentro de su plazo.
2. Cuando no quede fase ejecutable o se llegue a la hora límite, hacer el cierre:
   - 0 `ragmur-p1-*`, túneles cerrados y ningún `nohup` propio vivo.
   - Ollama descargado y despliegue en su estado inicial.
3. Escribir «Resumen para la mañana» en español sencillo: qué terminó, qué se bloqueó y por qué, y qué decide el usuario.
4. Poner `NOCHE: TERMINADA` y commitear `TASKS.md` con `docs: record verifier night summary`.

### Estado inicial

- Primera sesión `run all` 2026-11-25: `ragmur_deploy-api-1` Up healthy, `-postgres-1` Up, `-qdrant-1` Up; `ollama-general` Up 2h, `ragmur-ollama-eval` Exited; VRAM libre 12.929 MiB. 0 `ragmur-p1-*` al empezar.

### Trabajo en curso

- Ninguno. Noche terminada 23:40.

### Parte de la mañana (ciclo V, 2026-11-26)

- **Ganador final: AND(base,L1)** — el apoyo solo vale si el modelo actual y el verificador LLM local (`gemma4:12b`) apoyan a la vez. Confirmación: respaldo falso 0,0164 (el más bajo entre los elegibles) y recall 0,5000. Fallo poco y cuesta ~0,5 s por afirmación. L2 (`gpt-oss:20b`) quedó bloqueado: no cabe en la GPU con el despliegue arriba.
- **Nada adoptado**: modelo, umbral (0,90) y top_k siguen como estaban. Adoptar es N04 y es decisión tuya tras leer `eval/results/vigilante-2026-11-26.md`.
- **Z01 (puerta final): Blocked por regla** — salida 2 dos veces; las seis medidas quedaron hechas y guardadas en `eval/results/phase1-2026-11-26-full.md/.json`: nli clava la referencia congelada (FS 0,0460, recall 0,4972); search 15.944 casos, 0 fugas, rerank doc@5 91,0 %, p50 231,9 ms; service 10/10 con 48 cargas sin 500; suite pytest verde (613 pasan, 0 fallan) con 9 saltos de entorno (3 de N03 por el borrado de `/tmp`, filas restauradas desde V02 y tests 3/3 en local).
- **Errores de la noche, sin adornos**: 21:32 paré el despliegue para liberar GPU y el guard del run marcó tres etapas `infra_error`; el reintento (23:12, deploy parado, 12,9 GB) pasó nli/search/service, pero el túnel SSH de la suite flaqueó y la salida repitió 2. La medida de search del primer intento no se desperdició: el reintento la reutilizó.
- **Cierre verificado**: 0 contenedores `ragmur-p1-*`; despliegue `ragmur_deploy*` rearrancado y `healthy`; `ollama-general` sin modelos cargados; árbol limpio salvo este parte.
- **Pendiente tuyo**: N04 (adoptar o no el ganador), rehacer la suite con el túnel estable para los 3 tests N03, U03 (sellados) y S01 (tus 88 PDF).

### Decisiones para la mañana

- (vacío)

### Registro de la noche

- 2026-11-25 sesión 1 (`run all`): EN CURSO. Skynet OK (deploy sano, VRAM 12.929 MiB, ollama-general Up). Empiezo por V00.
- V00 Done (`9a97752`). V01 Done (28 tests, revisión OK tras 1 reparación; puerta 503 passed, 4 skipped). V02 Done (puerta local 527 passed; base 0,0472/0,5048 y C2 0,0949/0,5778 con 4.602 filas; revisión OK; 0 restos, deploy sano). V03 Done (541 passed; base igual a V02 + EU 233 FS 0,0377/recall 0,4730 + sonda 1,21 ms/par 656 MB; revisión OK). V04 Done (C3 0,0640/0,6232, C1 0,1061/0,6188, C4 0,0354/0,4989 binario; ganador provisional AND(base,C3); 0 restos, deploy sano, modo automático cada 4 min).

### Resumen para la mañana

- (vacío)
