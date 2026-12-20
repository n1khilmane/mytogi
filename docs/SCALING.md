# TOGI Scaling Guide

> **Aug 2026:** partly stale. The scan interval is `EMAIL_SCAN_INTERVAL_SECONDS=30`
> (not 5 min), and the single-droplet ceiling is analysed in detail in
> `rollout-plans/04-api-scaling.md` with interactive diagrams in
> `architecture/scaling/`. Use those for the 100-user plan; this file remains the
> App Platform migration reference.

Migration path from single-droplet deployment to DigitalOcean App Platform for horizontal scaling.

## Table of Contents

1. [When to Scale](#when-to-scale)
2. [Scaling Options](#scaling-options)
3. [Migration to App Platform](#migration-to-app-platform)
4. [Cost Comparison](#cost-comparison)
5. [Performance Improvements](#performance-improvements)
6. [Rollback Plan](#rollback-plan)

---

## When to Scale

### Key Indicators

Migrate from single-droplet to App Platform when you observe:

**Traffic Metrics:**
- ✅ **50+ concurrent users** consistently
- ✅ **100+ daily active users**
- ✅ **1000+ API requests per minute**

**Resource Metrics:**
- 🔴 **CPU usage > 70%** sustained for hours
- 🔴 **Memory usage > 1.5GB** (out of 2GB) consistently
- 🔴 **Response time > 500ms** for API calls
- 🔴 **Celery queue length > 100** tasks

**Business Metrics:**
- ✅ **Revenue justifies higher costs** ($59/month minimum)
- ✅ **User complaints about slowness**
- ✅ **Need for zero-downtime deployments**
- ✅ **Need for automatic scaling**

### Check Current Metrics

```bash
# CPU and memory usage
docker stats --no-stream

# API response time
curl -w "@curl-format.txt" -o /dev/null -s https://yourdomain.com/api/health

# Celery queue length
docker compose -f docker-compose.prod.yml exec redis redis-cli llen celery

# Active connections
docker compose -f docker-compose.prod.yml exec postgres \
  psql -U togi -d togi -c "SELECT count(*) FROM pg_stat_activity WHERE state = 'active';"
```

### Cost-Benefit Analysis

**Stay on Droplet if:**
- < 50 daily active users
- Revenue < $500/month
- Performance is acceptable
- You're comfortable with manual operations

**Migrate to App Platform if:**
- 50+ daily active users
- Revenue > $500/month
- Need better reliability
- Want automated scaling and deployments

---

## Scaling Options

### Option 1: Vertical Scaling (Quick Fix)

**Upgrade droplet to 4GB RAM ($24/month):**

```bash
# On DigitalOcean dashboard:
# 1. Power off droplet
# 2. Resize to 4GB plan
# 3. Power on droplet

# After resize, verify:
free -h
```

**Pros:**
- Quick (5 minutes)
- No code changes
- Cheap ($12/month increase)

**Cons:**
- Single point of failure
- Limited headroom
- Downtime during resize

**Good for:** Temporary capacity increase while planning migration

### Option 2: Horizontal Scaling (Recommended)

**Migrate to DigitalOcean App Platform:**

**Pros:**
- Auto-scaling
- Zero-downtime deployments
- Managed infrastructure
- High availability
- Better monitoring

**Cons:**
- Higher cost ($59-140/month)
- More complex setup
- Different deployment workflow

**Good for:** Long-term scalability and reliability

### Option 3: Hybrid Approach

**Keep droplet, add managed database:**

```bash
# Move PostgreSQL to managed database ($15/month)
# Keep everything else on droplet
```

**Pros:**
- Moderate cost increase
- Database reliability
- Automated backups
- Easy database scaling

**Cons:**
- Still limited by droplet CPU
- Partial solution

**Good for:** Database-heavy workloads

---

## Migration to App Platform

### Pre-Migration Checklist

- [ ] Verify user count justifies migration
- [ ] Create DigitalOcean Managed Database
- [ ] Create DigitalOcean Managed Redis (optional)
- [ ] Back up current database
- [ ] Test migration in staging environment
- [ ] Notify users of maintenance window (if needed)
- [ ] Update DNS TTL to 300 (5 minutes)

### Step 1: Create Managed Database

1. **Go to DigitalOcean Dashboard → Databases**
2. Click **Create Database**
3. Configure:
   - **Engine:** PostgreSQL 14
   - **Plan:** Basic ($15/month - 1GB RAM)
   - **Datacenter:** Same as droplet
   - **Database name:** `togi`
   - **Trusted sources:** Add App Platform (after creating app)

4. **Wait for provisioning** (5-10 minutes)

5. **Note connection details:**
   - Host
   - Port
   - Username
   - Password
   - Database name
   - Connection string

### Step 2: Migrate Data

```bash
# On current droplet:

# 1. Create backup
./scripts/backup.sh

# 2. Download backup locally
scp togi@your-droplet:/opt/togi/backups/togi_backup_*.sql.gz ./

# 3. Restore to managed database
gunzip -c togi_backup_*.sql.gz | \
  psql "postgresql://username:password@managed-db-host:25060/togi?sslmode=require"

# 4. Verify data migrated
psql "postgresql://username:password@managed-db-host:25060/togi?sslmode=require" -c "\dt"
```

### Step 3: Create App Platform App

1. **Go to DigitalOcean Dashboard → Apps**
2. Click **Create App**
3. **Source:** GitHub repository
4. **Select repository** and branch (`main`)
5. **Auto-deploy:** Enable
6. Click **Next**

### Step 4: Configure App Components

#### Component 1: Web Service (API)

- **Name:** `api`
- **Source Directory:** `/backend`
- **Dockerfile Path:** `/backend/Dockerfile`
- **HTTP Port:** `3001`
- **HTTP Routes:** `/api`, `/socket.io`, `/health`
- **Instance Size:** Basic ($12/month - 1GB RAM)
- **Instance Count:** 2 (for high availability)

**Environment Variables:**

```bash
ENVIRONMENT=production
PORT=3001
FRONTEND_URL=https://your-app.ondigitalocean.app

# Database (from managed database)
DATABASE_URL=${db.DATABASE_URL}

# Redis (use managed Redis or App Platform Redis)
REDIS_URL=${redis.DATABASE_URL}

# Secrets
JWT_SECRET=your-jwt-secret
GOOGLE_CLIENT_ID=your-client-id
GOOGLE_CLIENT_SECRET=your-client-secret
GOOGLE_REDIRECT_URI=https://your-app.ondigitalocean.app/api/auth/google/callback
GEMINI_API_KEY=your-gemini-key

# Job intervals
EMAIL_SCAN_INTERVAL_MINUTES=5
MEETING_SCAN_INTERVAL_MINUTES=15
FOLLOWUP_CHECK_INTERVAL_MINUTES=60

LOG_LEVEL=INFO
```

#### Component 2: Worker (Celery Worker)

- **Name:** `celery-worker`
- **Type:** Worker
- **Source Directory:** `/backend`
- **Dockerfile Path:** `/backend/Dockerfile`
- **Run Command:** `celery -A app.jobs.celery_app worker --loglevel=info -Q celery,scan --concurrency=2`
- **Instance Size:** Basic ($12/month - 1GB RAM)
- **Instance Count:** 1

**Environment Variables:** Same as API (reference API's environment)

#### Component 3: Background (Celery Beat)

- **Name:** `celery-beat`
- **Type:** Worker
- **Source Directory:** `/backend`
- **Dockerfile Path:** `/backend/Dockerfile`
- **Run Command:** `celery -A app.jobs.celery_app beat --loglevel=info`
- **Instance Size:** Basic ($5/month - 512MB RAM)
- **Instance Count:** 1

**Environment Variables:** Same as API

#### Component 4: Static Site (Frontend)

- **Name:** `frontend`
- **Type:** Static Site
- **Source Directory:** `/`
- **Build Command:** `npm install && npm run build`
- **Output Directory:** `/dist`
- **Routes:** `/`

**Environment Variables:**

```bash
VITE_API_URL=/api
VITE_SOCKET_URL=/socket.io
```

### Step 5: Configure Database Access

1. **Go to Managed Database settings**
2. **Trusted Sources → Add App Platform**
3. Select your app

### Step 6: Configure Custom Domain

1. **In App Platform app settings → Domains**
2. Click **Add Domain**
3. Enter `yourdomain.com`
4. Follow DNS instructions:
   - Add CNAME record: `@` → `your-app.ondigitalocean.app`
   - Or A record to App Platform IP

5. **Wait for SSL certificate** (automatic via Let's Encrypt)

### Step 7: Deploy and Test

1. **Click Deploy** in App Platform
2. **Wait for build** (5-10 minutes)
3. **Monitor logs** in App Platform dashboard
4. **Test endpoints:**
   ```bash
   curl https://your-app.ondigitalocean.app/health
   ```

5. **Test in browser:**
   - Login flow
   - Create task
   - Check Socket.IO connection

### Step 8: Update DNS

Once testing is successful:

1. **Update domain DNS** to point to App Platform
2. **Wait for propagation** (5-30 minutes)
3. **Verify HTTPS** works with your domain

### Step 9: Monitor Migration

Monitor for 24-48 hours:

- Response times
- Error rates
- Resource usage
- User feedback

### Step 10: Decommission Droplet

After 1 week of stable operation:

1. **Create final backup** from old droplet
2. **Download logs** for archival
3. **Destroy droplet** in DigitalOcean dashboard
4. **Remove firewall rules** for old droplet IP

---

## Cost Comparison

### Current Setup (Droplet)

| Resource | Cost |
|----------|------|
| 2GB Droplet | $12/month |
| Domain | $1/month |
| **Total** | **$13/month** |

### App Platform Setup (Managed)

| Resource | Instances | Cost |
|----------|-----------|------|
| API Service (1GB) | 2 | $24/month |
| Celery Worker (1GB) | 1 | $12/month |
| Celery Beat (512MB) | 1 | $5/month |
| Static Site | 1 | $3/month |
| PostgreSQL (1GB) | 1 | $15/month |
| Redis (optional) | 1 | $15/month |
| Domain | - | $1/month |
| **Total (no Redis)** | - | **$60/month** |
| **Total (with Redis)** | - | **$75/month** |

### Cost per User

| Users | Setup | Monthly Cost | Cost per User |
|-------|-------|--------------|---------------|
| 10 | Droplet | $13 | $1.30 |
| 50 | App Platform | $60 | $1.20 |
| 100 | App Platform | $60 | $0.60 |
| 200 | App Platform (scaled) | $100 | $0.50 |

**Break-even point:** ~50 users

---

## Performance Improvements

### Expected Gains

**Response Time:**
- Current: 100-300ms
- App Platform: 50-150ms
- Improvement: ~50% faster

**Uptime:**
- Current: 99.5% (single droplet)
- App Platform: 99.9%+ (redundancy)

**Deployment:**
- Current: 2-5 minutes downtime
- App Platform: Zero downtime

**Auto-scaling:**
- Current: Manual intervention required
- App Platform: Automatic based on CPU/memory

### Monitoring Tools

**App Platform provides:**
- Real-time metrics dashboard
- Request logs
- Error tracking
- Performance insights
- Alert notifications

**Access at:** DigitalOcean Dashboard → Apps → Your App → Insights

---

## Rollback Plan

If migration fails or performance degrades:

### Emergency Rollback

1. **Update DNS** back to droplet IP
2. **Wait for propagation** (5 minutes with low TTL)
3. **Restart droplet services:**
   ```bash
   ./scripts/deploy.sh
   ```

### Partial Rollback

Keep App Platform, rollback database:

1. **Backup App Platform database**
2. **Restore to droplet PostgreSQL**
3. **Update App Platform DATABASE_URL** to droplet
4. **Redeploy**

**Note:** Requires opening PostgreSQL port on droplet (not recommended long-term)

---

## Alternative Scaling Paths

### Option A: Multiple Droplets + Load Balancer

**Cost:** $60-80/month

- 2x 2GB droplets ($24)
- Managed database ($15)
- Managed Redis ($15)
- Load balancer ($12)
- More complex setup

**Pros:** More control, similar cost to App Platform

**Cons:** Manual management, more operational overhead

### Option B: Other Cloud Providers

**AWS Lightsail:**
- Similar pricing
- More services available
- Steeper learning curve

**Heroku:**
- Easier than App Platform
- More expensive (~$100/month)
- Better add-ons ecosystem

**Railway:**
- Developer-friendly
- Similar pricing to App Platform
- Newer platform

### Option C: Kubernetes

**Cost:** $100+ month

- Managed Kubernetes ($40)
- Worker nodes ($60+)
- Much more complex

**Only consider if:**
- > 1000 users
- Need multi-cloud
- Have DevOps expertise

---

## Recommended Migration Timeline

### Week 1-2: Preparation
- Monitor current metrics
- Estimate user growth
- Calculate cost justification
- Create staging environment

### Week 3: Testing
- Set up managed database
- Test data migration
- Configure App Platform
- Test in staging

### Week 4: Migration
- Schedule maintenance window
- Migrate data
- Deploy to App Platform
- Update DNS
- Monitor closely

### Week 5+: Optimization
- Tune auto-scaling settings
- Optimize database
- Review costs
- Plan further optimizations

---

## Conclusion

**Migration is recommended when:**
- ✅ Consistent 50+ daily active users
- ✅ Revenue > $500/month
- ✅ Current performance issues
- ✅ Need better reliability

**Stay on droplet when:**
- < 50 users
- Performance is acceptable
- Want to minimize costs
- Comfortable with manual operations

**Questions before migrating?**
- Review current metrics: `docker stats`
- Test with 4GB droplet first (vertical scaling)
- Consider hybrid approach (managed database only)

**Remember:** The current droplet setup is designed to scale to 50 users comfortably. Don't migrate prematurely - optimize first, migrate when necessary.

---

For ongoing operations, see [MAINTENANCE.md](./MAINTENANCE.md).
