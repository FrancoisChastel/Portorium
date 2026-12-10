.DEFAULT_GOAL := help
.PHONY: help install lint format typecheck test check serve migrate up down dev dev-reset

help: ## List the targets
	@awk 'BEGIN {FS = ":.*## "} /^[a-z-]+:.*## / {printf "  %-10s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

install: ## Install the project and its development tools into .venv
	uv sync

lint: ## Lint with ruff
	uv run ruff check .

format: ## Rewrite files to the expected format
	uv run ruff format .

typecheck: ## Type-check with mypy (strict)
	uv run mypy

test: ## Run the tests; fails under 80% coverage
	uv run pytest

check: ## Everything CI checks: lint, format check, type-check, tests
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy
	uv run pytest

serve: ## Run the API locally (needs the PORTORIUM_* settings in the environment)
	uv run portorium serve

migrate: ## Apply database migrations (needs the PORTORIUM_* settings in the environment)
	uv run portorium db upgrade

up: ## Start the evaluation stack (PostgreSQL, migrations, API); needs a .env file
	docker compose up --build --detach --wait

down: ## Stop the evaluation stack; the database volume is kept
	docker compose down

dev: ## Run the API and the console locally, seeded with development data (no Docker)
	scripts/dev.sh

dev-reset: ## Delete .dev/ (secrets, key, database); the next make dev starts from the seed again
	rm -rf .dev
