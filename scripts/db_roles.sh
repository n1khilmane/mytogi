#!/usr/bin/env bash
# Apply scripts/db_roles.sql (SEC-2) inside the postgres container. Idempotent. Run as root on the droplet.
#
# Passwords come from the environment (or an interactive prompt) and are fed to psql on STDIN, so
# they never appear in argv or `ps`. Nothing secret is printed. Generate with `openssl rand -hex 24`
# and store each in the password manager first. They must be [A-Za-z0-9_-]{24,} (URL- and quote-safe).
#
#   TOGI_OWNER_PASSWORD   togi_owner    (migrations only)
#   TOGI_APP_PASSWORD     togi_app      (api + workers)
#   TOGI_RO_PASSWORD      togi_readonly (backups, ad-hoc reads)
#   TOGI_SUPERUSER_PASSWORD  optional: reset the break-glass `togi` password (SCRAM)
#   PGPASSWORD            optional: current `togi` password, needed once pg_hba no longer trusts local
#
# Test hook: PG_EXEC overrides how psql is reached (default: docker exec into togi-postgres).
set -euo pipefail
umask 077

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
SQL="$REPO/scripts/db_roles.sql"
PG_CONTAINER="${PG_CONTAINER:-togi-postgres}"
PG_USER="${PG_USER:-togi}"
PG_DB="${PG_DB:-togi}"
PG_EXEC="${PG_EXEC:-docker exec -i -e PGPASSWORD $PG_CONTAINER}"

get_secret() {
    # $1 = env var name, $2 = required (1/0)
    local name="$1" required="$2" val
    val="${!name:-}"
    if [ -z "$val" ] && [ -t 0 ]; then
        read -rsp "$name: " val; echo >&2
    fi
    if [ -z "$val" ]; then
        [ "$required" = 1 ] && { echo "$name not set" >&2; exit 1; }
        return 0
    fi
    if ! printf '%s' "$val" | grep -Eq '^[A-Za-z0-9_-]{24,}$'; then
        echo "$name must match [A-Za-z0-9_-]{24,} (try: openssl rand -hex 24)" >&2
        exit 1
    fi
    printf -v "$name" '%s' "$val"
}

get_secret TOGI_OWNER_PASSWORD 1
get_secret TOGI_APP_PASSWORD 1
get_secret TOGI_RO_PASSWORD 1
get_secret TOGI_SUPERUSER_PASSWORD 0

[ -f "$SQL" ] || { echo "missing $SQL" >&2; exit 1; }

echo "applying $SQL to database $PG_DB as $PG_USER"
{
    printf "\\\\set owner_pw '%s'\n" "$TOGI_OWNER_PASSWORD"
    printf "\\\\set app_pw '%s'\n" "$TOGI_APP_PASSWORD"
    printf "\\\\set ro_pw '%s'\n" "$TOGI_RO_PASSWORD"
    if [ -n "${TOGI_SUPERUSER_PASSWORD:-}" ]; then
        printf "\\\\set superuser_pw '%s'\n" "$TOGI_SUPERUSER_PASSWORD"
    fi
    cat "$SQL"
} | $PG_EXEC psql -X -q -U "$PG_USER" -d "$PG_DB" -v ON_ERROR_STOP=1
echo "done"
