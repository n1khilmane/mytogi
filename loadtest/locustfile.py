"""Locust scenario: 1 Locust user == 1 extension user (see 05-ui-scaling.md, Load testing).

    locust -f loadtest/locustfile.py --host http://localhost:13001 -u 50 -r 5

Reads credentials + seeded thread ids from loadtest_users.json (produced by
backend/scripts/loadtest_seed.py; override path with LOADTEST_USERS env var).

Traffic shape per simulated user (weights x wait_time roughly match the 05 doc
load model): thread open = the sidebar's 4 GETs; pending-actions badge poll;
occasional dashboard GETs; ~1 mutation per ~100 s per user (weight 2/10 with a
10-30 s wait) against the user's own seeded rows (WOO accept/dismiss, task
complete). Never calls the Gemini paths (redetect, followup
generate/regenerate, chat, feedback replay).
"""
import json
import logging
import os
import random
from itertools import count

from locust import HttpUser, between, task

with open(os.environ.get("LOADTEST_USERS", "loadtest_users.json"), encoding="utf-8") as fh:
    USERS = json.load(fh)

_next_user = count()


class ExtensionUser(HttpUser):
    # ponytail: sequential 4 GETs, not Promise.all-style concurrency — same server
    # load per open; switch to FastHttpUser + gevent if concurrency shape matters.
    wait_time = between(10, 30)

    def on_start(self):
        idx = next(_next_user)
        if idx == len(USERS):
            # More Locust users than seeded credentials: JWTs get shared, so
            # per-user rate-limit buckets are shared too and manufacture 429s.
            logging.warning(
                "Locust user count exceeds the %d seeded users — JWTs will be "
                "reused; reseed with a higher --count for clean numbers.",
                len(USERS),
            )
        cred = USERS[idx % len(USERS)]
        self.client.headers["Authorization"] = f"Bearer {cred['jwt']}"
        self.threads = cred["threads"]
        self.woo_pool = None  # lazily filled from pending-actions

    # -- reads ---------------------------------------------------------------

    @task(4)
    def thread_open(self):
        t = random.choice(self.threads)
        params = {"messageId": t["messageId"], "threadId": t["threadId"]}
        self.client.get(
            "/api/gmail/contextual-commitments",
            params={**params, "includeCounterparty": "true"},
            name="/api/gmail/contextual-commitments",
        )
        self.client.get(
            "/api/gmail/completion-prompts", params=params,
            name="/api/gmail/completion-prompts",
        )
        # thread_id filter matches what the sidebar actually sends (api.ts).
        self.client.get(
            "/api/counterparty-closure/pending",
            params={"thread_id": t["threadId"]},
            name="/api/counterparty-closure/pending",
        )
        self.client.get(
            "/api/counterparty-followup/pending-drafts",
            params={"thread_id": t["threadId"]},
            name="/api/counterparty-followup/pending-drafts",
        )

    @task(3)
    def badge_poll(self):
        resp = self.client.get("/api/gmail/pending-actions")
        if resp.ok:
            self._harvest_woos(resp)

    @task(1)
    def dashboard(self):
        self.client.get("/api/tasks/")
        self.client.get("/api/counterparty-dashboard")
        self.client.get("/api/auth/me")

    # -- mutations (own seeded rows only) -------------------------------------

    @task(2)
    def mutate(self):
        if self.woo_pool is None:
            resp = self.client.get("/api/gmail/pending-actions")
            if resp.ok:
                self._harvest_woos(resp)
        if self.woo_pool:
            woo_id = self.woo_pool.pop()
            action = random.choice(["accept", "dismiss"])
            # 404/400 = row already actioned by an earlier run — not a failure.
            with self.client.post(
                f"/api/commitments/{woo_id}/{action}",
                name=f"/api/commitments/[id]/{action}",
                catch_response=True,
            ) as resp:
                if resp.status_code in (400, 404):
                    resp.success()
            return
        # WOO pool drained: complete a pending task instead.
        resp = self.client.get("/api/tasks/", name="/api/tasks/ (for complete)")
        if not resp.ok:
            return
        pending = [t["id"] for t in resp.json() if t.get("status") == "pending"]
        if pending:
            with self.client.post(
                f"/api/tasks/{random.choice(pending)}/complete",
                name="/api/tasks/[id]/complete",
                catch_response=True,
            ) as resp:
                if resp.status_code in (400, 404):
                    resp.success()

    def _harvest_woos(self, resp):
        try:
            data = resp.json()
        except ValueError:
            return
        ids = []

        def walk(node):
            if isinstance(node, dict):
                for key, value in node.items():
                    if key == "openWOOs" and isinstance(value, list):
                        ids.extend(w["id"] for w in value if isinstance(w, dict) and "id" in w)
                    else:
                        walk(value)
            elif isinstance(node, list):
                for item in node:
                    walk(item)

        walk(data)
        self.woo_pool = ids
