FROM python:3.12-slim

# Install uv (pinned version for reproducible builds).
COPY --from=ghcr.io/astral-sh/uv:0.10.4 /uv /uvx /bin/

WORKDIR /app

# Install dependencies first, so this layer is cached when only the code changes.
# --locked: use exactly the versions in uv.lock. --no-dev: skip pytest and other dev tools.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache

COPY app ./app

ENV PATH="/app/.venv/bin:$PATH"

# Cloud Run tells the container which port to listen on via $PORT (8080 by default).
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080}"]
