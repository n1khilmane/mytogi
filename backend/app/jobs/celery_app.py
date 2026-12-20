"""Celery application configuration."""
import os
import threading
import time
from pathlib import Path

import structlog
from celery import Celery
from celery.schedules import crontab
from celery.signals import worker_ready

from app.config import settings
from app.utils import mask_emails  # noqa: F401  (importing app.utils configures structlog with the email mask)

logger = structlog.get_logger()

# Create Celery app
celery_app = Celery(
    'togi',
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
    include=['app.jobs.tasks', 'app.jobs.architecture']
)

# Celery configuration
celery_app.conf.update(
    task_serializer='json',
    accept_content=['json'],
    result_serializer='json',
    timezone='UTC',
    enable_utc=True,
    task_track_started=True,
    task_time_limit=30 * 60,  # 30 minutes max
    task_soft_time_limit=25 * 60,  # 25 minutes soft limit
    worker_prefetch_multiplier=1,
    # Default one slot per worker. The legacy all-users `scan_emails` task must not
    # overlap itself (global Redis lock); with ENABLE_SCAN_FANOUT each `scan_user`
    # task holds a per-user lock instead, so the scan worker can run
    # `--concurrency N` (CLI overrides this value) without cross-user overlap.
    worker_concurrency=1,
    worker_max_tasks_per_child=1000,
    beat_scheduler='celery.beat.Scheduler',  # in-memory; schedule is defined in code
    # Queues (rollout 04 phase 2). Per-user `scan_user` tasks go to `scan`; every
    # other task stays on Celery's default `celery` queue, so a worker started
    # without `-Q` behaves exactly as before the fan-out. Workers that should also
    # drain per-user scans pass `-Q celery,scan` (single slot) or a dedicated
    # `-Q scan -c N` worker.
    task_routes={
        'app.jobs.tasks.scan_user': {'queue': 'scan'},
    },
)

# Celery Beat schedule for periodic tasks
celery_app.conf.beat_schedule = {
    'prune-auth-sessions': {
        'task': 'app.jobs.tasks.prune_auth_sessions',
        'schedule': 24 * 3600.0,
    },
    # SEC-6 retention: null expired prompts/transcripts, delete old drafts/agent chat.
    'purge-expired-content': {
        'task': 'app.jobs.tasks.purge_expired_content',
        # Fixed time of day, not an interval: the default beat scheduler keeps no state, so a
        # 24h interval restarts on every beat restart and frequent deploys would starve it.
        'schedule': crontab(hour=3, minute=0),
        'options': {'expires': 6 * 3600.0},
    },
    'scan-emails-all-users': {
        'task': 'app.jobs.tasks.scan_emails',
        'schedule': float(settings.EMAIL_SCAN_INTERVAL_SECONDS),
        # TTL = 3× interval so the task isn't dropped while the worker is finishing a previous scan.
        # The Redis lock in the task itself prevents actual overlapping execution.
        'options': {'expires': settings.EMAIL_SCAN_INTERVAL_SECONDS * 3},
    },
    'scan-meetings-all-users': {
        'task': 'app.jobs.tasks.scan_meetings',
        'schedule': settings.MEETING_SCAN_INTERVAL_MINUTES * 60.0,
        'options': {'expires': settings.MEETING_SCAN_INTERVAL_MINUTES * 60.0},
    },
    'check-followups-all-users': {
        'task': 'app.jobs.tasks.check_followups',
        'schedule': settings.FOLLOWUP_CHECK_INTERVAL_MINUTES * 60.0,
        'options': {'expires': settings.FOLLOWUP_CHECK_INTERVAL_MINUTES * 60.0},
    },
    'sync-gmail-read-state': {
        'task': 'app.jobs.tasks.sync_gmail_read_state',
        'schedule': float(settings.READ_STATE_SYNC_INTERVAL_SECONDS),
        'options': {'expires': settings.READ_STATE_SYNC_INTERVAL_SECONDS * 3},
    },
    'expire-stale-commitments': {
        'task': 'app.jobs.tasks.expire_stale_commitments',
        'schedule': float(settings.SUGGESTION_EXPIRY_INTERVAL_SECONDS),
        'options': {'expires': settings.SUGGESTION_EXPIRY_INTERVAL_SECONDS},
    },
    # Completion Detection: sweep stale confirm-prompts (hard 5d / viewed 2d).
    # Runs every hour so newly-expired prompts are sealed quickly without
    # waiting for a daily cron.
    'expire-completion-prompts': {
        'task': 'app.jobs.tasks.expire_completion_prompts',
        'schedule': 60 * 60.0,
        'options': {'expires': 60 * 60.0},
    },
    # Spec A — periodic re-evaluation of dormant contexts. Runs daily; the task
    # internally skips contexts evaluated within the last 7 days.
    'reevaluate-dormant-contexts': {
        'task': 'app.jobs.tasks.reevaluate_dormant_contexts',
        'schedule': 24 * 60 * 60.0,
        'options': {'expires': 24 * 60 * 60.0},
    },
    # Spec A — decay sweep: demote medium_active records that crossed the 14d
    # engagement gap to low_relevance. Runs daily.
    'decay-unengaged-records': {
        'task': 'app.jobs.tasks.decay_unengaged_records',
        'schedule': 24 * 60 * 60.0,
        'options': {'expires': 24 * 60 * 60.0},
    },
    # Spec 4 — counterparty closure sweep: expire 7d-old closure_pending_review
    # suggestions and seal fulfillment closes past the Undo Window. Hourly so the
    # 24h seal (and prior_undo_count reset) fires promptly.
    'expire-pending-closures': {
        'task': 'app.jobs.tasks.expire_pending_closures',
        'schedule': 60 * 60.0,
        'options': {'expires': 60 * 60.0},
    },
    # Spec 5 — generate follow-up drafts for overdue counterparty deps. Hourly.
    'generate-followup-drafts': {
        'task': 'app.jobs.tasks.generate_followup_drafts',
        'schedule': 60 * 60.0,
        'options': {'expires': 60 * 60.0},
    },
    # Spec 5 — mark-sent seal: detect the user's outbound on awaiting_mark_sent drafts
    # (sent-scan writes EmailProcessed every 15s) and seal / timeout. Every minute.
    'seal-followup-drafts': {
        'task': 'app.jobs.tasks.seal_followup_drafts',
        'schedule': 60.0,
        'options': {'expires': 120.0},
    },
}

