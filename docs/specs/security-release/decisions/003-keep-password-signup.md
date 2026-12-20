# 003. Password sign-up stays alongside Google sign-in

- **Status:** Accepted
- **Date:** 2026-11-01
- **Decided by:** Nikhil
- **Affects:** [spec](../spec.md) SEC-10 (#119)

## Context

Dropping password sign-up would remove most of SEC-10 (password policy, generic errors, email verification).

## Decision

Both password sign-up and Google sign-in stay, because the product is for everyone.

## Why

Not every future user will sign in with Google.

## Alternatives considered

- **Google sign-in only:** less to build, but it limits who can sign up.

## Consequences

SEC-10 items 2 to 4 are in scope: a 10-character minimum with a common-password block, generic login and register errors, and email verification before a password account can log in. The squatter-claim fixes in #137 (items 1 and 2) matter here as well.
