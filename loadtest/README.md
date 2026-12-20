# Load testing (Locust)

Harness for the 50-concurrent-user target in `docs/rollout-plans/05-ui-scaling.md`
("Load testing" section — strategy, constraints, and targets live there; this file is the
runbook). One Locust user simulates one extension user: thread opens (the sidebar's 4 GETs),
the pending-actions badge poll, occasional dashboard GETs, and ~1 mutation/min against the
user's own seeded rows.

**Safety, in short:** synthetic users only (`loadtest+NNN@loadtest.invalid`), created with
`googleAccessToken=None` so no scan sweep ever picks them up; the scenario never calls a
Gemini path; every endpoint is user-scoped so real users' data is never touched; a cleanup
script deletes everything. Zero-AI check: `SELECT count(*) FROM model_invocations;` must be
identical before and after a run.

## Files

- `locustfile.py` — the scenario (reads `loadtest_users.json`).
- `docker-compose.loadtest.yml` — local overlay: isolated project (`-p togi-loadtest`),
  own volumes/ports (api on **13001**), `MOCK_GEMINI=true`, droplet-like limiter flags;
  only postgres + redis + api run (no beat/worker/agent → no scan path at all).
- `../backend/scripts/loadtest_seed.py` — creates N users + data, mints JWTs, writes
  `loadtest_users.json`.
- `../backend/scripts/loadtest_cleanup.py` — deletes all loadtest users (rows cascade).

## Local run

```bash
# 1. Isolated stack (first run builds the backend image)
docker compose -p togi-loadtest -f docker-compose.yml -f loadtest/docker-compose.loadtest.yml \
  up -d postgres redis api

# 2. Schema + seed (writes backend/loadtest_users.json via the bind mount)
docker compose -p togi-loadtest exec api alembic upgrade head
docker compose -p togi-loadtest exec api python scripts/loadtest_seed.py --count 50

# 3. Locust (pip install locust; from repo root)
LOADTEST_USERS=backend/loadtest_users.json \
  locust -f loadtest/locustfile.py --host http://localhost:13001 -u 50 -r 5 \
  --headless -t 5m --only-summary

# 4. Verify zero AI + clean up
docker compose -p togi-loadtest exec postgres psql -U togi -c "select count(*) from model_invocations;"
docker compose -p togi-loadtest exec api python scripts/loadtest_cleanup.py
docker compose -p togi-loadtest down -v   # discard the whole isolated stack
```

Local numbers are a harness sanity check, not a perf baseline — a dev machine is not the
2 GB / 1 vCPU droplet.

Windows note: `backend/docker-entrypoint.sh` must have LF line endings (it is bind-mounted
into the container). `.gitattributes` now enforces this; a checkout from before it exists
needs `git add --renormalize .` or a manual `sed -i 's/\r$//'` on the file.

## Dev-droplet run (the holistic UI+API test — announced window only)

Founders use dev: announce the window first. One Locust machine is one IP, so nginx's
per-IP limits (`nginx/nginx.conf` zone `api_limit 30r/s`, `conf.d/togi.conf` `burst=50` +
`limit_conn 20`) throttle the tester long before 50 real users on 50 IPs would be. For the
window only:

```bash
# on the droplet — raise, reload, and REVERT both after the run
sed -i 's/rate=30r\/s/rate=300r\/s/' nginx/nginx.conf
sed -i 's/limit_conn conn_limit 20/limit_conn conn_limit 100/' nginx/conf.d/togi.conf
docker compose -f docker-compose.prod.yml exec nginx nginx -s reload
```

Then, from the droplet repo:

```bash
docker compose -f docker-compose.prod.yml exec api python scripts/loadtest_seed.py --count 50
# the prod compose has no bind mount — copy the file out of the container:
docker compose -f docker-compose.prod.yml cp api:/app/loadtest_users.json .
# SECURITY: the file holds 7-day JWTs for the synthetic users. Treat it as a
# secret; after the run delete BOTH copies (this one and /app/loadtest_users.json
# in the container).
# copy loadtest_users.json to the Locust machine; run locust against the public URL
# (never start more Locust users than seeded credentials — shared JWTs share a
#  per-user limiter bucket and manufacture 429s; the locustfile warns)
# capture: locust summary (p50/p95/rps/errors per endpoint) +
docker compose -f docker-compose.prod.yml exec postgres psql -U togi -c \
  "select count(*) from pg_stat_activity;"
docker compose -f docker-compose.prod.yml exec redis redis-cli INFO memory | grep used_memory_human
# verify: founders' scan cadence unchanged (scan-worker logs), model_invocations count unchanged
docker compose -f docker-compose.prod.yml exec api python scripts/loadtest_cleanup.py
docker compose -f docker-compose.prod.yml exec api rm -f /app/loadtest_users.json
rm -f loadtest_users.json   # and the copy on the Locust machine
# revert the nginx edits (git checkout nginx/) + nginx -s reload
```

Targets @50 users: p95 thread-open GET < 300 ms · 0 5xx · error rate < 1% · no 429 ·
Postgres backends < 90 · Redis < 100 MB. Record results in
`docs/architecture/scaling/README.md` and the 05 doc.