if not settings.ENABLE_SCAN_FANOUT:
    # Incremental sent-folder scan (sender_reply_history refresh). Tight cadence so
    # the Ch2 outbound-match closure fires within ~15s. With ENABLE_SCAN_FANOUT this
    # work runs inside each user's `scan_user` task, so the entry is dropped.
    celery_app.conf.beat_schedule['scan-sent-emails'] = {
        'task': 'app.jobs.tasks.scan_sent_emails',
        'schedule': 15.0,
        'options': {'expires': 45.0},
    }

if settings.ARCHITECTURE_SHADOW_ENABLED:
    # Project Architecture shadow mode — populates new tables only; see app/jobs/architecture.py.
    celery_app.conf.beat_schedule['architecture-sync-people'] = {
        'task': 'app.jobs.architecture.sync_people',
        'schedule': 6 * 3600.0,
        # Own queue so a long shadow run never delays live tasks; consume with -Q architecture.
        'options': {'expires': 3600.0, 'queue': 'architecture'},
    }
    celery_app.conf.beat_schedule['architecture-project-commitments'] = {
        'task': 'app.jobs.architecture.project_commitments',
        'schedule': 600.0,
        'options': {'expires': 600.0, 'queue': 'architecture'},
    }
    if settings.ARCHITECTURE_CLASSIFIER_ENABLED:
        celery_app.conf.beat_schedule['architecture-classify-commitments'] = {
            'task': 'app.jobs.architecture.classify_commitments',
            'schedule': 3600.0,
            'options': {'expires': 3600.0, 'queue': 'architecture'},
        }


HEARTBEAT_INTERVAL_SECONDS = 30


@worker_ready.connect
def _start_heartbeat(**_):
    """Touch CELERY_HEARTBEAT_FILE (default /tmp/celery-heartbeat) every 30 s from the
    worker's main process. The compose healthchecks stat that file; they used to run
    `celery inspect ping`, which booted a full Python+Celery process (~100 MB, whole app
    import) every 60 s per worker. Proves the main process is alive, not the broker
    round-trip — accepted on a 2 GB box."""
    path = Path(os.environ.get("CELERY_HEARTBEAT_FILE", "/tmp/celery-heartbeat"))

    def _loop():
        while True:
            try:
                path.touch()
            except OSError as e:  # noqa: PERF203
                logger.warning("celery_heartbeat_touch_failed", path=str(path), error=str(e))
            time.sleep(HEARTBEAT_INTERVAL_SECONDS)

    threading.Thread(target=_loop, name="celery-heartbeat", daemon=True).start()


@celery_app.task(bind=True)
def debug_task(self):
    """Debug task for testing Celery."""
    logger.info(f'Request: {self.request!r}')
    return 'Celery is working!'
