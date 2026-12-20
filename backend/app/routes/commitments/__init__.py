"""Commitments routes — split into domain modules; assembled in original
registration order (FastAPI matches routes in registration order, so the
include order below IS behavior — do not reorder).
"""
from fastapi import APIRouter

from app.routes.commitments import core, lifecycle, meta, people, split_merge, waiting_on
from app.routes.commitments._shared import (
    _build_reasoning_summary,
    _plan_waiting_on_merge,
    _resolve_source_processed_ids,
    _signal_source_to_task_source,
)

router = APIRouter()
router.include_router(core.router)
router.include_router(people.router)  # rollout 06, 404s while ENABLE_UI_V14 is off
router.include_router(lifecycle.router)
router.include_router(waiting_on.router)
router.include_router(split_merge.router)
router.include_router(meta.router)

__all__ = [
    "router",
    "_build_reasoning_summary",
    "_plan_waiting_on_merge",
    "_resolve_source_processed_ids",
    "_signal_source_to_task_source",
]
