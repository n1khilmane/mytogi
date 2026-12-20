"""CSP violation collector (SEC-14).

The Report-Only policy in nginx/snippets/security-headers.conf sends `report-uri /api/csp-report`,
so violations land in the api logs as `csp_violation` instead of only in each viewer's console.
Unauthenticated (browsers send no credentials), rate-limited per IP, body capped. URIs are
logged without query string or fragment, which can carry tokens or email addresses.
"""
import json
from urllib.parse import urlsplit

import structlog
from fastapi import APIRouter, Request, Response

from app.ratelimit import limiter

logger = structlog.get_logger()
router = APIRouter()

MAX_BODY = 8 * 1024
CSP_REPORT_LIMIT = "60/minute"


def _strip(uri) -> str:
    """Scheme, host and path only; keywords like `inline` or `eval` pass through."""
    if not isinstance(uri, str):
        return ""
    parts = urlsplit(uri[:500])
    if not parts.scheme or not parts.netloc:
        return uri[:50]
    return f"{parts.scheme}://{parts.netloc}{parts.path}"


@router.post("/csp-report", status_code=204)
@limiter.limit(CSP_REPORT_LIMIT)
async def csp_report(request: Request) -> Response:
    body = await request.body()
    report = {}
    if len(body) <= MAX_BODY:
        try:
            report = json.loads(body).get("csp-report") or {}
        except (ValueError, AttributeError):
            report = {}
    if isinstance(report, dict) and report:
        logger.warning(
            "csp_violation",
            directive=str(report.get("effective-directive") or report.get("violated-directive") or "")[:100],
            blocked=_strip(report.get("blocked-uri")),
            document=_strip(report.get("document-uri")),
            source=_strip(report.get("source-file")),
            line=report.get("line-number") if isinstance(report.get("line-number"), int) else None,
        )
    return Response(status_code=204)
