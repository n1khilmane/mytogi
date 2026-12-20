# 007. Confidence-based verification ladder

- **Status:** Accepted
- **Date:** 2026-10-20
- **Decided by:** Jordan, Nikhil
- **Affects:** [Feedback tracker spec](../spec.md)

## Context

Some fixes, especially AI changes, may not work as intended in real email. Verifying "with users" would mean contacting them, and end users don't see the tracker.

## Decision

A fix moves down four steps, as far as our confidence requires:

1. **Internal:** the dev team, in a sandbox. Almost no cost if wrong.
2. **Founders:** Jordan and Maya as users.
3. **Beta:** power users enrolled in betas.
4. **Everyone:** all users.

The developer picks the starting step and can skip steps. A fix we're certain about goes straight to Done. The tracker records only the current step.

## Why

- The cost of a bad fix grows with each step, so confidence should grow too (Jordan's framing).
- It matches how we already stress-test UI against the prototype before rollout.

## Alternatives considered

- **Always verify with users:** slow, and needs a way to reach them.
- **No verification step:** AI fixes would ship unchecked.

## Consequences

- Building the sandbox (replaying saved Togi inputs and saved edits against a fix) and the beta group are separate projects.
- Every closed ticket should add a test case to the sandbox once it exists.
