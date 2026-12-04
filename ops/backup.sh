#!/bin/sh
# Database backup. Uses the standard PG* env vars (PGHOST, PGUSER, PGPASSWORD, PGDATABASE).
#
#   backup.sh          one dump now
#   backup.sh loop     dump now, then every 24h (what the compose backup service runs)
#
# Dumps are custom-format (-Fc), compressed, written atomically to /backups, and
# pruned after BACKUP_KEEP_DAYS (default 30). A backup you have never restored is
# not a backup: run ops/restore-test.sh regularly.
#
# These files sit on the SAME machine as the database; the compose "offsite"
# service (ops/offsite-backup.sh) uploads them encrypted to cloud storage.
set -eu

BACKUP_DIR="${BACKUP_DIR:-/backups}"
KEEP_DAYS="${BACKUP_KEEP_DAYS:-30}"

dump_once() {
  stamp=$(date -u +%Y%m%dT%H%M%SZ)
  tmp="$BACKUP_DIR/.vetclinic-$stamp.dump.partial"
  final="$BACKUP_DIR/vetclinic-$stamp.dump"
  mkdir -p "$BACKUP_DIR"
  pg_dump -Fc --no-owner --file="$tmp"
  # Refuse to keep an unreadable dump.
  pg_restore --list "$tmp" >/dev/null
  mv "$tmp" "$final"
  echo "backup ok: $final ($(wc -c <"$final") bytes)"
  find "$BACKUP_DIR" -name 'vetclinic-*.dump' -mtime "+$KEEP_DAYS" -print -delete
}

if [ "${1:-}" = "loop" ]; then
  while true; do
    dump_once || echo "BACKUP FAILED at $(date -u)" >&2
    sleep 86400
  done
else
  dump_once
fi
