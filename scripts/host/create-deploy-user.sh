#!/usr/bin/env bash
# Create the CI deploy user (SEC-7). Run as root on the droplet.
#   scripts/host/create-deploy-user.sh /path/to/ci_deploy_key.pub [username]
#
# The user has no password, no sudo, no docker group. Its authorized_keys entry
# forces `rrsync -wo /opt/togi/togi/dist`: the key can only rsync INTO dist/,
# nothing else (no shell, no other paths, no port forwarding, no reads).
# Idempotent: re-running replaces the key.
set -euo pipefail

PUBKEY_FILE="${1:-}"
USER_NAME="${2:-deploy}"
DIST=/opt/togi/togi/dist

[ "$(id -u)" -eq 0 ] || { echo "run as root" >&2; exit 1; }
[ -s "$PUBKEY_FILE" ] || { echo "usage: $0 <public-key-file> [username]" >&2; exit 2; }
[ "$(wc -l < "$PUBKEY_FILE")" -le 1 ] || { echo "key file must hold exactly one key" >&2; exit 2; }
grep -Eq '^(ssh-ed25519|ssh-rsa|ecdsa-sha2-[a-z0-9]+) ' "$PUBKEY_FILE" || { echo "not a public key" >&2; exit 2; }

# rrsync ships with rsync: /usr/bin/rrsync (rsync >= 3.2.4) or gzipped under docs.
RRSYNC="$(command -v rrsync || true)"
if [ -z "$RRSYNC" ] && [ -f /usr/share/doc/rsync/scripts/rrsync.gz ]; then
  zcat /usr/share/doc/rsync/scripts/rrsync.gz > /usr/local/bin/rrsync
  chmod 755 /usr/local/bin/rrsync
  RRSYNC=/usr/local/bin/rrsync
fi
[ -n "$RRSYNC" ] || { echo "rrsync not found; apt-get install -y rsync" >&2; exit 1; }

id "$USER_NAME" >/dev/null 2>&1 || adduser --disabled-password --gecos "CI deploy (rsync into dist only)" "$USER_NAME"
passwd -l "$USER_NAME" >/dev/null 2>&1 || true
# Never privileged: drop from groups it could have been added to.
for g in sudo docker; do gpasswd -d "$USER_NAME" "$g" >/dev/null 2>&1 || true; done

HOME_DIR="$(getent passwd "$USER_NAME" | cut -d: -f6)"
install -d -m 700 -o "$USER_NAME" -g "$USER_NAME" "$HOME_DIR/.ssh"
{
  printf 'restrict,command="%s -wo %s" ' "$RRSYNC" "$DIST"
  cat "$PUBKEY_FILE"
} > "$HOME_DIR/.ssh/authorized_keys"
chown "$USER_NAME:$USER_NAME" "$HOME_DIR/.ssh/authorized_keys"
chmod 600 "$HOME_DIR/.ssh/authorized_keys"

# Write access to dist only. Files stay world-readable so the nginx container can serve them.
install -d -m 755 "$DIST"
chown -R "$USER_NAME:$USER_NAME" "$DIST"
chmod -R u+rwX,go+rX "$DIST"

echo "Created $USER_NAME. authorized_keys entry:"
sed -E 's/(ssh-[a-z0-9]+|ecdsa-[a-z0-9-]+) [A-Za-z0-9+\/=]+/\1 <key>/' "$HOME_DIR/.ssh/authorized_keys"
