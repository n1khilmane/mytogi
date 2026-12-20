# Code tour

Four short excerpts from the production backend, lightly trimmed. Each one is a small piece of code that carries a product decision.

## 1. Completion routing: confidence decides what the user sees

From `services/detection/completion_caller.py`. A classifier scores whether an email fulfils a commitment, and this function turns that score into one of three results: close it automatically, ask the user, or only log it.

```python
def _route_one(db, cand, *, channel, artifact_id, thread_id, actor="system"):
    """Returns "auto_closed" | "confirm_prompted" | "below_threshold".
    Does NOT commit: the caller commits once after routing all candidates,
    so the whole fan-out is atomic."""
    commitment, result = cand.commitment, cand.result
    high = threshold_for(commitment, level="high")

    # Partial coverage NEVER auto-closes; demoted to a confirm prompt.
    is_partial = result.coverage == "partial"
    # Someone outside the holders delivered: prompt at most, never a silent close.
    third = cand.sender_role == "third_party"

    if not is_partial and not third and result.match_confidence >= high and result.coverage == "full":
        _, undo_deadline = apply_completion(db, commitment=commitment, channel=channel,
                                            confidence=result.match_confidence, ...)
        return "auto_closed", undo_deadline.isoformat()
    ...
```

## 2. Scoping by location: never complete something the user hasn't seen

```python
def _scope_candidates_by_location(candidates, thread_id):
    """In-thread: eligible whether accepted or merely suggested.
    Out-of-thread: eligible ONLY if the user accepted it. A suggested commitment
    the user has never seen must not be completed by activity in an unrelated thread."""
    return [(c, m) for (c, m) in candidates
            if _same_thread(c.sourceThreadId, thread_id) or c.acceptedAt is not None]
```

## 3. Deterministic noise suppression, tuned on production leaks

From `services/detection/post_processor.py`. "Attend the meeting" is not a commitment worth a card. But "attend the review *and present* the proposal" is one, so a second regex protects any deliverable that follows the attendance phrase.

```python
_MEETING_ATTENDANCE_RE = re.compile(
    r"\b(?:attend(?:s|ing|ed)?|join(?:s|ing|ed)?|be\s+present|show\s+up|rsvp|...)\b"
    # Span 60 (was 40): a real meeting title put 41 chars between verb and noun
    # and leaked to prod (Sep 2026).
    r"[^.!?\n]{0,60}?"
    r"\b(?:meeting|call|demo|session|sync|stand[-\s]?up|kick[-\s]?off|review|1:1|...)\b",
    re.IGNORECASE,
)

# "review"/"demo" deliberately absent: both double as meeting nouns.
_DELIVERABLE_TAIL_RE = re.compile(
    r"\b(?:(?<!be )present|send|prepare|draft|share|submit|write|deliver|provide|finalize)\b",
    re.IGNORECASE,
)

def _is_meeting_attendance(atomic) -> bool:
    text = f"{atomic.title or ''} {atomic.description or ''}"
    m = _MEETING_ATTENDANCE_RE.search(text)
    return bool(m) and not _DELIVERABLE_TAIL_RE.search(text[m.end():])
```

## 4. Hide, don't delete: a gate that can be undone

From `services/detection/counterparty_evaluator.py`. WOO Gate B. When the model says the user isn't actually waiting on this, the card is demoted and tagged, and the decision is logged. It is never deleted, so a wrong gate decision can be recovered and audited.

```python
def _apply_dependency_gate(db, *, created, atomic, user_id, context_id,
                           triggering_message_id, source) -> bool:
    if not (settings.ENABLE_WOO_RESPONSIBILITY_GATE
            and getattr(atomic, "user_dependency", None) is False):   # None = fail open
        return False
    created.relevanceTier = RelevanceTier.low_relevance.value
    created.suppressedByGate = "dependency"
    db.add(CounterpartyRecordEvaluation(
        userId=user_id, commitmentId=created.id, contextId=context_id,
        evaluationDecision="dependency_gate",
        payload={"gate": "dependency", "source": source},
    ))
    logger.info("woo_dependency_suppressed", commitment_id=str(created.id), source=source)
    return True
```

The patterns these share, and that we'd reuse anywhere:

- **Fail open** when the model's output is ambiguous.
- **Gate behind a kill-switch flag.**
- **Log every decision** so it can be evaluated later.
- **Hide instead of delete,** so wrong decisions can be recovered.
