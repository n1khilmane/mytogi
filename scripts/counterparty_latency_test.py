#!/usr/bin/env python3
"""Counterparty pipeline latency test — runs INSIDE the api container.

Primes the DB with a test Context + N open counterparty Commitment rows,
then directly invokes the per-record evaluator + Coverage Gate and the
counterparty scorer. Measures latency for each LLM call via model_invocations.

Cleans up everything created (marks dismissed) at end.

Usage (from droplet host):
    docker compose -f /opt/togi/togi/docker-compose.prod.yml exec -T api \\
        python /app/scripts/counterparty_latency_test.py --runs 5
"""
from __future__ import annotations
import argparse
import asyncio
import json
import sys
import time
import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import (
    Commitment, CommitmentStatus, CommitmentDirection, CommitmentExplicitness,
    CommitmentType, Context, ContextType, ContextActiveState,
    CounterpartyKind, ModelInvocation, OutputClass, RelevanceTier,
    User,
)
from app.services.ai.invocation_capture import CaptureContext
from app.services.detection.counterparty_evaluator import evaluate_counterparty_records
from app.services.intelligence.counterparty_scorer import score_counterparty

TEST_USER_EMAIL = "dev@togi.example"

# Three synthetic records to populate the context with.
RECORDS_TO_SEED = [
    {
        "title": "Send revised pricing proposal",
        "description": "Acme legal team to send revised pricing proposal with updated discount structure",
        "counterparty_name": "Dana Chen (Acme Legal)",
        "counterparty_email": "dana.chen@acme.example.com",
    },
    {
        "title": "Review redline on MSA",
        "description": "Bob from Acme procurement to review the redlined MSA and return comments",
        "counterparty_name": "Bob Smith (Acme Procurement)",
        "counterparty_email": "bob.smith@acme.example.com",
    },
    {
        "title": "Send security questionnaire response",
        "description": "Carol from Acme InfoSec to send completed security questionnaire response",
        "counterparty_name": "Carol Lee (Acme InfoSec)",
        "counterparty_email": "carol.lee@acme.example.com",
    },
]


def seed_test_context(db: Session, user_id) -> tuple[Context, list[Commitment]]:
    """Insert a test Context + N counterparty Commitment rows for it.
    Returns (context, list_of_records)."""
    ctx = Context(
        id=uuid.uuid4(),
        userId=user_id,
        type=ContextType.deal,
        name="[LATENCY-TEST] Acme Corp 2026 Platform Renewal",
        stage="negotiation",
        activeState=ContextActiveState.active.value,
        activeStateChangedAt=datetime.now(timezone.utc),
    )
    db.add(ctx)
    db.flush()

    records = []
    for spec in RECORDS_TO_SEED:
        rec = Commitment(
            id=uuid.uuid4(),
            userId=user_id,
            primaryContextId=ctx.id,
            type=CommitmentType.standard,
            direction=CommitmentDirection.received,
            explicitOrImplicit=CommitmentExplicitness.explicit,
            description=spec["description"],
            sourceText=spec["description"],
            title=spec["title"],
            status=CommitmentStatus.detected,
            outputClass=OutputClass.counterparty_commitment,
            counterpartyName=spec["counterparty_name"],
            counterpartyEmailOrDomain=spec["counterparty_email"],
            counterpartyKind=CounterpartyKind.external,
            relevanceTier=RelevanceTier.high.value,
        )
        db.add(rec)
        records.append(rec)
    db.commit()
    return ctx, records


def cleanup(db: Session, context_id, record_ids):
    """Mark test records + context dismissed/closed."""
    db.query(Commitment).filter(Commitment.id.in_(record_ids)).update(
        {Commitment.status: CommitmentStatus.dismissed,
         Commitment.dismissedAt: datetime.now(timezone.utc)},
        synchronize_session=False,
    )
    db.query(Context).filter(Context.id == context_id).update(
        {Context.activeState: ContextActiveState.closed.value,
         Context.activeStateChangedAt: datetime.now(timezone.utc)},
        synchronize_session=False,
    )
    db.commit()


