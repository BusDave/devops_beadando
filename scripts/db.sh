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
pg=(kubectl -n "$ns" exec -i postgres-0 -c postgres --)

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
    # Copy into the pod first: pg_restore reading a custom archive from a
    # kubectl-exec stdin can hang waiting for EOF.
    "${pg[@]}" sh -c 'cat > /tmp/restore.dump' < "$file"
    "${pg[@]}" sh -c 'pg_restore -U sensorhub -d sensorhub --clean --if-exists \
      --no-owner --single-transaction --exit-on-error /tmp/restore.dump; rc=$?; rm -f /tmp/restore.dump; exit $rc'
    echo "restored $file into $ns"
    ;;
  *) echo "unknown command: $cmd" >&2; exit 2 ;;
esac
