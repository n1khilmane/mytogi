# TOGI Production Deployment Guide

Complete guide for deploying TOGI to a DigitalOcean Droplet for MVP testing.

## Table of Contents

1. [Overview](#overview)
2. [Prerequisites](#prerequisites)
3. [Droplet Creation](#droplet-creation)
4. [Initial Server Setup](#initial-server-setup)
5. [Application Deployment](#application-deployment)
6. [DNS Configuration](#dns-configuration)
7. [SSL Certificate Setup](#ssl-certificate-setup)
8. [Post-Deployment Verification](#post-deployment-verification)
9. [Troubleshooting](#troubleshooting)

---

## Overview

This deployment uses a **single DigitalOcean Droplet** running Docker Compose to host:

- Nginx (reverse proxy + SSL termination)
- FastAPI backend (API + Socket.IO)
- Celery worker (background jobs)
- Celery beat (scheduler)
- PostgreSQL (database)
- Redis (cache + message broker)

**Monthly Cost:** $12-13 (2GB Droplet + domain)

**Capacity:** 10-50 concurrent users comfortably

---

## Prerequisites

Before starting, ensure you have:

- [ ] DigitalOcean account
- [ ] Domain name (e.g., from Namecheap, Google Domains)
- [ ] SSH key pair generated (`ssh-keygen -t ed25519`)
- [ ] Google OAuth credentials ([Get from Google Cloud Console](https://console.cloud.google.com/apis/credentials))
- [ ] Gemini API key ([Get from AI Studio](https://aistudio.google.com/app/apikey))
- [ ] Git repository access

---

## Droplet Creation

### Step 1: Create Droplet

1. Log in to [DigitalOcean](https://cloud.digitalocean.com/)
2. Click **Create** → **Droplets**
3. Configure:
   - **Image:** Ubuntu 22.04 LTS x64
   - **Plan:** Basic
   - **CPU Options:** Regular with SSD
   - **Size:** $12/month (2GB RAM / 1 CPU / 50GB SSD)
   - **Datacenter:** Choose closest to your users
   - **Authentication:** SSH Key (add your public key)
   - **Hostname:** `togi-production`
   - **Enable:** Monitoring (free)
4. Click **Create Droplet**

### Step 2: Note Your IP Address

Save the droplet's public IP address. You'll need it for:
- SSH access
- DNS configuration

**Example:** `203.0.113.42`

---

## Initial Server Setup

### Step 1: Connect via SSH

```bash
ssh root@YOUR_DROPLET_IP
```

### Step 2: Update System Packages

```bash
apt update && apt upgrade -y
```

### Step 3: Create Non-Root User

```bash
# Create user
adduser togi

# Add to sudo group
usermod -aG sudo togi

# Switch to new user
su - togi
```

### Step 4: Configure Firewall

```bash
# Allow SSH
sudo ufw allow OpenSSH

# Allow HTTP and HTTPS
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp

# Enable firewall
sudo ufw enable

# Verify status
sudo ufw status
```

Expected output:
```
Status: active

To                         Action      From
--                         ------      ----
OpenSSH                    ALLOW       Anywhere
80/tcp                     ALLOW       Anywhere
443/tcp                    ALLOW       Anywhere
```

### Step 5: Install Docker

```bash
# Download Docker installation script
curl -fsSL https://get.docker.com -o get-docker.sh

# Run installation
sudo sh get-docker.sh

# Add current user to docker group
sudo usermod -aG docker $USER

# Apply group changes (or logout and login)
newgrp docker

# Verify installation
docker --version
```

### Step 6: Install Docker Compose Plugin

```bash
sudo apt install docker-compose-plugin -y

# Verify installation
docker compose version
```

Expected: `Docker Compose version v2.x.x`

---

## Application Deployment

### Step 1: Clone Repository

```bash
# Create application directory
sudo mkdir -p /opt/togi
sudo chown togi:togi /opt/togi

# Clone repository
cd /opt/togi
git clone YOUR_REPOSITORY_URL .
```

### Step 2: Configure Environment Variables

```bash
# Copy template
cp .env.prod.example .env.prod

# Edit configuration
nano .env.prod
```

**Required changes:**

1. **Generate JWT Secret:**
   ```bash
   openssl rand -hex 32
   ```
   Copy the output to `JWT_SECRET=`

2. **Generate PostgreSQL Password:**
   ```bash
   openssl rand -base64 32
   ```
   Update both `POSTGRES_PASSWORD=` and in `DATABASE_URL=`

3. **Update Domain:**
   ```
   FRONTEND_URL=https://yourdomain.com
   GOOGLE_REDIRECT_URI=https://yourdomain.com/api/auth/google/callback
   ```

4. **Add Google OAuth Credentials:**
   - Go to [Google Cloud Console](https://console.cloud.google.com/apis/credentials)
   - Create OAuth 2.0 Client ID (Web application)
   - Add authorized redirect URI: `https://yourdomain.com/api/auth/google/callback`
   - Copy Client ID and Secret to `.env.prod`

5. **Add Gemini API Key:**
   - Get from [AI Studio](https://aistudio.google.com/app/apikey)
   - Add to `GEMINI_API_KEY=`

**Save and exit:** `Ctrl+X`, `Y`, `Enter`

### Step 3: Verify Configuration

```bash
# Check for placeholder values
grep "CHANGE_THIS" .env.prod
grep "GENERATE_SECURE" .env.prod

# Should return empty (no matches)
```

### Step 4: Build Application

```bash
# Make scripts executable
chmod +x scripts/*.sh

# Build backend Docker images
./scripts/build.sh
```

This builds the backend images and tags them with the git commit hash.

The frontend is **not** built on the droplet. `.github/workflows/frontend-ci.yml` builds `dist/`
on every push to `dev` and rsyncs it to `/opt/togi/togi/dist/`, which the nginx container
bind-mounts. Repo secrets: `DROPLET_HOST`, `DROPLET_SSH_KEY` (private key whose public half is in
the droplet's `/root/.ssh/authorized_keys`). First deploy: *Actions → Frontend CI → Run workflow* on `dev`.

**Expected:** All builds should complete with `✓` symbols

---

## DNS Configuration

Before setting up SSL, configure your domain's DNS:

### Step 1: Add DNS Records

In your domain registrar (Namecheap, Google Domains, etc.):

The root domain (`togi.example`, `www`) belongs to the Framer marketing site. The app lives on a
subdomain:

**A Record:**
- **Type:** A
- **Host:** `app`
- **Value:** `YOUR_DROPLET_IP`
- **TTL:** 300 (5 minutes)

### Step 2: Verify DNS Propagation

```bash
# Test from server
dig app.togi.example +short

# Should return your droplet IP
```

**Note:** DNS propagation can take 5-60 minutes. Wait until the correct IP is returned before proceeding.

---

## SSL Certificate Setup

### Step 1: Check Nginx Configuration

`nginx/conf.d/togi.conf` hardcodes `server_name app.togi.example` and the certificate paths under
`/etc/letsencrypt/live/app.togi.example/`. Change both if the host ever changes.

Certificates use the **webroot** challenge: nginx serves `/.well-known/acme-challenge/` from
`/var/www/certbot` (bind-mounted in `docker-compose.prod.yml`), so renewals never stop nginx.
For the very first certificate nginx cannot start (cert file missing), so issue it once standalone:

```bash
docker compose -f docker-compose.prod.yml stop nginx
certbot certonly --standalone -d app.togi.example --email admin@togi.example --agree-tos -n
docker compose -f docker-compose.prod.yml up -d nginx
```

### Step 2: Run SSL Setup Script

```bash
./scripts/setup-ssl.sh app.togi.example admin@togi.example
```

This script will:
1. Install certbot
2. Obtain Let's Encrypt certificate
3. Reload nginx
4. Set up auto-renewal cron job

**Expected output:** `✓ SSL certificate obtained successfully`

### Step 3: Verify SSL Certificate

```bash
# Check certificate details
sudo certbot certificates

# Test auto-renewal (dry run)
sudo certbot renew --dry-run
```

---

## Post-Deployment Verification

### Step 1: Deploy Application

```bash
./scripts/deploy.sh
```

This will:
1. Verify environment configuration
2. Run database migrations
3. Start all Docker containers
4. Wait for health checks
5. Display deployment summary

### Step 2: Check Service Status

```bash
docker compose -f docker-compose.prod.yml ps
```

Expected: All 6 services should be **Up** with **(healthy)** status:
- nginx
- api
- celery-worker
- celery-beat
- postgres
- redis

### Step 3: Check Logs

```bash
# View all logs
./scripts/logs.sh

# Follow API logs
./scripts/logs.sh -f api

# Press Ctrl+C to stop following
```

Look for:
- ✅ No ERROR or CRITICAL messages
- ✅ "Application startup complete"
- ✅ "Connected to database"
- ✅ "Connected to Redis"

### Step 4: Test Health Endpoint

```bash
# Test directly
curl https://yourdomain.com/health

# Expected response:
# {"status":"healthy","database":"connected","redis":"connected","timestamp":"..."}
```

### Step 5: Test in Browser

1. Open: `https://yourdomain.com`
2. Should see TOGI login page with no SSL warnings
3. Click **Sign in with Google**
4. Complete OAuth flow
5. Should redirect to dashboard

### Step 6: Test Background Jobs

```bash
# Watch celery worker logs
./scripts/logs.sh -f celery-worker
```

Wait for scheduled jobs to run:
- Email scan (every 5 minutes)
- Meeting scan (every 15 minutes)

Look for:
- ✅ "Task scan-emails-all-users succeeded"
- ✅ "Task scan-meetings-all-users succeeded"

### Step 7: Monitor Resource Usage

```bash
# Real-time resource monitoring
docker stats
```

Verify:
- ✅ Total memory usage < 1.8GB
- ✅ CPU usage reasonable (< 50% when idle)

Press `Ctrl+C` to exit.

---

## Troubleshooting

### SSL Certificate Issues

**Problem:** Certificate generation fails

**Solutions:**
1. Verify DNS points to droplet: `dig app.togi.example +short`
2. Ensure port 80 is open: `sudo ufw status`
3. Check nginx is stopped: `docker compose -f docker-compose.prod.yml stop nginx`
4. Try again after DNS propagation (wait 10-30 minutes)

### Container Health Check Failures

**Problem:** Containers stuck in "starting" state

**Solutions:**
1. Check logs: `./scripts/logs.sh [service-name]`
2. Verify environment variables: `cat .env.prod | grep -v PASSWORD`
3. Check database connection:
   ```bash
   docker compose -f docker-compose.prod.yml exec postgres psql -U togi -d togi -c "SELECT 1;"
   ```

### OAuth Redirect Error

**Problem:** "Redirect URI mismatch" error

**Solutions:**
1. Verify `GOOGLE_REDIRECT_URI` in `.env.prod` matches Google Cloud Console
2. Ensure it's `https://` not `http://`
3. No trailing slash in URI
4. Restart API: `docker compose -f docker-compose.prod.yml restart api`

### Background Jobs Not Running

**Problem:** Celery tasks not executing

**Solutions:**
1. Check celery-beat is running: `docker compose -f docker-compose.prod.yml ps celery-beat`
2. Check Redis connection:
   ```bash
   docker compose -f docker-compose.prod.yml exec redis redis-cli ping
   ```
3. Review worker logs: `./scripts/logs.sh celery-worker`

### Out of Memory

**Problem:** Containers being killed

**Solutions:**
1. Check memory usage: `free -h`
2. Reduce worker concurrency in `docker-compose.prod.yml`:
   ```yaml
   celery-worker:
     command: celery -A app.jobs.celery_app worker --loglevel=info -Q celery,scan --concurrency=1
   ```
3. Restart: `./scripts/deploy.sh`

### Database Migration Errors

**Problem:** Migration fails during deployment

**Solutions:**
1. Check PostgreSQL logs: `./scripts/logs.sh postgres`
2. Run migration manually:
   ```bash
   docker compose -f docker-compose.prod.yml run --rm api alembic upgrade head
   ```
3. If needed, rollback one revision:
   ```bash
   docker compose -f docker-compose.prod.yml run --rm api alembic downgrade -1
   ```

---

## Security Hardening (Optional)

### Fail2Ban for SSH Protection

```bash
sudo apt install fail2ban -y
sudo systemctl enable fail2ban
sudo systemctl start fail2ban
```

### Automatic Security Updates

```bash
sudo apt install unattended-upgrades -y
sudo dpkg-reconfigure -plow unattended-upgrades
```

### Regular Backups

Set up daily backups:

```bash
# Create backup script cron job
crontab -e

# Add line (daily backup at 2 AM):
0 2 * * * cd /opt/togi && ./scripts/backup.sh
```

---

## Next Steps

After successful deployment:

1. ✅ Set up monitoring ([UptimeRobot](https://uptimerobot.com/) - free)
2. ✅ Configure backup retention policy
3. ✅ Test all user flows (login, task creation, email scanning)
4. ✅ Monitor logs for first 24-48 hours
5. ✅ Review resource usage trends

**Congratulations!** TOGI is now running in production. 🎉

See [MAINTENANCE.md](./MAINTENANCE.md) for ongoing operations.
