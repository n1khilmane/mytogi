#!/bin/bash
# Read-only host audit. Prints no secret values.
# Usage from a workstation:
#   before SEC-7 (root SSH allowed):  ssh root@<droplet> 'bash -s' < host_audit.sh
#   after SEC-7 (PermitRootLogin no): ssh <admin>@<droplet> 'sudo bash -s' < host_audit.sh
s(){ echo; echo "=== $1 ==="; }
cd /opt/togi/togi 2>/dev/null

s OS; . /etc/os-release; echo "$PRETTY_NAME"; uname -r; uptime -p
s PENDING_UPDATES; apt list --upgradable 2>/dev/null | tail -n +2 | wc -l; apt list --upgradable 2>/dev/null | grep -ci security
s UNATTENDED; dpkg -l unattended-upgrades 2>/dev/null | tail -1 | awk '{print $1,$2,$3}'; cat /etc/apt/apt.conf.d/20auto-upgrades 2>/dev/null
s REBOOT_REQUIRED; ls /var/run/reboot-required 2>/dev/null || echo no
s SSHD; sshd -T 2>/dev/null | grep -Ei '^(permitrootlogin|passwordauthentication|pubkeyauthentication|kbdinteractiveauthentication|maxauthtries|x11forwarding|permitemptypasswords|allowusers|port) '
# Key type + fingerprint only; the key comment is often an email address.
s AUTHORIZED_KEYS; for f in /root/.ssh/authorized_keys /home/*/.ssh/authorized_keys; do [ -f "$f" ] && echo "$f" && ssh-keygen -lf "$f" 2>/dev/null | awk '{print "  " $1, $2, $NF}'; done
s OTHER_LOGIN_USERS; awk -F: '$7 !~ /(nologin|false|sync)$/ {print $1,$3,$7}' /etc/passwd
s SSH_FAILED_7D; journalctl -u ssh -u sshd --since "7 days ago" 2>/dev/null | grep -c "Failed password\|Invalid user"
s FAIL2BAN; systemctl is-active fail2ban 2>/dev/null; fail2ban-client status 2>/dev/null | head -3
s UFW; ufw status verbose 2>/dev/null
s DO_FIREWALL_HINT; curl -s --max-time 2 http://169.254.169.254/metadata/v1/tags 2>/dev/null; echo
s LISTENING; ss -tlnpH | awk '{print $4, $6}' | sed 's/users:((\("[^"]*"\).*/\1/' | sort -u
s DOCKER_PORTS; docker ps --format '{{.Names}}\t{{.Ports}}\t{{.Status}}'
s DOCKER_DAEMON; cat /etc/docker/daemon.json 2>/dev/null || echo "no daemon.json"; docker version --format '{{.Server.Version}}'
s CONTAINER_SECURITY
for c in $(docker ps --format '{{.Names}}'); do
  docker inspect -f '{{.Name}} user={{.Config.User}} priv={{.HostConfig.Privileged}} ro_root={{.HostConfig.ReadonlyRootfs}} capadd={{.HostConfig.CapAdd}} sock={{range .Mounts}}{{if eq .Source "/var/run/docker.sock"}}DOCKER_SOCK{{end}}{{end}} mem={{.HostConfig.Memory}} restart={{.HostConfig.RestartPolicy.Name}} log={{.HostConfig.LogConfig.Type}}' "$c"
done
s ENV_FILES; ls -la /opt/togi/togi/.env* /opt/togi/togi/backend/.env* 2>/dev/null
s ENV_KEY_NAMES; for f in /opt/togi/togi/.env.prod; do [ -f "$f" ] && grep -oE '^[A-Z_][A-Z0-9_]*=' "$f" | tr -d = | tr '\n' ' '; done; echo
s ENV_FLAGS_SAFE
f=/opt/togi/togi/.env.prod
for k in ENVIRONMENT ENV DEBUG ALLOW_LEGACY_TOKENS CORS_ORIGINS FRONTEND_URL ENABLE_DOCS LOG_LEVEL; do grep -E "^$k=" "$f" 2>/dev/null; done
for k in JWT_SECRET SECRET_KEY TOKEN_ENCRYPTION_KEY POSTGRES_PASSWORD REDIS_PASSWORD; do v=$(grep -E "^$k=" "$f" 2>/dev/null | cut -d= -f2-); echo "$k len=${#v}"; done
s REPO_STATE; git -C /opt/togi/togi rev-parse --abbrev-ref HEAD; git -C /opt/togi/togi status --porcelain | head -20; git -C /opt/togi/togi log -1 --format='%h %cd' --date=short
s REPO_PERMS; stat -c '%a %U %n' /opt/togi /opt/togi/togi /root/.ssh 2>/dev/null
s DISK; lsblk -o NAME,FSTYPE,SIZE,MOUNTPOINT | head; df -h / | tail -1
s CRON; crontab -l 2>/dev/null; ls /etc/cron.d /etc/cron.daily 2>/dev/null | tr '\n' ' '; echo
s BACKUP_HINTS; grep -rlsE 'pg_dump|pg_basebackup|restic|borg|s3cmd|rclone' /etc/cron* /var/spool/cron /opt/togi/togi/scripts 2>/dev/null; ls -la /opt/togi/backups /var/backups/*sql* 2>/dev/null | head; systemctl list-timers --no-pager 2>/dev/null | grep -iE 'backup|dump|certbot'
s DO_AGENT; systemctl is-active droplet-agent do-agent 2>/dev/null
s CERTS; certbot certificates 2>/dev/null | grep -E 'Certificate Name|Domains|Expiry'
s NGINX_TLS; docker exec togi-nginx nginx -T 2>/dev/null | grep -E '^\s*(server_name|listen|ssl_protocols|ssl_ciphers|ssl_prefer|add_header|server_tokens|client_max_body_size|location)' | sed 's/^\s*//' | sort | uniq -c | sort -rn | head -60
s REDIS
r=$(docker ps --format '{{.Names}}' | grep -i redis | head -1); echo "container=$r"
docker exec "$r" redis-cli CONFIG GET protected-mode 2>&1 | tr '\n' ' '; echo
docker exec "$r" redis-cli CONFIG GET bind 2>&1 | tr '\n' ' '; echo
docker exec "$r" redis-cli CONFIG GET requirepass 2>&1 | tail -1 | awk '{print "requirepass_len=" length($0)}'
docker exec "$r" redis-cli ACL WHOAMI 2>&1 | head -1
s LOG_PII_COUNTS_24H
for c in $(docker ps --format '{{.Names}}' | grep -E 'api|worker|agent'); do
  n=$(docker logs --since 24h "$c" 2>&1 | grep -cE '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[a-z]{2,}')
  t=$(docker logs --since 24h "$c" 2>&1 | grep -ciE 'ya29\.|refresh_token|Bearer ey')
  echo "$c email_lines=$n token_like_lines=$t"
done
s LOG_ROTATION; du -sh /var/lib/docker/containers 2>/dev/null; journalctl --disk-usage 2>/dev/null
