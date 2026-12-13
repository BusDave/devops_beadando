#!/usr/bin/env bash
# Logical backup / restore of an environment's PostgreSQL (pg_dump custom format).
#   scripts/db.sh backup  <dev|prod>          → backups/<env>-<UTC time>.dump
#   scripts/db.sh restore <dev|prod> <file>   → replaces the database contents
# Restore runs in ONE transaction: on any error nothing changes. The dump also
# holds alembic_version, so the schema version comes back with the data.
# Dumps hold application data (device key hashes, target signing secrets):
# backups/ is gitignored - keep them off Git and off shared drives.
set -euo pipefail
cd "$(dirname "$0")/.."

cmd=${1:?usage: db.sh backup|restore <dev|prod> [file]}
env=${2:?usage: db.sh backup|restore <dev|prod> [file]}
ns="sensorhub-$env"
pg=(kubectl -n "$ns" exec postgres-0 -c postgres --)

case "$cmd" in
  backup)
    mkdir -p backups
    file="backups/$env-$(date -u +%Y%m%dT%H%M%SZ).dump"
    kubectl -n "$ns" exec postgres-0 -c postgres -- pg_dump -U sensorhub -d sensorhub -Fc > "$file"
    [[ "$(head -c5 "$file")" == PGDMP ]] || { echo "not a pg_dump archive: $file" >&2; exit 1; }
    echo "backup: $file ($(wc -c < "$file" | tr -d ' ') bytes)"
    ;;
  restore)
    file=${3:?usage: db.sh restore <dev|prod> <file>}
    # Copy into the pod first and check the size: piping the archive through
    # kubectl-exec stdin can hang or arrive truncated.
    kubectl -n "$ns" cp "$file" postgres-0:/tmp/restore.dump -c postgres
    size=$("${pg[@]}" stat -c %s /tmp/restore.dump)
    [[ "$size" == "$(wc -c < "$file" | tr -d ' ')" ]] || { echo "copy truncated ($size bytes)" >&2; exit 1; }
    # Maintenance window: nothing may use the database while it is replaced.
    # Pause Argo CD auto-sync (self-heal would restart the app), stop API + worker.
    app_exists=$(kubectl -n argocd get application "$ns" -o name 2>/dev/null || true)
    [[ -n "$app_exists" ]] && kubectl -n argocd patch application "$ns" --type merge \
      -p '{"spec":{"syncPolicy":{"automated":null}}}' >/dev/null
    api=$(kubectl -n "$ns" get deploy sensorhub-api -o jsonpath='{.spec.replicas}')
    worker=$(kubectl -n "$ns" get deploy sensorhub-worker -o jsonpath='{.spec.replicas}')
    kubectl -n "$ns" scale deploy sensorhub-api sensorhub-worker --replicas=0 >/dev/null
    kubectl -n "$ns" wait --for=delete pod -l 'app.kubernetes.io/component in (api,worker)' --timeout=120s >/dev/null
    rc=0
    "${pg[@]}" pg_restore -U sensorhub -d sensorhub --clean --if-exists \
      --no-owner --single-transaction --exit-on-error /tmp/restore.dump || rc=$?
    "${pg[@]}" rm -f /tmp/restore.dump
    # Back to normal, also after a failed restore (which changed nothing).
    kubectl -n "$ns" scale deploy sensorhub-api --replicas="$api" >/dev/null
    kubectl -n "$ns" scale deploy sensorhub-worker --replicas="$worker" >/dev/null
    [[ -n "$app_exists" ]] && kubectl apply -f gitops/applications.yaml >/dev/null # re-enables auto-sync
    kubectl -n "$ns" rollout status deploy/sensorhub-api --timeout=180s >/dev/null
    [[ $rc == 0 ]] || { echo "restore FAILED (database unchanged)" >&2; exit "$rc"; }
    echo "restored $file into $ns"
    ;;
  *) echo "unknown command: $cmd" >&2; exit 2 ;;
esac
