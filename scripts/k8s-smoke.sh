#!/usr/bin/env bash
# Run the black-box smoke test (scripts/smoke-test.sh) against a Kubernetes
# environment, through temporary port-forwards.
#   scripts/k8s-smoke.sh dev|prod
set -euo pipefail
cd "$(dirname "$0")/.."
ENV="${1:?usage: $0 dev|prod}"
NS="sensorhub-$ENV"
secret() { kubectl -n "$NS" get secret sensorhub-secrets -o "jsonpath={.data.$1}" | base64 -d; }

kubectl -n "$NS" port-forward svc/sensorhub-api 18000:80 >/dev/null &
PF1=$!
kubectl -n "$NS" port-forward svc/mock-receiver 18080:8080 >/dev/null &
PF2=$!
trap 'kill $PF1 $PF2 2>/dev/null || true' EXIT
sleep 2

RECEIVER_HOOK_URL=http://mock-receiver:8080/hook \
RECEIVER_URL=http://localhost:18080 \
SIGNING_SECRET="$(secret demo-signing-secret)" \
  ./scripts/smoke-test.sh http://localhost:18000 "$(secret admin-token)"
