#!/bin/sh
# Off-site copy of the nightly dumps in /backups, encrypted before upload with restic.
#
#   offsite-backup.sh          one upload now
#   offsite-backup.sh loop     upload now, then every 6h (what the compose offsite service runs)
#
# Needs (root .env): RESTIC_REPOSITORY, RESTIC_PASSWORD, and the bucket's credentials,
# e.g. AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY for any S3-compatible store
# (AWS S3, Backblaze B2, Cloudflare R2, Wasabi):
#   RESTIC_REPOSITORY=s3:https://s3.us-west-004.backblazeb2.com/my-clinic-backups
#
# The data is encrypted with RESTIC_PASSWORD on this machine; the storage provider
# only sees ciphertext. LOSE THAT PASSWORD AND THE BACKUPS ARE UNREADABLE - keep a
# copy somewhere other than this server (e.g. your password manager).
#
# Restore: restic restore latest --target /tmp/restore   then   ops/restore-test.sh /tmp/restore/backups/<file>.dump
set -eu

: "${RESTIC_REPOSITORY:?set RESTIC_REPOSITORY}"
: "${RESTIC_PASSWORD:?set RESTIC_PASSWORD}"
SOURCE_DIR="${BACKUP_DIR:-/backups}"

upload_once() {
  # First run: create the (encrypted) repository.
  restic cat config >/dev/null 2>&1 || restic init
  if ! ls "$SOURCE_DIR"/vetclinic-*.dump >/dev/null 2>&1; then
    echo "no dumps in $SOURCE_DIR yet, nothing to upload"
    return 0
  fi
  restic backup --host vetclinic --tag db-dumps "$SOURCE_DIR"
  restic forget --host vetclinic --tag db-dumps \
    --keep-daily "${OFFSITE_KEEP_DAILY:-30}" --keep-weekly 12 --keep-monthly 12 --prune
  # Read back a sample of the stored data so silent corruption is noticed.
  restic check --read-data-subset=5%
  echo "offsite backup ok at $(date -u)"
}

if [ "${1:-}" = "loop" ]; then
  while true; do
    upload_once || echo "OFFSITE BACKUP FAILED at $(date -u)" >&2
    sleep 21600
  done
else
  upload_once
fi
