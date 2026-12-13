# syntax=docker/dockerfile:1.7
# One image, several entrypoints (api / worker / migrate / simulator / mock-receiver):
# a single artifact to build, scan, sign and promote between environments.

# Base images are pinned by digest (reproducible builds, no silent upstream
# changes); Dependabot opens a PR when a new digest is published.
ARG PYTHON_IMAGE=python:3.13-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

# ---- build stage: resolve the locked dependencies into a virtualenv ----------
FROM ${PYTHON_IMAGE} AS build
# Pinned uv binary (the lockfile is resolved with it).
COPY --from=ghcr.io/astral-sh/uv:0.13.15@sha256:9e1afff0fa28872489c48436636abdb8b81f1a7cb4ad2052e73cb28b834f0027 /uv /usr/local/bin/uv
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
FROM ${PYTHON_IMAGE} AS runtime
ARG VERSION=dev
ARG REVISION=unknown
LABEL org.opencontainers.image.title="sensorhub" \
      org.opencontainers.image.description="IoT event broker with rule engine and reliable webhook delivery" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}" \
      org.opencontainers.image.licenses="MIT"
# Security updates published after the base image was built (the base digest is
# pinned, so without this, fixed OS CVEs would linger until the next bump).
# hadolint ignore=DL3005
RUN apt-get update \
 && apt-get -y upgrade --no-install-recommends \
 && rm -rf /var/lib/apt/lists/*
# pip is not needed at runtime (the venv is built by uv) and it vendors its own
# copies of urllib3/msgpack/... that only add CVEs: remove it.
RUN rm -rf /usr/local/lib/python3.*/site-packages/pip* /usr/local/lib/python3.*/ensurepip \
           /usr/local/bin/pip* \
 && groupadd --system --gid 10001 app \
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
