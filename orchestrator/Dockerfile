# ASDLC orchestrator — hand-written this time (the kmcp one was our template).
# Two stages: build the venv with uv, then copy it into a slim runtime image
# that runs as a non-root user and keeps its state on /state (a PVC in-cluster).
FROM python:3.12-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
# dependency layer first (cached unless pyproject/uv.lock change)
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache
# then the code
COPY asdlc_orchestrator ./asdlc_orchestrator
COPY config ./config
RUN uv sync --frozen --no-dev --no-cache

FROM python:3.12-slim
RUN groupadd -g 1000 app && useradd -u 1000 -g app -m app && mkdir -p /state && chown app:app /state
WORKDIR /app
COPY --from=builder --chown=app:app /app /app
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    STATE_PATH=/state/tasks.json \
    PIPELINE_PATH=/app/config/pipeline.yaml
USER app
EXPOSE 8080
VOLUME ["/state"]
CMD ["python", "-m", "asdlc_orchestrator"]
