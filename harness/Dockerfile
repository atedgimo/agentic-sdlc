# Step 15 bake-off adapters: one image serving an A2A endpoint per alternative Coder harness.
#   arm B  goose   — the Goose CLI, wired to OUR ToolServer over MCP (the same five tools the Coder has)
#   arm C  mini    — mini-swe-agent, bash only, in the task's own clone on the shared workspace PVC
# pytest is installed because arm C's bash runs the project's tests itself (arms A and B call the ToolServer's tool).
FROM python:3.12-slim

ARG GOOSE_VERSION=v1.48.0
ARG TARGETARCH=arm64

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git bzip2 libxcb1 libdbus-1-3 \
    && rm -rf /var/lib/apt/lists/*

# Goose: the official release binary (the PyPI name `goose-ai` is an unrelated package — never install that).
RUN set -eu; \
    case "${TARGETARCH}" in arm64) GARCH=aarch64 ;; amd64) GARCH=x86_64 ;; *) GARCH=aarch64 ;; esac; \
    url="https://github.com/aaif-goose/goose/releases/download/${GOOSE_VERSION}/goose-${GARCH}-unknown-linux-gnu.tar.bz2"; \
    curl -fsSL "$url" -o /tmp/goose.tar.bz2; \
    tar -xjf /tmp/goose.tar.bz2 -C /usr/local/bin; \
    rm -f /tmp/goose.tar.bz2; \
    chmod +x /usr/local/bin/goose*; \
    /usr/local/bin/goose --version

# The task's clone on the shared PVC is owned by the ToolServer's uid, not ours; without this git refuses it with
# "detected dubious ownership" — which would silently empty the synthesized writes AND break the harness's own commits.
RUN git config --system --add safe.directory '*'

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache
COPY src/ ./src/

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH=/app/src \
    PYTHONUNBUFFERED=1 \
    WORKSPACE=/workspace \
    HOST=0.0.0.0 \
    PORT=8080
EXPOSE 8080
CMD ["python", "-m", "server"]