# Synthetic triggering message body. Mentions one of the existing records to
# force the per-record evaluator into an "update" or "close" decision, AND
# introduces a new workstream to force Coverage Gate into a "gap" decision.
TRIGGERING_MESSAGE_BODY = (
    "Hi,\n\n"
    "Thanks for waiting on this. Quick update from Acme:\n\n"
    "1. The revised pricing proposal is ready - Dana will send it over today "
    "with the 12% discount we discussed. Should hit your inbox in the next 2 hours.\n\n"
    "2. On the MSA redlines - Bob is still working through them, expects to "
    "have feedback by end of week.\n\n"
    "3. NEW: We also need a copy of your SOC2 type 2 report - can you send "
    "that over by Friday? Procurement needs it for the final security review.\n\n"
    "Thanks,\n"
    "Dana"
)


async def run_one_test(db: Session, ctx: Context, user: User, run_idx: int) -> dict:
    """Run one full counterparty pipeline cycle and capture latencies."""
    print(f"\n>>> Counterparty run {run_idx + 1}", flush=True)

    msg_id = f"latency-test-msg-{uuid.uuid4().hex[:8]}"
    print(f"    Synthetic message id: {msg_id}", flush=True)
    t_start = time.time()

    capture = CaptureContext(db=db, user_id=user.id)
    try:
        result = await evaluate_counterparty_records(
            db,
            user_id=user.id,
            context=ctx,
            triggering_message_id=msg_id,
            triggering_message_body=TRIGGERING_MESSAGE_BODY,
            triggering_message_from="dana.chen@acme.example.com",
            triggering_message_to=user.email,
            triggering_message_subject="[LATENCY-TEST] Update on pricing + MSA + SOC2 request",
            triggering_message_sent_at=datetime.now(timezone.utc),
            user_name=user.name or user.email.split("@")[0],
            user_email=user.email,
            org_domains=["gmail.com"],
            capture=capture,
        )
    except Exception as e:
        print(f"    EVAL FAILED: {e}", flush=True)
        return {"error": str(e), "duration_s": time.time() - t_start}

    db.commit()
    eval_duration = time.time() - t_start
    print(f"    Per-record + Coverage Gate completed in {eval_duration:.2f}s", flush=True)

    # Now run counterparty scorer on each open record (mimicking what the
    # scheduled re-score sweep does).
    score_start = time.time()
    open_records = db.query(Commitment).filter(
        Commitment.primaryContextId == ctx.id,
        Commitment.status.in_([CommitmentStatus.detected, CommitmentStatus.pending]),
        Commitment.outputClass == OutputClass.counterparty_commitment,
    ).all()
    score_count = 0
    for rec in open_records:
        try:
            await score_counterparty(db, rec, capture_db=db)
            score_count += 1
        except Exception as e:
            print(f"    SCORE FAILED for {rec.id}: {e}", flush=True)
    db.commit()
    score_duration = time.time() - score_start
    print(f"    Scored {score_count} record(s) in {score_duration:.2f}s", flush=True)

    # Query model_invocations for what just fired.
    invocations = db.query(
        ModelInvocation.callSite,
        ModelInvocation.latencyMs,
        ModelInvocation.promptTokens,
        ModelInvocation.responseTokens,
        ModelInvocation.modelName,
        ModelInvocation.createdAt,
    ).filter(
        ModelInvocation.userId == user.id,
        ModelInvocation.createdAt >= datetime.fromtimestamp(t_start, tz=timezone.utc),
    ).order_by(ModelInvocation.createdAt).all()

    print(f"    Captured {len(invocations)} LLM invocations:", flush=True)
    by_callsite = {}
    for inv in invocations:
        by_callsite.setdefault(inv.callSite, []).append({
            "latency_ms": inv.latencyMs,
            "prompt_tokens": inv.promptTokens,
            "response_tokens": inv.responseTokens,
            "model": inv.modelName,
        })
        lat = inv.latencyMs if inv.latencyMs is not None else 0
        pt = inv.promptTokens if inv.promptTokens is not None else 0
        rt = inv.responseTokens if inv.responseTokens is not None else 0
        print(f"      {inv.callSite:50s} {lat:6d}ms  in={pt:5d}  out={rt:5d}  model={inv.modelName}", flush=True)

    return {
        "run_idx": run_idx,
        "msg_id": msg_id,
        "eval_total_s": eval_duration,
        "score_total_s": score_duration,
        "applied": result.applied_count,
        "soft_confirm": result.soft_confirm_count,
        "no_change": result.no_change_count,
        "coverage_gate": (
            {"decision": result.coverage_gate.decision,
             "confidence": result.coverage_gate.confidence}
            if result.coverage_gate else None
        ),
        "new_records": len(result.new_records_created),
        "invocations_by_callsite": by_callsite,
    }


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--keep", action="store_true", help="don't clean up (for debugging)")
    args = ap.parse_args()

    db = SessionLocal()
    user = db.query(User).filter(User.email == TEST_USER_EMAIL).first()
    if not user:
        sys.exit(f"ERROR: test user {TEST_USER_EMAIL} not found")
    print(f"Test user: {user.email} ({user.id})", flush=True)

    print("Seeding test Context + 3 counterparty records...", flush=True)
    ctx, records = seed_test_context(db, user.id)
    record_ids = [r.id for r in records]
    print(f"  Context: {ctx.id}", flush=True)
    for r in records:
        print(f"  Record:  {r.id}  ({r.title[:60]})", flush=True)

    all_results = []
    try:
        for i in range(args.runs):
            try:
                # Reset records to detected/high between runs (since the previous
                # run may have closed/demoted them).
                db.query(Commitment).filter(Commitment.id.in_(record_ids)).update(
                    {Commitment.status: CommitmentStatus.detected,
                     Commitment.relevanceTier: RelevanceTier.high.value,
                     Commitment.completedAt: None,
                     Commitment.closureChannel: None,
                     Commitment.dismissedAt: None,
                     },
                    synchronize_session=False,
                )
                db.commit()
                # Reload context (it might've been mutated)
                ctx = db.query(Context).filter(Context.id == ctx.id).first()
                run_result = await run_one_test(db, ctx, user, i)
                all_results.append(run_result)
            except Exception as e:
                print(f"    RUN {i+1} FAILED: {e}", flush=True)
                import traceback
                traceback.print_exc()
                all_results.append({"run_idx": i, "error": str(e)})
            if i < args.runs - 1:
                print("    (waiting 5s before next run)", flush=True)
                await asyncio.sleep(5)
    finally:
        if not args.keep:
            print("\nCleaning up test data...", flush=True)
            cleanup(db, ctx.id, record_ids)
            print("  Marked context closed, records dismissed.", flush=True)

    out_path = f"/tmp/counterparty_latency_{int(time.time())}.json"
    with open(out_path, "w") as f:
        json.dump(all_results, f, indent=2, default=str)
    print(f"\nResults saved to {out_path}", flush=True)

    # Print aggregate.
    print("\n=== AGGREGATE ===", flush=True)
    by_callsite_lat = {}
    for r in all_results:
        if "error" in r:
            continue
        for cs, invs in r.get("invocations_by_callsite", {}).items():
            for inv in invs:
                by_callsite_lat.setdefault(cs, []).append(inv["latency_ms"])
    for cs, lats in sorted(by_callsite_lat.items()):
        if not lats:
            continue
        lats_sorted = sorted(lats)
        n = len(lats_sorted)
        p50 = lats_sorted[n // 2]
        p95 = lats_sorted[min(n - 1, int(n * 0.95))]
        print(f"  {cs:50s} n={n:2d}  min={min(lats):5d}ms  p50={p50:5d}ms  p95={p95:5d}ms  max={max(lats):5d}ms", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
