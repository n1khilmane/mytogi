# Togi — API Scaling Diagrams (Aug 2026)

Interactive, self-contained HTML diagrams rendered with
[archify](https://github.com/tt-a1i/archify) from the `*.json` specs beside them.
Open any `.html` in a browser: pan/zoom, guided views (top bar), click a node to trace
its relationships, Light/Dark, Present mode, PNG/SVG export. No server needed.

These describe the **current runtime** (not the target-state product diagrams in
`../`) and are the evidence base for `docs/rollout-plans/04-api-scaling.md` (01–06)
and `docs/rollout-plans/05-ui-scaling.md` (07–09).

| # | File | Type | Shows |
|---|------|------|-------|
| 01 | `01-current-system.html` | architecture | Every runtime component on the droplet, who talks to whom, and the three things already wrong at 2 API workers |
| 02 | `02-thread-open.html` | sequence | What one Gmail thread open costs: 5 GETs, ~30 Postgres round-trips, plus the 1/min badge poll |
| 03 | `03-scan-tick.html` | sequence | One `scan_emails` tick per user: Gmail list, dedup N+1, then 2–6 Gemini calls + 15–25 DB round-trips per new email |
| 04 | `04-query-heat.html` | dataflow | Which callers generate which Postgres load; N+1 sites with file:line; tables growing without retention |
| 05 | `05-beat-contention.html` | workflow | 12 beat schedules → one Redis queue → one worker slot; the failure chain at 100 users |
| 06 | `06-target-system.html` | architecture | Target topology by rollout phase: Redis as cache/limiter/pubsub, scan fan-out, pgbouncer, Gmail push |
| 07 | `07-extension-client.html` | architecture | Current extension runtime: the Sidebar monolith, the service-worker proxy, two uncoordinated pending-actions pollers, no client cache |
| 08 | `08-client-triggers.html` | dataflow | What triggers client requests and at what frequency; the extension's cache-less fetch layer vs the dashboard's TanStack pattern |
| 09 | `09-target-ui.html` | architecture | Target client topology by UI rollout phase: thread cache + single poller, combined thread-context endpoint, dashboard lazy routes |

## Measured — 50-user Locust run, dev droplet, Sep 12 2026

3,535 requests / 10 min, **0 failures**, aggregate p50 300 ms · p95 390 ms (tester's WAN+TLS
floor ~258 ms; local-stack validation p95 was 49 ms). Postgres backends peak 17, Redis
6.5 MB, api ~0.5 % CPU. `model_invocations` unchanged (zero AI), founders' data untouched,
cleanup left 0 synthetic rows. Full breakdown: `docs/rollout-plans/05-ui-scaling.md`
§Results; harness: `loadtest/README.md`.

## Load model used in the cards

100 signed-up users · 60 concurrently in Gmail · 30 thread-opens/hour/active user ·
50 inbound + 20 sent emails/user/day · ~10 open commitments/user. Re-run the numbers in
`04-api-scaling.md` §Load model if the assumptions change.

Every number in a card traces to a `file:line` in the backend or extension; see the
rollout doc for the full inventory.

## Regenerate

```bash
# one-time
npx skills add tt-a1i/archify -g          # installs to ~/.agents/skills/archify
A=~/.agents/skills/archify

# edit the .json, then
node $A/bin/archify.mjs validate <type> <name>.json --quality showcase --json
node $A/bin/archify.mjs deliver  <type> <name>.json <name>.html --quality showcase --json
node $A/bin/archify.mjs visual-check <name>.html --json   # optional screenshots, needs Chrome
```

`<type>` is the second segment of the filename (`architecture`, `sequence`, `dataflow`,
`workflow`). `deliver` refuses to overwrite the HTML unless the spec passes all showcase
checks, so a bad edit never ships a broken diagram.

Known limitation: the two sequence diagrams and the two dataflows (02, 03, 04, 08)
scroll vertically at 1440×900 — archify's viewer scales them to full reader width.
They are fully readable; use Present mode or the zoom control for a fit-to-screen view.
