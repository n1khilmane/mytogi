"""SELECT-only query channel to the production Postgres.

Prod postgres publishes no TCP port, so queries travel over
    ssh root@droplet "docker exec -i togi-postgres psql ..."
with the SQL on stdin. Two safety layers:
1. Client-side: refuse anything that isn't a single SELECT/WITH statement.
2. Server-side: PGOPTIONS forces default_transaction_read_only=on, so even a
   slipped-through write raises instead of executing.

Results come back as JSONL via row_to_json — robust against newlines and
arbitrary content inside promptText/responseText (CSV is not).
"""
import json
import os
import re
import subprocess
from typing import List

PROD_PG_CONTAINER = "togi-postgres"


def _ssh_target() -> str:
    """Prod SSH target comes from the environment only — never hardcoded."""
    target = os.environ.get("TOGI_PROD_SSH_TARGET")
    if not target:
        raise RuntimeError(
            "TOGI_PROD_SSH_TARGET is not set (e.g. user@host). "
            "Refusing to guess a production SSH target."
        )
    return target

# The only accounts whose data may be read (user-granted, 2026-08-08).
AUTHORIZED_ACCOUNTS = (
    "dev@togi.example",
    "support@togi.example",
    "jordan.hale@lumen-instruments.example",
    "maya.patel@lumen-instruments.example",
)

_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|truncate|drop|alter|create|grant|revoke|copy|vacuum|call|do)\b",
    re.IGNORECASE,
)


def assert_select_only(sql: str) -> None:
    stripped = sql.strip().rstrip(";").strip()
    if not re.match(r"^(select|with)\b", stripped, re.IGNORECASE):
        raise ValueError("Only SELECT/WITH statements are allowed against prod")
    if ";" in stripped:
        raise ValueError("Multi-statement SQL is not allowed against prod")
    if _FORBIDDEN.search(stripped):
        raise ValueError("Statement contains a write/DDL keyword — refused")


def run_select(sql: str, timeout: int = 600) -> List[dict]:
    """Run one SELECT on prod, return rows as dicts."""
    assert_select_only(sql)
    inner = sql.strip().rstrip(";")
    wrapped = f"SELECT row_to_json(t) FROM ({inner}) t;"

    cmd = [
        "ssh", "-o", "BatchMode=yes", _ssh_target(),
        (
            "docker exec -i -e PGOPTIONS='-c default_transaction_read_only=on' "
            f"{PROD_PG_CONTAINER} psql -U togi -d togi -At -v ON_ERROR_STOP=1 -f -"
        ),
    ]
    result = subprocess.run(
        cmd, input=wrapped.encode("utf-8"),
        capture_output=True, timeout=timeout,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"prod query failed (rc={result.returncode}): {result.stderr.decode('utf-8', 'replace')[:2000]}"
        )
    rows = []
    for line in result.stdout.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def accounts_sql_array(accounts=None) -> str:
    """Render the authorized-accounts filter as a SQL ARRAY literal.

    Any requested account outside AUTHORIZED_ACCOUNTS is a hard error — this
    is the scope guarantee, do not weaken it.
    """
    accounts = tuple(accounts) if accounts else AUTHORIZED_ACCOUNTS
    for account in accounts:
        if account not in AUTHORIZED_ACCOUNTS:
            raise ValueError(f"Account {account!r} is not authorized for harvest")
    quoted = ", ".join("'" + a.replace("'", "''") + "'" for a in accounts)
    return f"ARRAY[{quoted}]"
