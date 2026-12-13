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

# ---------------------------------------------------------------- kubernetes (kind + Helm)
ENV ?= dev

.PHONY: cluster-up
cluster-up: ## Create the kind cluster, namespaces and random per-env secrets
	./scripts/bootstrap.sh

.PHONY: cluster-down
cluster-down: ## Delete the kind cluster
	kind delete cluster --name sensorhub

.PHONY: chart-check
chart-check: ## Lint the Helm chart and schema-validate both environments
	helm lint chart -f chart/values-dev.yaml
	helm lint chart -f chart/values-prod.yaml
	for e in dev prod; do \
	  helm template sensorhub chart -f chart/values-$$e.yaml -n sensorhub-$$e \
	    | kubeconform -strict -summary -kubernetes-version 1.34.0 || exit 1; \
	done

.PHONY: deploy
deploy: ## helm upgrade --install ENV=dev|prod (Argo CD automates this in phase 4)
	helm upgrade --install sensorhub chart -n sensorhub-$(ENV) \
	  -f chart/values-$(ENV).yaml --wait --timeout 5m

.PHONY: k8s-smoke
k8s-smoke: ## Smoke-test ENV=dev|prod through port-forwards
	./scripts/k8s-smoke.sh $(ENV)
