#!/usr/bin/env bash
# Install the Togi backup systemd service + timer (SEC-3). Run as root on the droplet from any dir.
# Idempotent: re-running re-copies the units and re-enables the timer; never overwrites
# /etc/togi/backup.env, never starts a backup, prints no secrets.
#
#   apt-get install -y age s3cmd      # prerequisites (see PR for the full runbook)
#   sudo scripts/install-backup-timer.sh
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "run as root" >&2
    exit 1
fi

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
SRC="$REPO/scripts/systemd"
CONF_DIR=/etc/togi
ENV_FILE="$CONF_DIR/backup.env"

missing=0
for bin in age s3cmd curl docker systemctl; do
    command -v "$bin" >/dev/null 2>&1 || { echo "missing prerequisite: $bin" >&2; missing=1; }
done
[ "$missing" -eq 0 ] || exit 1

install -d -m 700 -o root -g root "$CONF_DIR"
if [ ! -f "$ENV_FILE" ]; then
    install -m 600 -o root -g root "$SRC/backup.env.example" "$ENV_FILE"
    echo "created $ENV_FILE from template: EDIT IT before the first run"
else
    chmod 600 "$ENV_FILE"
    echo "kept existing $ENV_FILE"
fi

sed "s|@REPO@|$REPO|g" "$SRC/togi-backup.service" > /etc/systemd/system/togi-backup.service
install -m 644 "$SRC/togi-backup.timer" /etc/systemd/system/togi-backup.timer
systemctl daemon-reload
systemctl enable --now togi-backup.timer

echo "installed. Next run:"
systemctl list-timers togi-backup.timer --no-pager
echo "run once now:   systemctl start togi-backup.service && journalctl -u togi-backup.service -n 30 --no-pager"
