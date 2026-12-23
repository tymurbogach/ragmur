# AGENTS.md — Ragmur

## Contexto

Ragmur es un servicio RAG expuesto como API HTTP: ingiere documentos, los indexa y responde consultas citando la fuente. Multi-tenant. Son dos servicios en un solo repositorio (decisión del usuario del 2026-12-07, `DECISIONS.md` §3.50): `services/core` (fase 1, sin LLM: ingesta, búsqueda, verificación) y `services/answer` (fase 2, con LLM). `answer` solo habla con `core` por HTTP. Un tercer paquete, `clients/mcp` (`ragmur_mcp`), da Ragmur a los agentes por MCP: es un cliente, no un servicio; no importa `ragmur` ni `ragmur_answer` y solo usa el proxy de la pantalla (`DECISIONS.md` §3.95). Uso actual: RAG personal de Tymur, sin producción (2026-12-21).

Antes de escribir código: leer `ARCHITECTURE.md` (contratos y modelo de datos) y `TASKS.md` (tarea actual). `ROADMAP.md` guarda el mapa por fases y `docs/historial/`, los planes cerrados. `DECISIONS.md` guarda el porqué de cada decisión y las alternativas ya descartadas: consultarlo antes de proponer un cambio de diseño, para no reabrir discusiones cerradas.

Jerga: Tymur es junior y necesita entender en todo momento lo que se hace y lo que se propone. Explicar cada término técnico la primera vez que aparece.

Idioma: español en conversación y documentación. Código, identificadores y mensajes de commit en inglés.

## Reglas de arquitectura

No se modifican sin acordarlo previamente:

1. **Fases secuenciales.** No implementar nada de la fase 2 o 3 mientras la fase 1 no esté cerrada. Si algo de una fase posterior desbloquea la actual, indicarlo y esperar confirmación.
2. **La fase 1 no usa LLM; la fase 2 sí, bajo reglas.** `/search` y `/verify` funcionan sin ningún LLM. En `eval/`, un LLM puede actuar como sistema bajo prueba, lector, candidato a verificador, autor de preguntas con su respuesta y juez de respuestas. Ninguna de esas medidas adopta nada en la fase 1 (`DECISIONS.md` §3.41 y §3.98). Las cifras con LLM se publican aparte de las cifras de fase 1. Decisión del usuario del 2026-11-21: la fase 1 está cerrada y la fase 2 queda abierta. Orden del usuario del 2026-12-07: se construye `services/answer` mientras se mejora la fase 1 (reentrenamiento del verificador en español, plan en `training/PLAN.md`). Decisión del usuario del 2026-12-13: la mejora de la fase 1 queda cerrada con dos límites documentados (`DECISIONS.md` §3.70). La fase 2 vive en el servicio `answer` y `/answer` pasa a ser el endpoint principal. Si una solución de fase 1 requiere un LLM, la solución es incorrecta para esa fase.
3. **`tenant_id` en toda consulta a Qdrant.** Todo test de recuperación incluye comprobación de aislamiento entre tenants, y entre `owner_id` dentro de un mismo tenant.
4. **El tenant se deriva de la API key**, nunca del cuerpo de la petición. El `owner_id` sí llega en la petición: subdivide el espacio del tenant por usuario final, y autenticarlo es responsabilidad de la aplicación cliente.
5. **Dirección de dependencias:** en `core`, `api/` importa de `ingestion/`, `retrieval/` y `verification/`; nunca al revés. En `answer`, `api/` importa de `llm/`, `client/`, `generation/` y `verification/`. La lógica de dominio no conoce FastAPI. `answer` no importa nada del paquete `ragmur` (`core`) y `core` no importa nada de `ragmur_answer`: lo verifican tests de imports.
6. **Sin frameworks RAG de alto nivel.** Nada de LangChain o LlamaIndex como framework. Se acepta `langchain-text-splitters` como utilidad aislada.
7. **Toda llamada a un LLM pasa por la capa `services/answer/src/ragmur_answer/llm/provider.py`.** Ningún módulo invoca directamente a un SDK de proveedor y `core` no importa ningún SDK de LLM.
8. **Todo acceso a Qdrant pasa por `services/core/src/ragmur/retrieval/store.py`.** Ningún otro módulo importa `qdrant_client`. Toda función pública de `store.py` recibe `tenant_id` como primer argumento obligatorio, excepto `create_client()` y `ping()`. Estas dos funciones solo gestionan la conexión y comprueban el servidor; no pueden leer ni escribir documentos o fragmentos. El filtro por tenant se aplica en la capa de aplicación: una consulta que lo omita puede devolver datos ajenos.
9. **Dependencias nuevas justificadas.** Una dependencia de ejecución nueva se propone, se explica frente a lo existente y espera confirmación. Una herramienta de test o desarrollo (grupo `dev`, o `uvx` fuera de `pyproject.toml`) se puede añadir sin pedir permiso: se anota el motivo en `DECISIONS.md`.

