# syntax=docker/dockerfile:1

ARG PYTHON_IMAGE=python:3.11.18-alpine3.24
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.6

FROM ${UV_IMAGE} AS uv

# ---------------------------------------------------------------------------
# Builder: resolve and install dependencies into /app/.venv
# ---------------------------------------------------------------------------
FROM ${PYTHON_IMAGE} AS builder

COPY --from=uv /uv /usr/local/bin/uv

# Pull in patched Alpine packages (openssl, musl, busybox, ...)
# git: the version of xtreamcodeserver comes from its tags (setuptools-scm)
RUN apk upgrade --no-cache \
    && apk add --no-cache git

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_NO_DEV=1

COPY pyproject.toml uv.lock ./
COPY xtreamcodeserver ./xtreamcodeserver

# Version of xtreamcodeserver (setuptools-scm), first found wins:
# - XTREAMCODESERVER_VERSION build argument (e.g. 1.1.0.post14)
# - git history of the submodule, present when building from a local folder
# - 0.0.0 (build from a git URL: the context has no .git)
ARG XTREAMCODESERVER_VERSION=""
RUN --mount=type=bind,source=.,target=/context \
    if [ -d /context/.git/modules/xtreamcodeserver ]; then \
        mkdir -p .git/modules && cp -r /context/.git/modules/xtreamcodeserver .git/modules/; \
    fi \
    && if [ -n "$XTREAMCODESERVER_VERSION" ]; then \
        export SETUPTOOLS_SCM_PRETEND_VERSION_FOR_XTREAMCODESERVER="$XTREAMCODESERVER_VERSION"; \
    fi \
    && uv sync --frozen --no-dev

# ---------------------------------------------------------------------------
# Runtime: minimal image, no compilers, no pip/setuptools/wheel, no uv
# ---------------------------------------------------------------------------
FROM ${PYTHON_IMAGE}

# Pull in patched Alpine packages and drop the bundled pip toolchain
# (pip, setuptools, wheel and their vendored copies are not needed at runtime).
# ffmpeg + a font: live videos showing a progress (Refresh movie).
RUN apk upgrade --no-cache \
    && apk add --no-cache ffmpeg font-dejavu \
    && python -m pip uninstall -y pip setuptools wheel \
    && rm -rf /usr/local/lib/python3.11/ensurepip \
              /usr/local/lib/python3.11/site-packages/* \
              /root/.cache

WORKDIR /app

COPY --from=builder /app/.venv ./.venv
COPY xtreamhub ./xtreamhub

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Shown by the web administration. Last: another version does not build the layers above again
ARG XTREAMHUB_VERSION=dev
ENV XTREAMHUB_VERSION=${XTREAMHUB_VERSION}

# Command to run the application.
CMD [ "python", "-m", "xtreamhub", "-config", "/config/config.yaml" ]
