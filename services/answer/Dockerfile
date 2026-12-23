FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_SYSTEM_PYTHON=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*

# Misma versión de uv que `core` (digest verificado en F05b).
COPY --from=ghcr.io/astral-sh/uv:0.13.8@sha256:5cc1805e2426484abca4ad46ea783bab281fdb225fd82d8ce6d66a81254bac85 /uv /usr/local/bin/uv

# Contexto de construcción: la raíz del repositorio (espacio de trabajo de uv).
# `--locked` exige que existan los manifiestos de todos los miembros; el código y
# las dependencias de `core` (torch incluido) no entran en esta imagen.
COPY pyproject.toml uv.lock ./
COPY services/core/pyproject.toml ./services/core/pyproject.toml
COPY services/answer/pyproject.toml ./services/answer/pyproject.toml
COPY clients/mcp/pyproject.toml ./clients/mcp/pyproject.toml
COPY services/answer/src ./services/answer/src

RUN uv sync --locked --no-dev --package ragmur-answer

ARG APP_UID=10000
RUN useradd --uid "$APP_UID" --create-home --shell /usr/sbin/nologin ragmur \
    && chown -R ragmur:ragmur /app /home/ragmur

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD curl -fsS http://127.0.0.1:8000/health || exit 1

USER ragmur

CMD ["/app/.venv/bin/uvicorn", "ragmur_answer.main:app", "--host", "0.0.0.0", "--port", "8000"]
