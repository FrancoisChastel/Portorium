# syntax=docker/dockerfile:1

# Portorium API image.
#
#   docker build -t portorium .
#
# The image holds the service, its locked dependencies and the migrations. It carries no
# configuration: every PORTORIUM_* setting is supplied at run time (see .env.example).

FROM ghcr.io/astral-sh/uv:0.13.12 AS uv

FROM python:3.12-slim AS base
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# --- builder: resolve and install from the lockfile -------------------------------------------
FROM base AS builder
COPY --from=uv /uv /bin/uv
ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app

# Dependencies first, so this layer is rebuilt only when the lockfile changes.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

# Then the project itself. .dockerignore limits the context to what the service needs.
COPY . .
RUN uv sync --locked --no-dev

# --- runtime: no build tools, non-root ---------------------------------------------------------
FROM base AS runtime
RUN groupadd --system --gid 10001 portorium \
    && useradd --system --uid 10001 --gid portorium --no-create-home \
        --shell /usr/sbin/nologin portorium
WORKDIR /app
COPY --from=builder /app /app
# Secure by default: a deployment that sets nothing runs in production mode and refuses to start
# until it is configured. The evaluation stack in compose.yaml switches to development explicitly.
ENV PATH="/app/.venv/bin:${PATH}" \
    PORTORIUM_ENV=production
USER portorium

EXPOSE 8000

# Exits non-zero when /health does not answer 200 within two seconds.
HEALTHCHECK --interval=30s --timeout=3s --start-period=15s --retries=3 \
    CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health', timeout=2)"]

CMD ["portorium", "serve", "--host", "0.0.0.0", "--port", "8000"]
