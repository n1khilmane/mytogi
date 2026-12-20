#!/usr/bin/env bash
# TOGI restore runbook (SEC-3): decrypt an age-encrypted pg_dump -Fc and restore it into a
# SCRATCH database, never the live one. Proves a backup is usable and records how long it takes.
#
# Usage:
#   scripts/restore.sh --identity /path/to/age-key.txt --file togi-20261101T031500Z.dump.age
#   scripts/restore.sh --identity KEY --fetch daily/togi-....dump.age   # download first (needs read creds)
#   options: --scratch-db NAME (default togi_restore_test)  --keep (do not drop scratch DB after)
#
# The age PRIVATE key lives only in the password manager: put it on the box briefly
# (chmod 600, delete afterwards) or copy the .age file to a trusted machine and run there with
# PG_EXEC set to a local postgres. Fetching needs a read-capable Spaces key (the backup key is
# write-only); give it via RESTORE_ENV_FILE (same variable names as backup.env).
# Prints table row counts only, never row data or secrets.
set -euo pipefail
umask 077

IDENTITY="" FILE="" FETCH="" SCRATCH="togi_restore_test" KEEP=0
while [ $# -gt 0 ]; do
    case "$1" in
        --identity) IDENTITY="$2"; shift 2 ;;
        --file) FILE="$2"; shift 2 ;;
        --fetch) FETCH="$2"; shift 2 ;;
        --scratch-db) SCRATCH="$2"; shift 2 ;;
        --keep) KEEP=1; shift ;;
        *) echo "unknown arg: $1" >&2; exit 2 ;;
    esac
done

PG_CONTAINER="${PG_CONTAINER:-togi-postgres}"
PG_USER="${PG_USER:-togi}"
PG_DB="${PG_DB:-togi}"
PG_EXEC="${PG_EXEC:-docker exec -i -e PGPASSWORD $PG_CONTAINER}"
export PGPASSWORD="${PG_PASSWORD:-}"

[ -n "$IDENTITY" ] && [ -f "$IDENTITY" ] || { echo "--identity <age key file> required" >&2; exit 2; }
[ -n "$FILE$FETCH" ] || { echo "--file or --fetch required" >&2; exit 2; }
if [ "$SCRATCH" = "$PG_DB" ] || [ "$SCRATCH" = "postgres" ] || [ "$SCRATCH" = "template1" ]; then
    echo "refusing: scratch DB name '$SCRATCH' must not be the live database" >&2
    exit 2
fi
case "$SCRATCH" in *[!a-zA-Z0-9_]*) echo "scratch DB name must be [a-zA-Z0-9_]" >&2; exit 2 ;; esac
command -v age >/dev/null || { echo "age not installed" >&2; exit 1; }

TMP=$(mktemp -d /var/tmp/togi-restore.XXXXXX 2>/dev/null || mktemp -d)
trap 'rm -rf "$TMP"' EXIT

if [ -n "$FETCH" ]; then
    : "${RESTORE_ENV_FILE:?set RESTORE_ENV_FILE to an env file with read-capable SPACES_* vars}"
    # shellcheck disable=SC1090
    . "$RESTORE_ENV_FILE"
    cat > "$TMP/s3cfg" <<EOF
[default]
access_key = $SPACES_ACCESS_KEY
secret_key = $SPACES_SECRET_KEY
host_base = $SPACES_ENDPOINT
host_bucket = %(bucket)s.$SPACES_ENDPOINT
use_https = True
EOF
    FILE="$TMP/$(basename "$FETCH")"
    s3cmd -c "$TMP/s3cfg" --no-progress get "s3://$SPACES_BUCKET/$FETCH" "$FILE" >/dev/null
fi
[ -f "$FILE" ] || { echo "file not found: $FILE" >&2; exit 1; }

START=$(date +%s)
echo "restore: creating scratch DB $SCRATCH"
# shellcheck disable=SC2086
$PG_EXEC dropdb -U "$PG_USER" --if-exists "$SCRATCH"
# shellcheck disable=SC2086
$PG_EXEC createdb -U "$PG_USER" "$SCRATCH"
CREATED=1
# A failed restore must not leave decrypted customer data sitting in the scratch DB.
trap 'rm -rf "$TMP"; if [ "${CREATED:-0}" = 1 ] && [ "$KEEP" -eq 0 ]; then $PG_EXEC dropdb -U "$PG_USER" --if-exists "$SCRATCH" || true; fi' EXIT

echo "restore: decrypting and restoring"
# --no-owner/--no-privileges: scratch restore is for verification, not for taking over live roles.
# shellcheck disable=SC2086
age -d -i "$IDENTITY" "$FILE" | $PG_EXEC pg_restore -U "$PG_USER" -d "$SCRATCH" --no-owner --no-privileges --exit-on-error

echo "restore: verifying"
# shellcheck disable=SC2086
$PG_EXEC psql -U "$PG_USER" -d "$SCRATCH" -Atc \
    "SELECT 'users=' || (SELECT count(*) FROM users) || ' tables=' || (SELECT count(*) FROM pg_tables WHERE schemaname='public') || ' alembic=' || (SELECT version_num FROM alembic_version LIMIT 1)"

END=$(date +%s)
echo "restore: OK in $((END - START))s (date $(date -u +%F))"

if [ "$KEEP" -eq 0 ]; then
    # shellcheck disable=SC2086
    $PG_EXEC dropdb -U "$PG_USER" "$SCRATCH"
    CREATED=0
    echo "restore: dropped scratch DB $SCRATCH"
else
    echo "restore: kept scratch DB $SCRATCH (drop it: dropdb -U $PG_USER $SCRATCH)"
fi
