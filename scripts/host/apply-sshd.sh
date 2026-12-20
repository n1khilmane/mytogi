#!/usr/bin/env bash
# Install the SEC-7 sshd drop-in. Run as root on the droplet, from /opt/togi/togi.
#   scripts/host/apply-sshd.sh prohibit-password
#   scripts/host/apply-sshd.sh no --admin <sudo-user>     # only after the deploy user works
#
# `no` is the lockout-risk step: it refuses unless <sudo-user> exists, is in the sudo
# group, has a non-empty authorized_keys, and is not root. Keep an already-open root
# session AND test a fresh login as <sudo-user> before closing anything.
set -euo pipefail

MODE="${1:-}"; shift || true
ADMIN=""
while [ $# -gt 0 ]; do
  case "$1" in
    --admin) ADMIN="${2:-}"; shift 2 ;;
    *) echo "unknown arg: $1" >&2; exit 2 ;;
  esac
done
case "$MODE" in prohibit-password|no) ;; *) echo "usage: $0 prohibit-password|no [--admin USER]" >&2; exit 2 ;; esac
[ "$(id -u)" -eq 0 ] || { echo "run as root" >&2; exit 1; }

if [ "$MODE" = "no" ]; then
  [ -n "$ADMIN" ] && [ "$ADMIN" != "root" ] || { echo "'no' requires --admin <non-root sudo user>" >&2; exit 1; }
  id "$ADMIN" >/dev/null 2>&1 || { echo "user $ADMIN does not exist" >&2; exit 1; }
  id -nG "$ADMIN" | tr ' ' '\n' | grep -qx sudo || { echo "$ADMIN is not in the sudo group" >&2; exit 1; }
  HOME_DIR="$(getent passwd "$ADMIN" | cut -d: -f6)"
  [ -s "$HOME_DIR/.ssh/authorized_keys" ] || { echo "$HOME_DIR/.ssh/authorized_keys missing or empty" >&2; exit 1; }
  echo "Confirm you logged in as $ADMIN over SSH in a SEPARATE terminal and sudo works there."
  read -r -p "Type YES to set PermitRootLogin no: " ANS
  [ "$ANS" = "YES" ] || { echo "aborted" >&2; exit 1; }
fi

SRC="$(cd "$(dirname "$0")" && pwd)/sshd-hardening.conf"
DST=/etc/ssh/sshd_config.d/10-togi-hardening.conf
mkdir -p /etc/ssh/sshd_config.d
grep -Eq '^\s*Include\s+/etc/ssh/sshd_config.d/' /etc/ssh/sshd_config \
  || { echo "/etc/ssh/sshd_config has no Include for sshd_config.d; add it first" >&2; exit 1; }

[ -f "$DST" ] && cp -a "$DST" "$DST.bak"
sed "s/@PERMIT_ROOT_LOGIN@/$MODE/" "$SRC" > "$DST"
chmod 644 "$DST"

if ! sshd -t; then
  echo "sshd -t failed; reverting" >&2
  if [ -f "$DST.bak" ]; then mv "$DST.bak" "$DST"; else rm -f "$DST"; fi
  exit 1
fi
systemctl reload ssh 2>/dev/null || systemctl reload sshd
echo "Effective settings:"
sshd -T | grep -Ei '^(permitrootlogin|x11forwarding|maxauthtries) '
