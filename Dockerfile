FROM ghcr.io/astral-sh/uv:0.13.0 AS uv
FROM python:3.12-slim-bookworm AS builder
COPY --from=uv /uv /uvx /bin/
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_CACHE=1
WORKDIR /app
COPY pyproject.toml uv.lock ./
ARG INSTALL_ML=false
RUN if [ "$INSTALL_ML" = true ]; then uv sync --frozen --no-dev --no-install-project --extra ml; else uv sync --frozen --no-dev --no-install-project; fi
COPY src ./src
RUN if [ "$INSTALL_ML" = true ]; then uv sync --frozen --no-dev --no-editable --extra ml; else uv sync --frozen --no-dev --no-editable; fi
ENV PATH="/app/.venv/bin:$PATH"

FROM builder AS test
RUN uv sync --frozen --group dev && useradd --uid 10001 --create-home app
COPY migrations ./migrations
COPY alembic.ini ./
COPY data ./data
COPY tests ./tests
COPY scripts ./scripts
USER app
CMD ["pytest", "--cov", "--cov-report=term-missing", "--cov-report=xml:/app/reports/coverage.xml", "--cov-report=html:/app/reports/htmlcov"]

FROM python:3.12-slim-bookworm AS base
RUN useradd --uid 10001 --create-home app && install -d -o app -g app /home/app/.cache /home/app/.cache/huggingface
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH" HF_HOME=/home/app/.cache/huggingface
COPY --from=builder --chown=app:app /app/.venv /app/.venv
COPY --chown=app:app migrations ./migrations
COPY --chown=app:app alembic.ini ./
COPY --chown=app:app data ./data
USER app
EXPOSE 8000
CMD ["uvicorn", "supportops.entrypoints.api:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header"]
