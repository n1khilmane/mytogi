#!/usr/bin/env bash
# TOGI database backup (SEC-3): pg_dump -Fc -> age (public key) -> DigitalOcean Spaces.
#
# Run by systemd (scripts/systemd/togi-backup.timer) as root. Config comes from an env file
# OUTSIDE the repo (default /etc/togi/backup.env, mode 600; template: scripts/systemd/backup.env.example).
# Nothing plaintext touches disk: the dump is piped straight into age. The Spaces key is
# write-only (PutObject); lifecycle expiry is done server-side (scripts/spaces-lifecycle.json).
#
# Layout in the bucket:  daily/togi-YYYYMMDDTHHMMSSZ.dump.age   (every run)
#                        monthly/togi-YYYYMMDDTHHMMSSZ.dump.age (extra copy on the 1st)
# Fails loudly (non-zero exit, journald line) and alerts via ALERT_WEBHOOK_URL / ALERT_EMAIL.
# Optional HEARTBEAT_URL is pinged on success (dead-man's switch: alerts if the timer never runs).
# Prints no secrets.
set -euo pipefail
umask 077

BACKUP_ENV_FILE="${BACKUP_ENV_FILE:-/etc/togi/backup.env}"
STEP="startup"
STAGE_DIR=""
S3_CFG=""

log() { printf '%s backup: %s\n' "$(date -u +%FT%TZ)" "$*"; }

alert() {
    # $1 = message. Best effort; never fails the script further.
    local msg
    msg="togi backup FAILED on $(hostname): $1"
    if [ -n "${ALERT_WEBHOOK_URL:-}" ]; then
        curl -fsS -m 20 -X POST -H 'Content-Type: application/json' \
            --data "$(printf '{"text":"%s"}' "$msg")" "$ALERT_WEBHOOK_URL" >/dev/null 2>&1 \
            || log "webhook alert could not be sent"
    fi
    if [ -n "${ALERT_EMAIL:-}" ] && command -v mail >/dev/null 2>&1; then
        printf '%s\n' "$msg" | mail -s "togi backup FAILED" "$ALERT_EMAIL" \
            || log "email alert could not be sent"
    fi
}

cleanup() {
    local rc=$?
    [ -n "$STAGE_DIR" ] && rm -rf "$STAGE_DIR"
    [ -n "$S3_CFG" ] && rm -f "$S3_CFG"
    if [ "$rc" -ne 0 ]; then
        log "FAILED at step '$STEP' (exit $rc)"
        alert "step '$STEP', exit $rc"
    fi
    exit "$rc"
}
trap cleanup EXIT

# --- config -------------------------------------------------------------------------
STEP="load config"
if [ ! -f "$BACKUP_ENV_FILE" ]; then
    log "missing $BACKUP_ENV_FILE (see scripts/systemd/backup.env.example)"
    exit 1
fi
MODE=$(stat -c '%a' "$BACKUP_ENV_FILE" 2>/dev/null || stat -f '%Lp' "$BACKUP_ENV_FILE")
case "$MODE" in
    ?00|?0|0) ;;
    *) log "$BACKUP_ENV_FILE mode is $MODE; run: chmod 600 $BACKUP_ENV_FILE"; exit 1 ;;
esac
# shellcheck disable=SC1090
. "$BACKUP_ENV_FILE"

: "${AGE_RECIPIENT:?AGE_RECIPIENT not set}"
: "${SPACES_BUCKET:?SPACES_BUCKET not set}"
: "${SPACES_ENDPOINT:?SPACES_ENDPOINT not set (e.g. nyc3.digitaloceanspaces.com)}"
: "${SPACES_ACCESS_KEY:?SPACES_ACCESS_KEY not set}"
: "${SPACES_SECRET_KEY:?SPACES_SECRET_KEY not set}"
PG_CONTAINER="${PG_CONTAINER:-togi-postgres}"
PG_USER="${PG_USER:-togi}"
PG_DB="${PG_DB:-togi}"
# PG_EXEC is overridable for tests; default runs inside the postgres container.
PG_EXEC="${PG_EXEC:-docker exec -i -e PGPASSWORD $PG_CONTAINER}"
export PGPASSWORD="${PG_PASSWORD:-}"

for bin in age s3cmd curl; do
    command -v "$bin" >/dev/null 2>&1 || { log "$bin not installed"; exit 1; }
done

# s3cmd config in a private temp file so keys never appear in argv or the repo.
STEP="prepare"
STAGE_DIR=$(mktemp -d /var/tmp/togi-backup.XXXXXX 2>/dev/null || mktemp -d)
S3_CFG="$STAGE_DIR/s3cfg"
cat > "$S3_CFG" <<EOF
[default]
access_key = $SPACES_ACCESS_KEY
secret_key = $SPACES_SECRET_KEY
host_base = $SPACES_ENDPOINT
host_bucket = %(bucket)s.$SPACES_ENDPOINT
use_https = True
signature_v2 = False
EOF

TS=$(date -u +%Y%m%dT%H%M%SZ)
NAME="togi-$TS.dump.age"
OUT="$STAGE_DIR/$NAME"

# --- dump + encrypt -----------------------------------------------------------------
STEP="pg_dump | age"
log "dumping $PG_DB (pg_dump -Fc) and encrypting"
# pipefail makes a pg_dump failure fail the whole pipeline.
# shellcheck disable=SC2086
$PG_EXEC pg_dump -U "$PG_USER" -Fc "$PG_DB" | age -r "$AGE_RECIPIENT" -o "$OUT"
SIZE=$(wc -c < "$OUT" | tr -d ' ')
# An empty/near-empty file means pg_dump produced nothing useful.
if [ "$SIZE" -lt 1024 ]; then
    log "encrypted dump suspiciously small ($SIZE bytes)"
    exit 1
fi
log "encrypted dump ready: $NAME ($SIZE bytes)"

# --- upload (PutObject only) --------------------------------------------------------
STEP="upload daily"
s3cmd -c "$S3_CFG" --no-progress put "$OUT" "s3://$SPACES_BUCKET/daily/$NAME" >/dev/null
log "uploaded daily/$NAME"
if [ "$(date -u +%d)" = "01" ]; then
    STEP="upload monthly"
    s3cmd -c "$S3_CFG" --no-progress put "$OUT" "s3://$SPACES_BUCKET/monthly/$NAME" >/dev/null
    log "uploaded monthly/$NAME"
fi

# --- heartbeat ----------------------------------------------------------------------
if [ -n "${HEARTBEAT_URL:-}" ]; then
    STEP="heartbeat"
    curl -fsS -m 20 "$HEARTBEAT_URL" >/dev/null || log "heartbeat ping failed (backup itself is fine)"
fi

STEP="done"
log "OK $NAME $SIZE bytes"
