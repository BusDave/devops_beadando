#!/usr/bin/env bash
# Prepare a local Kubernetes environment from nothing. Idempotent.
#   1. kind cluster from kind.yaml
#   2. namespaces sensorhub-dev / sensorhub-prod ("restricted" Pod Security)
#   3. per-environment secrets with RANDOM values, created only if missing
#
# Secrets never live in Git: every cluster gets its own random values, so a
# clean environment needs nobody else's key or password. Existing secrets are
# never overwritten (the database password is fixed when the DB is initialised).
set -euo pipefail
cd "$(dirname "$0")/.."

CLUSTER=sensorhub
step() { printf '\033[36m==>\033[0m %s\n' "$*"; }

if kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
  step "kind cluster '$CLUSTER' already exists"
else
  step "creating kind cluster '$CLUSTER'"
  kind create cluster --config kind.yaml --wait 120s
fi
kubectl config use-context "kind-$CLUSTER" >/dev/null

for env in dev prod; do
  ns="sensorhub-$env"
  step "namespace $ns"
  kubectl create namespace "$ns" --dry-run=client -o yaml \
    | kubectl label --local -f - -o yaml \
        pod-security.kubernetes.io/enforce=restricted \
        pod-security.kubernetes.io/warn=restricted \
    | kubectl apply -f - >/dev/null

  if kubectl -n "$ns" get secret sensorhub-secrets >/dev/null 2>&1; then
    step "secret $ns/sensorhub-secrets exists - kept"
  else
    step "secret $ns/sensorhub-secrets - generating random values"
    # hex: safe inside the database URL
    kubectl -n "$ns" create secret generic sensorhub-secrets \
      --from-literal=admin-token="$(openssl rand -hex 24)" \
      --from-literal=postgres-password="$(openssl rand -hex 24)" \
      --from-literal=demo-signing-secret="$(openssl rand -hex 24)" >/dev/null
  fi
done
step "ready (kubectl context: kind-$CLUSTER)"
