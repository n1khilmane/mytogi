"""Legacy AI suggestion routes — all endpoints return HTTP 410 Gone.

The legacy `AISuggestion` pipeline has been retired. All client surfaces
(React web app, Chrome extension) now use `/api/commitments/*`. Existing
historical `AISuggestion` rows remain in the DB (preserved for feedback
audit). This router exists only to return a clear 410 with a pointer to
the replacement endpoint, so any unmigrated client surfaces fail loudly
instead of silently returning empty data.
"""
import structlog
from fastapi import APIRouter, HTTPException, status

logger = structlog.get_logger()
router = APIRouter()


_GONE_DETAIL = "Endpoint deprecated. Use /api/commitments/* instead."
_GONE_HEADERS = {
    "Deprecation": "true",
    "Sunset": "2026-04-27",
    "Link": '</api/commitments/>; rel="successor-version"',
}


def _gone() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_410_GONE,
        detail=_GONE_DETAIL,
        headers=_GONE_HEADERS,
    )


@router.get("/")
async def get_suggestions_gone():
    raise _gone()


@router.post("/{suggestion_id}/accept")
async def accept_suggestion_gone(suggestion_id: str):
    raise _gone()


@router.post("/{suggestion_id}/dismiss")
async def dismiss_suggestion_gone(suggestion_id: str):
    raise _gone()


@router.post("/reorder")
async def reorder_suggestions_gone():
    raise _gone()
