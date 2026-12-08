# syntax=docker/dockerfile:1

# Portorium API image.
#
#   docker build -t portorium .
#
# The image holds the service, its locked dependencies, the migrations and the built web console,
# which the API serves under /console/. It carries no configuration: every PORTORIUM_* setting is
# supplied at run time (see .env.example).

FROM ghcr.io/astral-sh/uv:0.13.8 AS uv

# --- console: build the web console with Node; only its output reaches the image ---------------
FROM node:22-slim AS console
WORKDIR /console
COPY console/package.json console/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY console/ ./
# The type check and the tests run in CI; the image only needs the build.
RUN npx vite build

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

# Then the project itself. .dockerignore limits the context to what the service needs. The
# console's sources are not needed at run time: its build comes from the console stage.
COPY . .
RUN uv sync --locked --no-dev && rm -rf console

# --- runtime: no build tools, non-root ---------------------------------------------------------
FROM base AS runtime
RUN groupadd --system --gid 10001 portorium \
    && useradd --system --uid 10001 --gid portorium --no-create-home \
        --shell /usr/sbin/nologin portorium
WORKDIR /app
COPY --from=builder /app /app
COPY --from=console /console/dist /app/console
# Secure by default: a deployment that sets nothing runs in production mode and refuses to start
# until it is configured. The evaluation stack in compose.yaml switches to development explicitly.
ENV PATH="/app/.venv/bin:${PATH}" \
    PORTORIUM_ENV=production \
    PORTORIUM_CONSOLE_DIR=/app/console
USER portorium

EXPOSE 8000

# Exits non-zero when /health does not answer 200 within two seconds.
HEALTHCHECK --interval=30s --timeout=3s --start-period=15s --retries=3 \
    CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health', timeout=2)"]

CMD ["portorium", "serve", "--host", "0.0.0.0", "--port", "8000"]
