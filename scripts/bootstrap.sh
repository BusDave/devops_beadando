#!/usr/bin/env bash
# Prepare a local Kubernetes environment from nothing. Idempotent.
#   1. kind cluster from kind.yaml
#   2. namespaces sensorhub-dev / sensorhub-prod ("restricted" Pod Security)
#   3. per-environment secrets with RANDOM values, created only if missing
#   4. Argo CD (pinned, checksum-verified) + the SensorHub AppProject and
#      Applications; from then on Argo CD deploys whatever main says.
#      Set SKIP_ARGOCD=1 to stop after step 3 (CI uses plain Helm).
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
step "namespace monitoring"
kubectl create namespace monitoring --dry-run=client -o yaml \
  | kubectl label --local -f - -o yaml pod-security.kubernetes.io/enforce=restricted \
  | kubectl apply -f - >/dev/null
kubectl -n monitoring get secret grafana-admin >/dev/null 2>&1 \
  || kubectl -n monitoring create secret generic grafana-admin \
       --from-literal=password="$(openssl rand -hex 16)" >/dev/null

if [[ "${SKIP_ARGOCD:-0}" != 1 ]]; then
  ARGOCD_VERSION=v3.6.6
  if kubectl get namespace argocd >/dev/null 2>&1; then
    step "Argo CD already installed"
  else
    step "installing Argo CD $ARGOCD_VERSION (checksum-verified manifest)"
    tmp="$(mktemp -d)"
    curl -fsSL -o "$tmp/install.yaml" \
      "https://raw.githubusercontent.com/argoproj/argo-cd/$ARGOCD_VERSION/manifests/install.yaml"
    (cd "$tmp" && shasum -a 256 -c "$OLDPWD/gitops/argocd-install.sha256" >/dev/null) \
      || { echo "Argo CD manifest checksum mismatch" >&2; exit 1; }
    kubectl create namespace argocd >/dev/null
    kubectl -n argocd apply --server-side -f "$tmp/install.yaml" >/dev/null
    # Not needed here (no SSO, notifications or ApplicationSets): save ~150 MB RAM.
    kubectl -n argocd scale deploy argocd-dex-server argocd-notifications-controller \
      argocd-applicationset-controller --replicas=0 >/dev/null
    # Poll Git every 60 s instead of the default 180 s.
    kubectl -n argocd patch configmap argocd-cm --type merge \
      -p '{"data":{"timeout.reconciliation":"60s"}}' >/dev/null
    kubectl -n argocd rollout restart statefulset argocd-application-controller >/dev/null
  fi
  kubectl -n argocd rollout status deploy/argocd-repo-server --timeout=300s >/dev/null
  kubectl -n argocd rollout status statefulset/argocd-application-controller --timeout=300s >/dev/null
  step "applying AppProject + Applications (gitops/)"
  kubectl apply -f gitops/project.yaml -f gitops/applications.yaml >/dev/null
fi
step "ready (kubectl context: kind-$CLUSTER)"
