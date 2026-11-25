#!/bin/sh
# Proves a backup can actually be restored: loads a dump into a throw-away
# database and checks the core tables came back with rows.
#
#   ops/restore-test.sh [path/to/dump]      (defaults to the newest in /backups)
#
# Uses PG* env vars for a server where you may create/drop databases. The scratch
# database is dropped afterwards; the live database is never touched.
#
# With the production compose stack (from the repo root):
#   docker compose -f docker-compose.yml -f docker-compose.prod.yml run --rm --entrypoint sh backup /ops/restore-test.sh
set -eu

BACKUP_DIR="${BACKUP_DIR:-/backups}"
dump="${1:-$(ls -1t "$BACKUP_DIR"/vetclinic-*.dump 2>/dev/null | head -n1)}"
[ -n "$dump" ] && [ -f "$dump" ] || { echo "no dump file found" >&2; exit 2; }

scratch="vetclinic_restore_test_$$"
PGDATABASE_ADMIN="${PGADMINDB:-postgres}"

cleanup() { psql -d "$PGDATABASE_ADMIN" -qc "DROP DATABASE IF EXISTS $scratch" >/dev/null 2>&1 || true; }
trap cleanup EXIT

psql -d "$PGDATABASE_ADMIN" -qc "CREATE DATABASE $scratch"
# pgvector must exist before the dump's vector columns are restored.
psql -d "$scratch" -qc "CREATE EXTENSION IF NOT EXISTS vector"
pg_restore --no-owner --exit-on-error -d "$scratch" "$dump"

fail=0
for table in users owners pets appointments invoices invoice_line_items audit_logs alembic_version; do
  n=$(psql -d "$scratch" -Atc "SELECT count(*) FROM $table")
  echo "$table: $n rows"
  [ "$table" = "alembic_version" ] && [ "$n" -lt 1 ] && fail=1
done
[ "$fail" -eq 0 ] && echo "RESTORE TEST PASSED: $dump" || { echo "RESTORE TEST FAILED" >&2; exit 1; }
