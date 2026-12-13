# syntax=docker/dockerfile:1.7
# One image, several entrypoints (api / worker / migrate / simulator / mock-receiver):
# a single artifact to build, scan, sign and promote between environments.

ARG PYTHON_VERSION=3.13

# ---- build stage: resolve the locked dependencies into a virtualenv ----------
FROM python:${PYTHON_VERSION}-slim-bookworm AS build
# Pinned uv binary (the lockfile is resolved with it).
COPY --from=ghcr.io/astral-sh/uv:0.13.15 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Dependencies first, so this layer is cached until uv.lock changes.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-dev --no-install-project
COPY pyproject.toml uv.lock README.md alembic.ini ./
COPY src ./src
COPY migrations ./migrations
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable

# ---- runtime stage: no compiler, no uv, non-root ------------------------------
FROM python:${PYTHON_VERSION}-slim-bookworm AS runtime
ARG VERSION=dev
ARG REVISION=unknown
LABEL org.opencontainers.image.title="sensorhub" \
      org.opencontainers.image.description="IoT event broker with rule engine and reliable webhook delivery" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}" \
      org.opencontainers.image.licenses="MIT"
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app
COPY --from=build --chown=app:app /app/.venv /app/.venv
COPY --from=build --chown=app:app /app/alembic.ini /app/alembic.ini
COPY --from=build --chown=app:app /app/migrations /app/migrations
ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    SENSORHUB_VERSION=${VERSION}
USER 10001:10001
EXPOSE 8000 9100
# Default: the API. Override the command for the other roles (see compose.yaml).
CMD ["uvicorn", "sensorhub.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
