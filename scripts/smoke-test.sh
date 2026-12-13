#!/usr/bin/env bash
# Black-box smoke test of a RUNNING deployment (compose or Kubernetes).
# Exercises user flow 1 end to end: device → event → rule → worker → receiver.
#
#   scripts/smoke-test.sh [API_URL] [ADMIN_TOKEN]
#
# Environment:
#   RECEIVER_HOOK_URL   receiver URL as seen BY THE WORKER (default: compose service name)
#   RECEIVER_URL        receiver URL as seen from HERE, to check what arrived
#   SIGNING_SECRET      must match the receiver's MOCK_SIGNING_SECRET
#   TIMEOUT_SECONDS     how long to wait for the delivery (default 60)
set -euo pipefail

API="${1:-http://localhost:8000}"
TOKEN="${2:-local-dev-admin-token}"
RECEIVER_HOOK_URL="${RECEIVER_HOOK_URL:-http://mock-receiver:8080/hook}"
RECEIVER_URL="${RECEIVER_URL:-http://localhost:8080}"
SIGNING_SECRET="${SIGNING_SECRET:-local-dev-signing-secret}"
TIMEOUT_SECONDS="${TIMEOUT_SECONDS:-60}"
RUN_ID="smoke-$(date +%s)-$RANDOM"

json() { python3 -c "import json,sys; print(json.load(sys.stdin)$1)"; }
api() {
  local method=$1 path=$2; shift 2
  curl -fsS -X "$method" "$API$path" -H "authorization: Bearer $TOKEN" \
       -H 'content-type: application/json' "$@"
}
step() { printf '\033[36m==>\033[0m %s\n' "$*"; }
fail() { printf '\033[31mFAIL:\033[0m %s\n' "$*" >&2; exit 1; }

step "waiting for $API/readyz"
for _ in $(seq 1 30); do
  curl -fsS "$API/readyz" >/dev/null 2>&1 && break
  sleep 2
done
curl -fsS "$API/readyz" >/dev/null || fail "API is not ready"

step "creating device, target and rule ($RUN_ID)"
DEVICE=$(api POST /api/v1/devices -d "{\"name\": \"$RUN_ID\"}")
DEVICE_ID=$(json "['id']" <<<"$DEVICE")
DEVICE_KEY=$(json "['api_key']" <<<"$DEVICE")
TARGET_ID=$(api POST /api/v1/targets \
  -d "{\"name\": \"$RUN_ID\", \"url\": \"$RECEIVER_HOOK_URL\", \"signing_secret\": \"$SIGNING_SECRET\"}" \
  | json "['id']")
RULE_ID=$(api POST /api/v1/rules -d "{
  \"name\": \"$RUN_ID\", \"device_id\": \"$DEVICE_ID\", \"target_id\": \"$TARGET_ID\",
  \"condition\": \"temperature > 30 and run_id == \\\"$RUN_ID\\\"\",
  \"message_template\": \"smoke {{ run_id }}: {{ temperature }}\"}" | json "['id']")

cleanup() {
  api DELETE "/api/v1/rules/$RULE_ID" >/dev/null 2>&1 || true
}
trap cleanup EXIT

step "sending a matching event"
EVENT_ID=$(curl -fsS -X POST "$API/api/v1/events" -H "x-device-key: $DEVICE_KEY" \
  -H 'content-type: application/json' \
  -d "{\"temperature\": 42, \"run_id\": \"$RUN_ID\"}" | json "['id']")

step "waiting for the delivery (max ${TIMEOUT_SECONDS}s)"
STATUS=none
for _ in $(seq 1 "$TIMEOUT_SECONDS"); do
  # Other rules (e.g. demo ones) may match too: look at this run's own target.
  STATUS=$(api GET "/api/v1/deliveries?event_id=$EVENT_ID" | python3 -c "
import json, sys
d = [x for x in json.load(sys.stdin) if x['target_id'] == '$TARGET_ID']
print(d[0]['status'] if d else 'none')")
  [[ "$STATUS" == "succeeded" || "$STATUS" == "dead" ]] && break
  sleep 1
done
[[ "$STATUS" == "succeeded" ]] || fail "delivery status is '$STATUS', expected 'succeeded'"

if curl -fsS "$RECEIVER_URL/received" >/dev/null 2>&1; then
  step "checking the receiver"
  curl -fsS "$RECEIVER_URL/received" | python3 -c "
import json, sys
data = json.load(sys.stdin)
hits = [i for i in data['items'] if (i['body'] or {}).get('payload', {}).get('run_id') == '$RUN_ID']
assert hits, 'receiver did not get the message'
assert data['invalid_signatures'] == 0, 'receiver saw invalid signatures'
print('    receiver got:', hits[0]['body']['message'])
"
fi

printf '\033[32mOK:\033[0m flow 1 works end to end (event %s delivered)\n' "$EVENT_ID"
