"""Golden-dataset harvest tooling.

Pulls detection artifacts (LLM invocations, commitments, feedback, email
metadata) from the production Postgres via SSH — strictly SELECT-only, scoped
to the four authorized accounts — and reconstructs email bodies from captured
prompt text (raw bodies are stored nowhere else by design).
"""
