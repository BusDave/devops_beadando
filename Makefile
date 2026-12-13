# Common developer tasks. Run `make help` for the list.
SHELL := /bin/bash
.DEFAULT_GOAL := help

API   ?= http://localhost:8000
TOKEN ?= local-dev-admin-token

.PHONY: help
help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

# ---------------------------------------------------------------- development
.PHONY: install
install: ## Install locked dependencies into .venv
	uv sync --frozen

.PHONY: lint
lint: ## Lint, format check and type check
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy

.PHONY: fmt
fmt: ## Auto-format the code
	uv run ruff format .
	uv run ruff check --fix .

.PHONY: test
test: ## Run all tests (starts a throw-away PostgreSQL via testcontainers)
	uv run pytest --cov=sensorhub --cov-report=term-missing

.PHONY: test-unit
test-unit: ## Run only the fast unit tests (no database)
	uv run pytest tests/unit

# ---------------------------------------------------------------- local stack
.PHONY: up
up: ## Build and start the local stack (db, api, worker, mock receiver)
	docker compose up --build -d --wait

.PHONY: demo
demo: ## Start the stack plus the sensor simulator
	docker compose --profile demo up --build -d --wait

.PHONY: down
down: ## Stop the local stack (keeps the database volume)
	docker compose --profile demo down

.PHONY: clean
clean: ## Stop the stack AND delete the database volume
	docker compose --profile demo down -v

.PHONY: logs
logs: ## Follow the logs of all services
	docker compose --profile demo logs -f

.PHONY: smoke
smoke: ## Smoke-test a running stack (API_URL / TOKEN can be overridden)
	./scripts/smoke-test.sh $(API) $(TOKEN)
