# TOGI Maintenance Guide

Ongoing maintenance, monitoring, and operational procedures for TOGI production deployment.

## Table of Contents

1. [Daily Operations](#daily-operations)
2. [Monitoring](#monitoring)
3. [Updates and Deployments](#updates-and-deployments)
4. [Database Management](#database-management)
5. [Log Management](#log-management)
6. [Performance Optimization](#performance-optimization)
7. [Troubleshooting](#troubleshooting)
8. [Security](#security)

---

## Daily Operations

### Quick Health Check

```bash
# SSH into droplet
ssh togi@your-droplet-ip

# Navigate to app directory
cd /opt/togi

# Check service status
docker compose -f docker-compose.prod.yml ps

# Quick health test
curl -s https://yourdomain.com/health | jq
```

Expected output:
```json
{
  "status": "healthy",
  "database": "connected",
  "redis": "connected",
  "timestamp": "2024-02-15T10:30:00Z"
}
```

### Monitor Resource Usage

```bash
# Real-time stats
docker stats --no-stream

# Memory usage
free -h

# Disk space
df -h

# CPU load
uptime
```

**Warning thresholds:**
- 🟡 Memory usage > 1.5GB (out of 2GB)
- 🔴 Memory usage > 1.8GB
- 🟡 Disk usage > 70%
- 🔴 Disk usage > 85%
- 🟡 CPU load > 1.5 (sustained)

### View Recent Logs

```bash
# All services (last 50 lines)
./scripts/logs.sh

# Specific service
./scripts/logs.sh api
./scripts/logs.sh celery-worker

# Follow logs in real-time
./scripts/logs.sh -f api

# Last 100 lines
./scripts/logs.sh -n 100 api
```

---

## Monitoring

### Set Up UptimeRobot (Free)

1. Go to [UptimeRobot](https://uptimerobot.com/)
2. Create account
3. Add monitor:
   - **Type:** HTTPS
   - **URL:** `https://yourdomain.com/health`
   - **Interval:** 5 minutes
   - **Alert Contacts:** Your email/SMS

4. Optional: Add status page for users

### Enable DigitalOcean Monitoring

Already enabled if you selected monitoring during droplet creation.

View metrics:
1. Go to DigitalOcean dashboard
2. Click on your droplet
3. View **Graphs** tab

Monitor:
- CPU usage
- Memory usage
- Disk I/O
- Network traffic

### Log Monitoring

Check for errors daily:

```bash
# Check for ERROR/CRITICAL in last 24 hours
./scripts/logs.sh -n 1000 | grep -i "error\|critical"

# API errors
./scripts/logs.sh -n 500 api | grep -i "error"

# Celery errors
./scripts/logs.sh -n 500 celery-worker | grep -i "error"
```

### Performance Metrics

Monitor key metrics:

```bash
# Database connections
docker compose -f docker-compose.prod.yml exec postgres \
  psql -U togi -d togi -c "SELECT count(*) FROM pg_stat_activity;"

# Redis memory usage
docker compose -f docker-compose.prod.yml exec redis \
  redis-cli info memory | grep used_memory_human

# Celery queue length
docker compose -f docker-compose.prod.yml exec redis \
  redis-cli llen celery

# Database size
docker compose -f docker-compose.prod.yml exec postgres \
  psql -U togi -d togi -c "SELECT pg_size_pretty(pg_database_size('togi'));"
```

---

## Updates and Deployments

### Deploy New Code

When you push updates to your repository:

```bash
# SSH into server
ssh togi@your-droplet-ip
cd /opt/togi

# Pull latest code
git pull origin main

# Rebuild and deploy
./scripts/build.sh
./scripts/deploy.sh
```

The deploy script will:
1. Run database migrations
2. Perform rolling restart (minimal downtime)
3. Verify health checks
4. Show deployment summary

### Rollback to Previous Version

If deployment fails:

```bash
# Find previous commit
git log --oneline -n 5

# Rollback to specific commit
git checkout <commit-hash>

# Rebuild and deploy
./scripts/build.sh
./scripts/deploy.sh

# Return to main branch after fixing issue
git checkout main
```

### Update Docker Images

Update base images for security patches:

```bash
# Pull latest images
docker compose -f docker-compose.prod.yml pull

# Rebuild with new base images
./scripts/build.sh

# Deploy
./scripts/deploy.sh
```

---

## Database Management

### Create Backup

```bash
# Manual backup
./scripts/backup.sh
```

Backups are stored in `./backups/` directory with timestamps.

### Restore from Backup

```bash
# List available backups
ls -lh backups/

# Restore specific backup
gunzip -c backups/togi_backup_YYYYMMDD_HHMMSS.sql.gz | \
  docker compose -f docker-compose.prod.yml exec -T postgres \
  psql -U togi togi
```

⚠️ **Warning:** This will overwrite current data!

### Set Up Automated Backups

```bash
# Edit crontab
crontab -e

# Add daily backup at 2 AM
0 2 * * * cd /opt/togi && ./scripts/backup.sh >> /var/log/togi-backup.log 2>&1
```

### Database Maintenance

Run monthly:

```bash
# Vacuum and analyze database
docker compose -f docker-compose.prod.yml exec postgres \
  psql -U togi -d togi -c "VACUUM ANALYZE;"

# Reindex
docker compose -f docker-compose.prod.yml exec postgres \
  psql -U togi -d togi -c "REINDEX DATABASE togi;"
```

### View Database Stats

```bash
# Table sizes
docker compose -f docker-compose.prod.yml exec postgres \
  psql -U togi -d togi -c "
    SELECT
      schemaname,
      tablename,
      pg_size_pretty(pg_total_relation_size(schemaname||'.'||tablename)) AS size
    FROM pg_tables
    WHERE schemaname = 'public'
    ORDER BY pg_total_relation_size(schemaname||'.'||tablename) DESC;
  "

# Row counts
docker compose -f docker-compose.prod.yml exec postgres \
  psql -U togi -d togi -c "
    SELECT
      schemaname,
      tablename,
      n_tup_ins AS inserts,
      n_tup_upd AS updates,
      n_tup_del AS deletes
    FROM pg_stat_user_tables
    WHERE schemaname = 'public';
  "
```

---

## Log Management

### View Logs

```bash
# Recent logs
./scripts/logs.sh

# Specific service
./scripts/logs.sh nginx
./scripts/logs.sh api
./scripts/logs.sh celery-worker
./scripts/logs.sh celery-beat
./scripts/logs.sh postgres
./scripts/logs.sh redis

# Follow logs (Ctrl+C to exit)
./scripts/logs.sh -f

# Last 200 lines
./scripts/logs.sh -n 200
```

### Log Rotation

Docker automatically rotates logs based on `docker-compose.prod.yml`:

```yaml
logging:
  driver: json-file
  options:
    max-size: "10m"  # Max size per log file
    max-file: "3"    # Keep 3 rotated files
```

Total log space per service: ~30MB

### Check Log Disk Usage

```bash
# Docker logs location
du -sh /var/lib/docker/containers/*/*-json.log

# Clean up old logs
docker system prune -f
```

---

## Performance Optimization

### Optimize Database

If queries are slow:

```bash
# Check slow queries
docker compose -f docker-compose.prod.yml exec postgres \
  psql -U togi -d togi -c "
    SELECT query, mean_exec_time, calls
    FROM pg_stat_statements
    ORDER BY mean_exec_time DESC
    LIMIT 10;
  "

# Add indexes (example)
docker compose -f docker-compose.prod.yml exec postgres \
  psql -U togi -d togi -c "
    CREATE INDEX IF NOT EXISTS idx_tasks_user_id ON tasks(user_id);
    CREATE INDEX IF NOT EXISTS idx_tasks_priority ON tasks(priority);
  "
```

### Optimize Redis Memory

If Redis memory grows:

```bash
# Check memory usage
docker compose -f docker-compose.prod.yml exec redis redis-cli info memory

# Clear cache (if safe)
docker compose -f docker-compose.prod.yml exec redis redis-cli FLUSHDB

# Restart with memory limit
docker compose -f docker-compose.prod.yml restart redis
```

### Reduce Celery Concurrency

If memory usage is high:

Edit `docker-compose.prod.yml`:

```yaml
celery-worker:
  command: celery -A app.jobs.celery_app worker --loglevel=info -Q celery,scan --concurrency=1
```

Then:

```bash
./scripts/deploy.sh
```

---

## Troubleshooting

### Container Crashes

```bash
# Check which containers are down
docker compose -f docker-compose.prod.yml ps

# View logs of crashed container
./scripts/logs.sh [service-name]

# Restart specific service
docker compose -f docker-compose.prod.yml restart [service-name]

# Restart all services
docker compose -f docker-compose.prod.yml restart
```

### High Memory Usage

```bash
# Identify memory hog
docker stats --no-stream

# Restart heavy container
docker compose -f docker-compose.prod.yml restart [service-name]

# Check for memory leaks in logs
./scripts/logs.sh -n 500 | grep -i "memory\|oom"
```

### Disk Space Full

```bash
# Check disk usage
df -h

# Clean Docker cache
docker system prune -a --volumes

# Remove old backups
rm backups/togi_backup_*.sql.gz

# Clean apt cache
sudo apt clean
```

### Database Connection Issues

```bash
# Check PostgreSQL is running
docker compose -f docker-compose.prod.yml ps postgres

# Check PostgreSQL logs
./scripts/logs.sh postgres

# Restart PostgreSQL
docker compose -f docker-compose.prod.yml restart postgres

# Test connection
docker compose -f docker-compose.prod.yml exec postgres \
  psql -U togi -d togi -c "SELECT 1;"
```

### SSL Certificate Expiry

Certificates auto-renew, but if there's an issue:

```bash
# Check expiry
sudo certbot certificates

# Force renewal
sudo certbot renew --force-renewal

# Restart nginx
docker compose -f docker-compose.prod.yml restart nginx
```

---

## Security

### Update System Packages

Monthly:

```bash
sudo apt update
sudo apt upgrade -y
sudo reboot  # If kernel updated
```

### Review Access Logs

```bash
# Nginx access logs
docker compose -f docker-compose.prod.yml exec nginx \
  tail -100 /var/log/nginx/access.log

# Look for suspicious patterns
docker compose -f docker-compose.prod.yml exec nginx \
  grep -E "404|401|403" /var/log/nginx/access.log | tail -50
```

### Rotate Secrets

Annually or if compromised:

```bash
# Generate new JWT secret
openssl rand -hex 32

# Update .env.prod
nano .env.prod

# Update JWT_SECRET value

# Restart API
docker compose -f docker-compose.prod.yml restart api
```

⚠️ **Note:** This will invalidate all existing user sessions.

### Check for Security Updates

```bash
# Check for Ubuntu security updates
sudo apt list --upgradable | grep -i security

# Check Docker image updates
docker compose -f docker-compose.prod.yml pull
```

---

## Routine Maintenance Schedule

### Daily
- [ ] Check UptimeRobot status
- [ ] Review error logs (if alerts received)

### Weekly
- [ ] Check resource usage (memory, CPU, disk)
- [ ] Review application logs for errors
- [ ] Verify backups are running

### Monthly
- [ ] Update system packages
- [ ] Run database vacuum/analyze
- [ ] Review and clean old logs
- [ ] Check SSL certificate status
- [ ] Review security advisories

### Quarterly
- [ ] Load test application
- [ ] Review and optimize database indexes
- [ ] Audit user accounts
- [ ] Review backup retention policy

---

## Emergency Contacts

**In case of emergency:**

1. Check #troubleshooting section above
2. Review logs: `./scripts/logs.sh -f`
3. Check DigitalOcean status page
4. Review recent deployments (rollback if needed)

**Useful Commands Cheat Sheet:**

```bash
# Quick status
docker compose -f docker-compose.prod.yml ps

# Restart everything
docker compose -f docker-compose.prod.yml restart

# View logs
./scripts/logs.sh -f

# Check resources
docker stats --no-stream

# Health check
curl https://yourdomain.com/health
```

---

For scaling beyond current capacity, see [SCALING.md](./SCALING.md).
