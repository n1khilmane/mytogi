"""Application configuration."""
from datetime import datetime
from typing import Optional

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MIN_JWT_SECRET_LENGTH = 32
# Substrings of template values shipped in .env.example files, docs and test setups.
JWT_SECRET_PLACEHOLDERS = (
    "generate_secure", "secret_here", "changeme", "change_me", "change-me", "change_this",
    "your-secret", "your_secret", "your-jwt", "your_jwt", "placeholder", "example", "dev-secret",
    "test_secret", "dev_secret", "super-secret", "in-production", "in_production", "default",
)


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # Server
    PORT: int = 3001
    ENVIRONMENT: str = "development"
    FRONTEND_URL: str = "http://localhost:8080"

    # Database
    DATABASE_URL: str
    # DDL-capable URL (role togi_owner), used ONLY by alembic (alembic/env.py). The app's
    # DATABASE_URL points at the DML-only togi_app role (SEC-2). Unset = migrate with DATABASE_URL.
    MIGRATION_DATABASE_URL: Optional[str] = None

    # JWT
    JWT_SECRET: str
    JWT_EXPIRES_IN: str = "7d"   # only for session-less tokens minted by dev scripts
    JWT_ALGORITHM: str = "HS256"

    # Sessions (app/sessions.py): access JWTs name a revocable session and live minutes;
    # refresh tokens renew them and slide the session expiry while it is in use.
    ACCESS_TOKEN_TTL_MINUTES: int = 15
    SESSION_IDLE_DAYS: int = 90
    # Account deletion for Google-only users (no password): the session must have been started
    # this recently (app/services/account.py check_reauth).
    RECENT_LOGIN_MINUTES: int = 30
    # Rollout aid: accept old session-less JWTs (pasted into the extension before it got
    # Google sign-in). Keep False except during the extension cutover; they cannot be revoked.
    ALLOW_LEGACY_TOKENS: bool = False
    # Chrome extension ids allowed to sign in (chrome.identity redirect
    # https://<id>.chromiumapp.org/). Comma-separated: store id, plus unpacked dev ids.
    EXTENSION_IDS: str = ""
    # Socket.IO re-checks that a connection's session is still active this often and
    # disconnects it once revoked or expired (logout, logout-all, reuse detection). 0 = off.
    SOCKETIO_REVALIDATE_SECONDS: int = 60

    # Email verification for password accounts (SEC-10). Enforcement is off by default so
    # existing users are never locked out; turn it on once SMTP works. Outbound mail is plain
    # SMTP (app/services/mailer.py); with SMTP_HOST empty nothing is sent.
    REQUIRE_EMAIL_VERIFICATION: bool = False
    EMAIL_VERIFICATION_TTL_HOURS: int = 24
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587          # 587 = STARTTLS, 465 = implicit TLS
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    EMAIL_FROM: str = ""          # e.g. "Togi <no-reply@togi.example>"

    # Encryption at rest for stored Google/HubSpot credentials (app/crypto.py). Required: the
    # service will not store credentials unencrypted. Comma-separated Fernet keys, first one
    # encrypts. Generate: python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"
    TOKEN_ENCRYPTION_KEY: str

    @field_validator("TOKEN_ENCRYPTION_KEY")
    @classmethod
    def _valid_fernet_keys(cls, v: str) -> str:
        """Fail at startup, not at the first Google sign-in, on an empty/placeholder/bad key."""
        from cryptography.fernet import Fernet
        keys = [k.strip() for k in v.split(",") if k.strip()]
        if not keys:
            raise ValueError("TOKEN_ENCRYPTION_KEY is empty")
        for k in keys:
            Fernet(k)  # raises on anything that is not a 32-byte url-safe base64 key
        return v

    # Google OAuth
    GOOGLE_CLIENT_ID: str
    GOOGLE_CLIENT_SECRET: str
    GOOGLE_REDIRECT_URI: str

    # Google Gemini AI
    GEMINI_API_KEY: str = ""
    MOCK_GEMINI: bool = False  # Set to true to bypass Gemini API with mock responses
    # Thinking budget for gemini-2.5 models (google-genai SDK). 0 = thinking off
    # (fast; structured extraction doesn't need reasoning). Bump to 512-2048 if
    # detection attribution/granularity quality regresses. -1 = dynamic (model decides).
    GEMINI_THINKING_BUDGET: int = 0
    # Sampling temperature for ALL _generate calls. Gemini's default is 1.0, which made
    # detection nondeterministic — the same email intermittently produced the exact
    # conditional-proposal WOOs the v2.6 prompt forbids (~1 in 3 runs). Detection is a
    # classifier; 0.0 makes verdicts reproducible. Raise only for generative consumers
    # (kit follow-up drafts) if their tone gets too rigid.
    GEMINI_TEMPERATURE: float = 0.0

    # Redis
    # Prod Redis needs a password (SEC-9): redis://:PASSWORD@redis:6379/0. This one
    # URL is also the Celery broker + result backend and the Socket.IO manager.
    REDIS_URL: str = "redis://localhost:6379"

    # Rate limiting (rollout 04 phase 1). Empty = legacy behaviour.
    # RATE_LIMIT_STORAGE_URL: Redis URL to share limiter counters across API
    #   processes (e.g. redis://:PASSWORD@redis:6379/1). Empty = per-process in-memory.
    # RATE_LIMIT_DEFAULT: per-user ceiling applied to every route without its own
    #   @limiter.limit (e.g. "300/minute"). Empty = undecorated routes unlimited.
    # RATE_LIMIT_PER_USER: key buckets by verified JWT user id (falls back to IP
    #   for unauthenticated requests). False = legacy per-client-IP keying.
    RATE_LIMIT_STORAGE_URL: str = ""
    RATE_LIMIT_DEFAULT: str = ""
    RATE_LIMIT_PER_USER: bool = False

    # Socket.IO across processes (rollout 04 phase 1). With uvicorn --workers 2 an
    # event emitted in worker A never reaches a dashboard connected to worker B,
    # and Celery-side emits reach nobody. ON = socketio.AsyncRedisManager on
    # REDIS_URL fans every emit out through Redis pub/sub. OFF = in-process only.
    ENABLE_SOCKETIO_REDIS_MANAGER: bool = False

    # HubSpot
    HUBSPOT_API_URL: str = "https://api.hubapi.com"

    # Background Jobs
    EMAIL_SCAN_INTERVAL_SECONDS: int = 30   # Sub-minute resolution for email scanning
    # Rollout 04 phase 2 — per-user scan fan-out. When ON, the `scan_emails` beat
    # task only enumerates users and enqueues one `scan_user` task per user on the
    # `scan` queue (per-user Redis lock; sent-history refresh folded in), and the
    # 15s `scan_sent_emails` beat entry is dropped. Requires a worker consuming
    # `-Q scan` (see docker-compose.prod.yml `celery-scan-worker`). OFF = legacy
    # serial all-users scan under one global lock.
    ENABLE_SCAN_FANOUT: bool = False
    MEETING_SCAN_INTERVAL_MINUTES: int = 15
    FOLLOWUP_CHECK_INTERVAL_MINUTES: int = 60
    READ_STATE_SYNC_INTERVAL_SECONDS: int = 3600  # 1h — Gmail label-state sync for active suggestions
    SUGGESTION_EXPIRY_INTERVAL_SECONDS: int = 6 * 60 * 60  # 6h — soft-dismiss stale suggestions

    # Detection algorithm v2.2 — Composition Layer
    ENABLE_COMPOSITION_V22: bool = False
    COMPOSITION_DESCRIPTION_CACHE_TTL_SECONDS: int = 24 * 60 * 60  # 24h per spec §3.5

    # Composition — Email-level grouping: collapse ALL user_commitment atomics from one
    # INBOUND email into a single commitment keyed to the sender ("Respond to {sender}
    # on {topics}"), each ask becoming a subtask — instead of splitting by per-atomic
    # counterparty (Irina/Colin/Robin → 3 cards). Matches "one email = one thing to
    # respond to". Requires ENABLE_COMPOSITION_V22.
    ENABLE_EMAIL_LEVEL_COMPOSITION: bool = True

    # Counterparty — email-level dedup: enforce at most ONE open counterparty_commitment
    # per (email message, counterparty). Counterparty atomics bypass the Composition
    # Layer (only user_commitments compose), so one email can spawn 2–3 near-duplicate
    # "John owes X" WOO cards (Maya/mpg feedback). When on, extra atomics for the same
    # counterparty on the same email are folded into the kept row's
    # compositionMetadata.folded_atomics instead of creating new rows. Enforced in
    # _persist_single_atomic, so it covers all 3 counterparty paths (holding bucket,
    # coverage-gate new-record, outbound delegation). Ships dark; set
    # ENABLE_COUNTERPARTY_EMAIL_DEDUP=true in prod after sanity-check.
    ENABLE_COUNTERPARTY_EMAIL_DEDUP: bool = False

    # Counterparty — detection-prompt consolidation: instruct the LLM to emit ONE
    # waiting-on atomic when the same party owes several sub-answers/confirmations that
    # form one reply to one thread (Maya/mpg: John's single reply-obligation was split
    # into 5 cards). Appends to the detect_counterparty (inbound new-record) prompt only.
    # OPTIONAL / redundant with ENABLE_COUNTERPARTY_EMAIL_DEDUP, which already caps per-email
    # counterparty rows to 1 deterministically. Ships DARK — non-deterministic prompt change
    # with real recall risk (could collapse genuinely-distinct WOOs). NOTE: no eval currently
    # covers this pass — run_outbound_delegation_eval.py exercises the OUTBOUND pass, not this
    # one. Do not enable without first building a labeled inbound-counterparty eval (measure
    # atomics-per-email drop AND that distinct-WOO recall holds), or leave off and rely on the
    # structural guard.
    ENABLE_COUNTERPARTY_CONSOLIDATION: bool = False

    # Counterparty — auto-composition (structural): after detection persists the granular
    # "waiting on X" rows for an email, collapse them per (message, counterparty) into ONE
    # composed row with the sub-actions as atomicRecord subtasks + a synthesized "waiting on
    # X to …" line. The WOO analog of user-commitment composition. Runs POST-persist (so the
    # WOO Responsibility Gate + confidence filters run first) and reuses the /merge-waiting-on
    # machinery. Default ON per user request ("enable now, iterate"); flip off to disable.
    ENABLE_COUNTERPARTY_COMPOSITION: bool = True

    # Meeting-attendance suppression (Maya/mpg + Jordan/calendar-invite): drop atomics
    # whose action is merely "attend/join a meeting/call". Calendar attendance is not a
    # tracked deliverable, so these are pure noise — BOTH the counterparty side ("Adam
    # Dukehart - Attend meeting by 7/14" on § Waiting On Others) AND the user side
    # ("Attend meeting with Wei Chen" that a Google Calendar invite produces under
    # § Your Commitments). Per product rule, a meeting invite should only yield a
    # commitment when the counterparty requests real prep work; prep verbs
    # (prepare/send/review/draft…) aren't attendance verbs, don't match the regex, and
    # survive. Deterministic, tight verb(attend/join/…)+noun(meeting/call/…) regex:
    # user_commitment attendance is filtered pre-composition in
    # process_detected_commitments; both classes are also caught in _persist_single_atomic
    # (v2.1 + single-atomic paths). Hard-drops the atomic; every hit is logged
    # (user_meeting_attendance_suppressed / meeting_attendance_suppressed) so prod logs
    # can be eyeballed. Enabled by default (per user request); set =false to disable.
    ENABLE_MEETING_ATTENDANCE_SUPPRESSION: bool = True

    # Completion (Ch2/Ch3) — a candidate email on a DIFFERENT thread than the one
    # that spawned the commitment must clear the HIGH threshold to surface a
    # confirm prompt (medium-band cross-thread matches were producing bogus
    # "did this close it?" prompts — wrong_email feedback, Sep 2026). Auto-close
    # and same-thread routing unchanged. Set =false to restore the old behavior.
    ENABLE_COMPLETION_OUT_OF_THREAD_STRICT: bool = True

    # Meetings pipeline — skip commitment detection for calendar events with NO
    # description: the "transcript" would be just the event title ("Maya /
    # Catherine 1on1"), which the LLM turns into hallucinated "Prepare for X" /
    # "Attend X" cards (7 dismissed by one user in a single sitting, Sep 2026).
    # Snapshot/contact processing still runs; only detection is skipped. Set
    # =false to restore old behavior.
    ENABLE_MEETING_BARE_EVENT_SKIP: bool = True

    # Counterparty — first-contact internal senders: by default a "waiting on others"
    # is bootstrapped from a first-contact email only for EXTERNAL senders. Set True to
    # also bootstrap a context (and thus detect WOOs) when the sender is on the user's
    # OWN org domain (a colleague) — needed for internal-heavy teams whose dependencies
    # are mostly on coworkers, and for same-domain test accounts. Mirrors
    # COMPLETION_CH2_INCLUDE_INTERNAL. Requires ENABLE_COMPOSITION_V22.
    COUNTERPARTY_INCLUDE_INTERNAL: bool = True

    # Detection algorithm v2.4 — suppress outbound questions mis-detected as the
    # user's own tasks (item 8a). Ships dark; enable only after the labeled eval
    # (backend/tests/outbound_question_eval.json) passes. Requires ENABLE_COMPOSITION_V22.
    ENABLE_OUTBOUND_QUESTION_SUPPRESSION: bool = False

    # Detection — Outbound Delegation: on the user's OWN sent message, detect work the
    # user delegates/requests of others ("looping in Sales & Marketing", "@team please
    # review", "contact X directly") and create counterparty "waiting on others" records.
    # Runs in the Channel-2 sent scan after completion. Requires ENABLE_COMPOSITION_V22
    # (the § Waiting On Others surface is gated on it). Regression-check anytime with the
    # labeled eval: backend/tests/run_outbound_delegation_eval.py.
    ENABLE_OUTBOUND_DELEGATION: bool = True

    # Project Architecture (initiatives, persons, classification) — shadow mode. When on,
    # Celery tasks populate the new architecture fields/tables AFTER the live pipeline has
    # committed; nothing user-facing reads them. Every shadow step is wrapped so a failure
    # never reaches detection/completion/WOO. Off = the new code never runs. On by
    # default since Oct 2026 so the dev droplet collects shadow data; set false to stop.
    ARCHITECTURE_SHADOW_ENABLED: bool = True
    # Shadow classifier (domain/subtype/layer/mode/initiative) — separate switch because
    # it costs Gemini calls and shares quota with live detection. Requires the flag above.
    ARCHITECTURE_CLASSIFIER_ENABLED: bool = False
    ARCHITECTURE_CLASSIFIER_BATCH: int = 50  # max commitments classified per user per run
    # Read API (/api/architecture/*) — off = every endpoint 404s. Independent of the shadow
    # flags so data can be collected before anything is exposed. On by default
    # (read-only, auth-gated) so the team can inspect the shadow data.
    ARCHITECTURE_API_ENABLED: bool = True
    # Analytics page API (GET /api/analytics, docs/specs/analytics). Read-only; kill switch.
    ANALYTICS_API_ENABLED: bool = True

    # Detection algorithm v2.2 — Detection Fixes (Pass 1 Rules 1h/1i + Gate 2 identity)
    ENABLE_DETECTION_V22_FIXES: bool = True
    SENT_BACKFILL_DAYS: int = 365   # Doc §5 — 1y window
    SENT_BACKFILL_MAX_MESSAGES: int = 5000  # Hard cap so heavy senders don't OOM the worker

    # Detection v2.3 — Gate 2 org-chart disambiguation. Feeds the uploaded
    # org chart into the detection prompt's ORG MEMBERS DIRECTORY block so
    # the LLM can recognise colleagues by name and suppress misattribution.
    # Requires ENABLE_DETECTION_V22_FIXES (the identity block) to be on.
    ENABLE_ORGCHART_GATE2: bool = True

    # WOO Responsibility Gate — suppress "waiting on others" the user isn't responsible
    # for / isn't actually waiting on (pilot complaint: counterparty says "we'll handle it
    # internally" → bogus WOO card). Two layered gates, both under this flag:
    #   Gate A (context responsibility) — one cached LLM call per context: is the Togi user
    #     the accountable owner of this deal? Suppresses new-record detection when clearly
    #     someone else's context (fail-open + infer when the responsibility profile is empty).
    #   Gate B (dependency) — a `user_dependency` signal folded into the counterparty
    #     detection prompt (no extra call): drop atomics where the counterparty action is
    #     handled internally with nothing owed back to / blocking the user.
    # Nothing is silently deleted: suppressed WOOs are recoverable (Gate B rows persist at
    # low_relevance with Commitment.suppressedByGate set; Gate A caches decision on the
    # Context and skips detection). On by default (per user); flip False to disable without a
    # deploy. Regression-check with backend/tests/run_woo_responsibility_eval.py.
    ENABLE_WOO_RESPONSIBILITY_GATE: bool = True
    # Gate A only suppresses when its "someone else is responsible" confidence ≥ this.
    WOO_RESPONSIBILITY_SUPPRESS_THRESHOLD: float = 0.75
    # Re-evaluate a context's responsibility no more often than this (the answer is stable
    # per deal, so one call is amortized across the thread's emails).
    WOO_RESPONSIBILITY_CACHE_DAYS: int = 7
    # A user's project/owner correction on a WOO dismiss writes a sticky per-counterparty
    # ownership override. It wins over re-evaluation for this many days, then normal
    # re-evaluation resumes — so a typo is not a permanent loss of detection.
    WOO_OWNERSHIP_OVERRIDE_TTL_DAYS: int = 90
    # Gate C (project-ownership tag, responsibility_gate_v2): per counterparty atomic,
    # judge which overarching project the commitment belongs to and who owns it (org chart
    # + To/Cc addressing + thread context). The verdict is stored on the card
    # (Commitment.ownership → the ⓘ) — per email, never per person. user_is_owner=false at
    # ≥ the suppress threshold HIDES the WOO (row created, suppressedByGate="ownership",
    # restorable from the suppressed-WOO list) — inbound AND the user's own outbound asks
    # (founders' rule, Sep 22 2026: owner ≠ user → no WOO). Every such verdict is logged
    # to counterparty_record_evaluations as
    # evaluationDecision="ownership_gate" (payload.advisory = not enforced). Cache slots
    # are reused on the same project only; user corrections on the same thread / project
    # label only. Fail-open on parse failure / missing org chart / low confidence / no
    # Context. Flip False to disable without a deploy. Regression-check with
    # backend/tests/run_woo_responsibility_eval.py (ownership phase).
    ENABLE_WOO_OWNERSHIP_GATE: bool = True
    # Detection v2.9 — Ownership Tag. The MAIN detection prompt (not only the standalone
    # Gate C call) answers project_label / project_owner / user_is_owner /
    # ownership_confidence on EVERY atomic, user commitments included, so a rich-context
    # INBOUND email seeds the per-counterparty ownership cache before a later low-signal
    # outbound reply ("go ahead") has to ask. One flag gates BOTH emission (prompt block)
    # and consumption (assess_atomic_ownership trusts the tag / seeded slot; the standalone
    # Gate C LLM call stays the cold-cache fallback). Dark until
    # run_woo_responsibility_eval.py's "Gate C via detection" phase passes. Flip False to
    # roll back — seeded slots age out via WOO_RESPONSIBILITY_CACHE_DAYS.
    ENABLE_DETECTION_OWNERSHIP_TAG: bool = False
    # The detection-emitted tag is trusted (and cached) only at/above this confidence;
    # a weaker tag falls through to the standalone Gate C call exactly as today, so a
    # fail-open "true @ 0.3" from a quote-stripped reply never shadows stronger evidence.
    # 0.8, not 0.75 (Sep 22 2026): the prompt tells the model 0.75 is its FLOOR for
    # answering user_is_owner=false, so a tag at exactly 0.75 is the least-sure "not
    # owner" it can give — and since Gate C now hides on that verdict (own asks included)
    # a knife-edge tag gets the org-chart second opinion instead of deciding. Real prod
    # not-owner tags run 0.85-0.9.
    DETECTION_OWNERSHIP_TRUST_MIN: float = 0.8

    # Completion Detection (V1) — feature flag for Ch2/Ch3 auto-close.
    # Ch1 (manual) always on. Off in tests by default.
    ENABLE_COMPLETION_DETECTION: bool = True
    # Ch2 outbound completion: when False, sends where EVERY recipient is on the user's
    # org domain are skipped (the V1 internal-only skip). Default True so internal-only
    # replies are classified too — needed for users whose work is mostly internal (their
    # commitments otherwise never auto-complete via email).
    # Trade-off: one extra Gemini classifier call per internal reply that has a matching
    # open commitment.
    COMPLETION_CH2_INCLUDE_INTERNAL: bool = True
    # Threshold above which a classifier hit auto-closes the commitment.
    COMPLETION_THRESHOLD_HIGH: float = 0.85
    # Threshold above which a classifier hit surfaces a confirm prompt.
    COMPLETION_THRESHOLD_MEDIUM: float = 0.65
    # Threshold delta applied for commitments flagged is_vague (lowers both
    # high/medium thresholds, since vague commitments have wider fulfillment
    # surface form — spec §Edge Cases / Implicit fulfillment).
    COMPLETION_VAGUE_DELTA: float = 0.10

    # Completion — "no longer needed" (moot) detection: on an INBOUND counterparty reply
    # that says the deliverable is cancelled / no longer needed ("we no longer need X from
    # you", "please disregard"), auto-close the user's commitment as moot (NOT fulfilled).
    # Piggybacks the Ch3 completion classifier (adds a cancellation_confidence output, no
    # extra call); routed only for channel=inbound_implicit. Ships DARK — new detection
    # signal with false-positive risk (a real ask silently closed); enable only after the
    # labeled eval (backend/tests/run_completion_cancellation_eval.py) passes.
    ENABLE_COMPLETION_CANCELLATION: bool = False
    COMPLETION_CANCELLATION_THRESHOLD: float = 0.85
    # Completion by SOMEONE ELSE in the thread (Oct 24 bug round, ticket 1): Ch3 also judges a
    # same-thread inbound email from a sender who is neither the user nor one of the commitment's
    # holders ("Hi Nikolay, attached is the quote" from the user's colleague). Third-party hits
    # never auto-close — confirm prompt only, closure_reason completed_by_other on confirm. Capped
    # per inbound message (Gemini spend). Ships DARK: enable after
    # backend/tests/run_completion_third_party_eval.py passes.
    ENABLE_COMPLETION_THIRD_PARTY: bool = False
    COMPLETION_THIRD_PARTY_MAX_CANDIDATES: int = 5
    # Waiting-on side: a delivery by someone acting for the counterparty (a colleague / assistant on
    # the thread, not a listed holder) may close the dependency — review card at most, never an
    # auto-close. Listed holders (primary + extraHolders) keep the normal routing.
    ENABLE_COUNTERPARTY_ACTING_FOR: bool = False
    # When 2+ open commitments to the same recipient both score high, only
    # auto-close the top one if its margin over second-place exceeds this.
    COMPLETION_TIEBREAK_MARGIN: float = 0.10
    # Location scoping (spec §User Commitment Detection): completion detection only
    # evaluates an un-accepted "suggested" commitment when the triggering email is in
    # ITS OWN thread. Out-of-thread activity may complete ACCEPTED commitments only —
    # stops the "alien, un-verifiable completed item" produced by a same-counterparty
    # reply in an unrelated thread. Applies to Ch2 (outbound) + Ch3 (inbound). Default ON.
    ENABLE_COMPLETION_THREAD_SCOPING: bool = True
    # Shared Undo / timeout window (Feedback Signal Standards — single shared constant,
    # 24h at launch). Used by Commitment Completion Detection (auto-close undo),
    # Counterparty Commitment Detection (auto-action + closure undo cascade), Counterparty
    # Commitment Completion Detection (auto-close + cascade undo), and Follow-up Execution
    # (mark-sent timeout). Tune here; propagates to all consumers.
    # `COMPLETION_UNDO_WINDOW_HOURS` remains as a back-compat property alias (see below).
    UNDO_WINDOW_HOURS: int = 24
    # Rollout 06 — v14 sidebar cards + dashboard detail panel. Gates the display
    # enrichment (holder/owner, area, project due, subtasks, thread count), the
    # Commitment→Task field sync on PATCH, and the new endpoints
    # (PATCH /commitments/{id}/people, GET /commitments/{id}/display,
    # POST /feedback/field-change), which 404 while OFF. On by default since 06 P10;
    # `false` is the kill switch (the flag goes away with P11).
    ENABLE_UI_V14: bool = True
    # Rollout 06 — the sidebar's "Checking…" strip. The scan loops set a 180 s Redis
    # marker per thread while they work on a message; thread-context gains a
    # `detection` field and GET /gmail/detection-status serves polling. Separate
    # flag because it writes Redis from the scan worker's hot path. On by default
    # since 06 P10; `false` is the kill switch.
    ENABLE_DETECTION_STATUS: bool = True
    # Feedback tracker New limit (dashboard-only notifier): a ticket may sit in New until
    # the end of the Nth weekday after its creation day (UTC). Replaced the 96h rule.
    FEEDBACK_NEW_LIMIT_WORKDAYS: int = 2
    # A ticket in Discuss without a target date is overdue this many weekdays after it
    # entered Discuss ("needs discussion" is a need, not a wait for the meeting).
    FEEDBACK_DISCUSS_LIMIT_WORKDAYS: int = 3
    # Default "Review on" date for a ticket moved to Long Term (days from the move).
    FEEDBACK_LONG_TERM_REVIEW_DAYS: int = 30
    # New-limit clock start. Rows created BEFORE this instant (the backlog at cutover) carry
    # no New limit and are not counted, so the dashboard does not open red on deploy day.
    # Set it to the deploy timestamp (ISO 8601, e.g. 2026-09-16T00:00:00+00:00); None = every
    # open row is on the clock.
    FEEDBACK_SLA_START_AT: Optional[datetime] = None
    # Who may open the team feedback dashboard (it shows every user's feedback).
    # Comma-separated user ids (users.id). Empty = nobody. Ids, not emails: an email is
    # only as trustworthy as its registration, an id is assigned by us.
    FEEDBACK_TEAM_USER_IDS: str = ""
    # Spec decision 003: edits only become tickets when the user flags them ("Togi should
    # have known this"). Off until the extension ships the flag icon, so edits don't
    # silently stop reaching the board. Unflagged edits are still stored as test data.
    FEEDBACK_EDIT_FLAG_REQUIRED: bool = False
    # Ticket attachments (screenshots / recordings) on local disk: a Docker volume in
    # prod (docker-compose.prod.yml `feedback_uploads`). nginx client_max_body_size must
    # stay above FEEDBACK_UPLOAD_MAX_MB.
    FEEDBACK_UPLOAD_DIR: str = "uploads/feedback"
    FEEDBACK_UPLOAD_MAX_MB: int = 20  # screenshots + short clips; longer issues get a call
    # SEC-6 retention (decision 001). `purge_expired_content` runs daily on beat.
    # OFF by default: founders keep the history until the windows are decided (2026-11-04,
    # decision 001 is pending). The first run deletes historical content irreversibly
    # (~11.5k of 13.9k prod prompts), so take an encrypted backup before setting it true.
    RETENTION_PURGE_ENABLED: bool = False
    RETENTION_PROMPT_DAYS: int = 30        # model_invocations promptText/responseText -> NULL
    RETENTION_TRANSCRIPT_DAYS: int = 7     # meetings_processed.transcript -> NULL
    RETENTION_FOLLOWUP_DRAFT_DAYS: int = 30  # rejected/sent followup_drafts -> deleted
    RETENTION_AGENT_CHAT_DAYS: int = 30    # agent_chat_messages (+ actions, empty sessions) -> deleted
    RETENTION_BATCH_SIZE: int = 500        # rows per UPDATE/DELETE so big tables are not locked
    # Low-confidence counterparty closure suggestion expiry (Spec 4) — a
    # closure_pending_review reverts to current after this many days without action.
    CLOSURE_PENDING_EXPIRY_DAYS: int = 7
    # Pending confirm-prompts expire this many days after they were
    # generated, even if the user never opens the triggering email.
    COMPLETION_PROMPT_EXPIRY_DAYS: int = 5
    # Pending confirm-prompts expire this many days after the user FIRST
    # viewed them (opened the triggering email) without acting. The earlier
    # of the two thresholds wins.
    COMPLETION_PROMPT_VIEWED_EXPIRY_DAYS: int = 2
    # Max concurrent LLM classifier calls per per-email scan (Ch2/Ch3 fan-out).
    COMPLETION_CLASSIFIER_CONCURRENCY: int = 5

    # === Counterparty Commitment Detection (Spec A) ===
    # Per-record evaluation: max records batched into one LLM call. Records over this
    # cap are skipped (low-relevance records are also skipped — see relevanceTier filter).
    COUNTERPARTY_EVAL_BATCH_CAP: int = 15
    # Coverage Gate confidence threshold. Below threshold → default 'captured' (don't run new-record eval).
    COVERAGE_GATE_THRESHOLD: float = 0.65
    # Per-record auto-update threshold (high). Below → soft confirmation (medium) or no change.
    COUNTERPARTY_UPDATE_THRESHOLD_HIGH: float = 0.85
    COUNTERPARTY_UPDATE_THRESHOLD_MEDIUM: float = 0.65
    # New record evaluation: stricter — high confidence required on BOTH actor AND action.
    COUNTERPARTY_NEW_RECORD_THRESHOLD: float = 0.85
    # Decay: days since last engagement (confirm/edit/dismiss) at which a medium_active
    # record decays to low_relevance.
    COUNTERPARTY_DECAY_DAYS: int = 14
    # Reactivation window: closed contexts within this many days are reactivated on inbound.
    # Beyond this, a new soft-linked context is created instead.
    CONTEXT_REACTIVATION_DAYS: int = 90

    # === Counterparty Commitment Prioritization (Spec B v8) ===
    # Low-urgency suppression threshold (composite score). Items below this collapse
    # into the "Tracked but not urgent" section.
    PRIORITIZATION_LOW_URGENCY_THRESHOLD: float = 40.0
    # Trajectory drift caps (v8 §4).
    TRAJECTORY_DRIFT_MAX_BUSINESS_DAY_BUMP: int = 10
    TRAJECTORY_DRIFT_MAX_NUDGE_BUMP: int = 15
    TRAJECTORY_NUDGE_PER_FAILURE_BUMP: int = 5

    # System cadence defaults (business days) by context type. Used as fallback when
    # no user/account/context-level override is set. Editable per-user via cadence settings.
    CADENCE_DEFAULT_DEAL: int = 3              # active sales deal
    CADENCE_DEFAULT_PROJECT: int = 5           # partner / non-customer
    CADENCE_DEFAULT_PROGRAM: int = 7           # procurement / legal long-cycle
    CADENCE_DEFAULT_INTERNAL: int = 2          # internal cross-functional

    # Manual entry duplication-check threshold (action similarity).
    # 0.70 = first-pass tunable; embedding-based check is future work.
    DUPLICATION_SIMILARITY_THRESHOLD: float = 0.70

    # === Follow-up Execution (Spec 5) ===
    # Staleness: a dependency open this many days with no thread activity gets a one-time
    # validation prompt before its first auto-draft (Feedback Signal Standards: 30d).
    STALENESS_THRESHOLD_DAYS: int = 30
    # Post-send reset progression (business days) by prior follow-up count: 1st→3, 2nd→5, 3rd+→7.
    FOLLOWUP_RESET_BUSINESS_DAYS: list[int] = [3, 5, 7]
    # Manual follow-up (user sent their own) always resets the clock to this many business days.
    FOLLOWUP_MANUAL_RESET_BUSINESS_DAYS: int = 3
    # Snooze options (hours) offered on "Not ready to follow up yet".
    FOLLOWUP_SNOOZE_HOURS: list[int] = [24, 48, 168]   # 24h / 48h / 1 week
    # Reject cooldown (hours) — "Follow-up silenced" window for non-snooze rejects.
    FOLLOWUP_REJECT_COOLDOWN_HOURS: int = 24
    # Thread-history floor for the draft briefing (last N messages).
    FOLLOWUP_THREAD_FLOOR: int = 10

    @property
    def COMPLETION_UNDO_WINDOW_HOURS(self) -> int:
        """Deprecated alias for the shared UNDO_WINDOW_HOURS (Feedback Signal Standards)."""
        return self.UNDO_WINDOW_HOURS

    @property
    def extension_ids(self) -> frozenset:
        return frozenset(e.strip() for e in self.EXTENSION_IDS.split(",") if e.strip())

    @property
    def feedback_team_user_ids(self) -> frozenset:
        """FEEDBACK_TEAM_USER_IDS parsed: lowercased user ids."""
        return frozenset(e.strip().lower() for e in self.FEEDBACK_TEAM_USER_IDS.split(",") if e.strip())

    @model_validator(mode="after")
    def _strong_jwt_secret_in_production(self) -> "Settings":
        """Fail at startup, not after a forged token, on a short or template JWT secret."""
        if self.ENVIRONMENT != "production":
            return self
        secret = self.JWT_SECRET.strip()
        if len(secret) < MIN_JWT_SECRET_LENGTH:
            raise ValueError(f"JWT_SECRET must be at least {MIN_JWT_SECRET_LENGTH} characters in production")
        lowered = secret.lower()
        if any(marker in lowered for marker in JWT_SECRET_PLACEHOLDERS):
            raise ValueError("JWT_SECRET is a placeholder value; generate one with: openssl rand -hex 32")
        return self

    @model_validator(mode="after")
    def _verification_needs_mail(self) -> "Settings":
        """Enforcing verification without a way to send the link would lock out every new user."""
        if self.REQUIRE_EMAIL_VERIFICATION and self.ENVIRONMENT == "production" \
                and not (self.SMTP_HOST and self.EMAIL_FROM):
            raise ValueError("REQUIRE_EMAIL_VERIFICATION needs SMTP_HOST and EMAIL_FROM")
        return self

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore"
    )


# Global settings instance
settings = Settings()