10. **Dos servicios, un contrato.** `answer` solo usa el contrato público de `core` (`/v1/search`, `/v1/verify`). No toca PostgreSQL ni Qdrant de `core`. Un endpoint nuevo en `core` es un cambio de contrato: se anota en `ARCHITECTURE.md` y exige repetir Z01. Cada servicio tiene su Dockerfile, su `pyproject.toml` y sus tests, y el repositorio es un espacio de trabajo de `uv` con un solo `uv.lock`.

## Convenciones

- Python 3.12 gestionado con `uv`
- Anotaciones de tipo en toda firma pública; `mypy` debe pasar
- `ruff` para formato y linting
- Pydantic v2 para toda entrada y salida de la API
- SQLAlchemy 2.0 declarativo tipado sobre `asyncpg`; migraciones con Alembic
- Configuración vía `pydantic-settings`; ningún valor hardcodeado que deba ser configuración
- Modelos de ML cargados una vez al arrancar (en el `lifespan`) y reutilizados entre peticiones, nunca instanciados por petición
- Logging estructurado; sin `print`
- Commits semánticos: `feat:`, `fix:`, `refactor:`, `test:`, `docs:`, `chore:`

## Tests

- `pytest`, con estructura espejo de `src/`
- Toda ruta nueva requiere al menos un test de camino correcto y uno de error
- Qdrant y PostgreSQL se levantan con Docker en los tests de integración; no se mockean
- Los modelos de ML sí se mockean en tests unitarios

## Comandos

```bash
uv sync
docker compose up -d
uv run uvicorn ragmur.main:app --reload          # core (fase 1)
uv run uvicorn ragmur_answer.main:app --reload   # answer (fase 2)
uv run pytest
uv run ruff check --fix . && uv run ruff format .
uv run mypy
uv run python -m eval.run
.venv/bin/ragmur-mcp                             # servidor MCP; lo arranca el agente (docs/mcp.md)
uv run python -m deploy.upload_folder CARPETA    # sube documentos por el proxy de la pantalla
uv run python -m eval.live_exam                   # examen vivo con el tenant test (docs/examen-vivo.md)
uv run python -m eval.own_exam run --set lists       # examen con tus documentos (docs/examen-vivo.md)
uv run python -m eval.own_replay score --set lists   # compara cambios del redactor sin desplegar
uv run python -m eval.row_exam score                 # examen de filas: cola cortada en listas
uv run python -m eval.big_exam show                  # examen grande: decide cuándo dejar de afinar
uv run alembic upgrade head
```

## Método de trabajo

- Una tarea de `TASKS.md` por vez; marcar su casilla al completarla
- Crear un commit semántico por cada tarea completada y verificada
- Si hay más de un enfoque razonable, exponer brevemente las opciones y su compromiso antes de implementar. Si solo hay uno sensato, proceder
- Cuando un cambio invalide algo de `ARCHITECTURE.md`, actualizar el documento en el mismo commit
- Si una decisión previa resulta equivocada al implementarla, señalarlo en lugar de rodearla
- Sin abstracciones para necesidades hipotéticas: la interfaz mínima que resuelve el caso actual

## Restricciones

- No dar por válida la calidad de recuperación sin pasarla por `eval/`
- No ajustar troceado, `top_k` ni umbrales sin datos de evaluación
- No publicar una cifra de recuperación sin indicar sobre qué etapa se calcula, ni una de latencia sin indicar el hardware
- No commitear `.env`, claves ni modelos descargados. De `eval/results/` se versionan los resúmenes por ejecución; los volcados por consulta se ignoran
- No modificar el esquema de base de datos sin migración
- No dejar `TODO` en el código: si es trabajo pendiente, va a `TASKS.md`
