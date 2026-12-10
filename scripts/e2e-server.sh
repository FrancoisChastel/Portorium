#!/usr/bin/env bash
# The API for the end-to-end tests in CI: a throwaway SQLite database, fresh secrets and signing
# key, the development seed, development sign-in, and the built console served under /console/.
#
# Playwright starts it (console/playwright.ci.config.ts); run `npm run build` in console/ first.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PORT="${PORTORIUM_E2E_PORT:-18080}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

[[ -f "$ROOT/console/dist/index.html" ]] || { echo "e2e-server: build the console first (npm run build)." >&2; exit 1; }

export PORTORIUM_ENV=development
export PORTORIUM_AUTH_MODE=dev
export PORTORIUM_DEV_SIGN_IN=true
PORTORIUM_DEV_AUTH_SECRET="$(openssl rand -hex 32)"
PORTORIUM_SAMPLING_SEED="$(openssl rand -hex 32)"
export PORTORIUM_DEV_AUTH_SECRET PORTORIUM_SAMPLING_SEED
# One key for the seed and the server, so the reports the seed signs verify in the served API.
openssl genrsa -out "$WORK/signing-key.pem" 2048 2>/dev/null
PORTORIUM_SIGNING_KEY_PEM="$(cat "$WORK/signing-key.pem")"
export PORTORIUM_SIGNING_KEY_PEM
export PORTORIUM_SAMPLING_SEED_ID=e2e-seed
export PORTORIUM_DATABASE_URL="sqlite:///$WORK/portorium.db"
export PORTORIUM_PUBLIC_URL="http://127.0.0.1:$PORT"
export PORTORIUM_CONSOLE_DIR="$ROOT/console/dist"

cd "$ROOT"
"$ROOT/.venv/bin/portorium" db upgrade
"$ROOT/.venv/bin/python" scripts/seed_dev.py
"$ROOT/.venv/bin/portorium" serve --host 127.0.0.1 --port "$PORT"
