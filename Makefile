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
cluster-up: ## OpenTofu: kind cluster; then namespaces, random secrets, Argo CD + Applications
	tofu -chdir=infra init -input=false
	tofu -chdir=infra apply -input=false -auto-approve
	./scripts/bootstrap.sh

.PHONY: cluster-down
cluster-down: ## Destroy the cluster (OpenTofu)
	tofu -chdir=infra destroy -input=false -auto-approve

.PHONY: chart-check
chart-check: ## Lint the Helm chart and schema-validate both environments
	helm lint chart -f chart/values-dev.yaml
	helm lint chart -f chart/values-prod.yaml
	for e in dev prod; do \
	  helm template sensorhub chart -f chart/values-$$e.yaml -n sensorhub-$$e \
	    | kubeconform -strict -summary -kubernetes-version 1.34.0 || exit 1; \
	done
	helm lint observability
	helm template monitoring observability -n monitoring \
	  | kubeconform -strict -summary -kubernetes-version 1.34.0
	docker run --rm -v "$$PWD/observability/files:/w" -w /w --entrypoint promtool \
	  prom/prometheus:v3.17.0 test rules rules-test.yml

.PHONY: gitops-status
gitops-status: ## Argo CD sync/health and the image each environment runs
	@kubectl -n argocd get applications -o custom-columns='APP:.metadata.name,SYNC:.status.sync.status,HEALTH:.status.health.status,REVISION:.status.sync.revision'
	@for e in dev prod; do printf '%-5s ' $$e; kubectl -n sensorhub-$$e get deploy sensorhub-api -o jsonpath='{.spec.template.spec.containers[0].image}{"\n"}'; done

.PHONY: backup
backup: ## pg_dump of ENV=dev|prod into backups/
	./scripts/db.sh backup $(ENV)

.PHONY: restore
restore: ## Restore ENV=dev|prod from FILE=backups/<file>.dump
	./scripts/db.sh restore $(ENV) $(FILE)

.PHONY: grafana
grafana: ## Grafana dashboard on http://localhost:3000 (anonymous read-only)
	kubectl -n monitoring port-forward svc/grafana 3000:3000

.PHONY: prometheus
prometheus: ## Prometheus UI (targets, rules, alerts) on http://localhost:9090
	kubectl -n monitoring port-forward svc/prometheus 9090:9090

.PHONY: argocd-ui
argocd-ui: ## Argo CD UI on https://localhost:8443 (prints the admin password)
	@echo "user: admin  password: $$(kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d)"
	kubectl -n argocd port-forward svc/argocd-server 8443:443

.PHONY: deploy
deploy: ## Manual helm install ENV=dev|prod WITHOUT Argo CD (CI / debugging only)
	helm upgrade --install sensorhub chart -n sensorhub-$(ENV) \
	  -f chart/values-$(ENV).yaml --wait --timeout 5m

.PHONY: k8s-smoke
k8s-smoke: ## Smoke-test ENV=dev|prod through port-forwards
	./scripts/k8s-smoke.sh $(ENV)
