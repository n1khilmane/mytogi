# 002. A rate needs at least five items

- **Status:** Accepted
- **Date:** 2026-11-07
- **Decided by:** Nikhil
- **Affects:** [spec](../spec.md)

## Context

Pilot reps close a handful of commitments a week. With two items, a rate can only be 0%, 50% or 100%, which looks precise and means nothing.

## Decision

Every rate and average needs at least 5 items in the range. Below that, the API returns `null` plus the count, and the page shows "—" with "Not enough data yet (n of 5)". Weekly bars and lists always show.

## Why

- A count gate protects against tiny samples. A time gate (for example "after one week") does not: a quiet week can still hold one item.

## Alternatives considered

- **Show after one week of use:** suggested first; it still shows 0% or 100% from one or two items.
- **No gate, show n next to every number:** honest but noisy, and people read the big number, not the n.

## Consequences

- New reps see dashes at first; the nudge card stays empty longest.
- The threshold is one constant (`MIN_SAMPLE`) in the analytics service.
