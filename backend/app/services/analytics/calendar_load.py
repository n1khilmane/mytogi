"""Meeting hours per day for the Analytics load chart (docs/specs/analytics/spec.md).

Reads the user's primary Google Calendar with the existing `calendar.readonly` scope.
Counted: timed events (not all-day), not marked free ("transparent"), not declined by the
user. Each event is clipped to the local day it falls on. Cached in Redis for 30 minutes;
every failure returns None so the chart falls back to task hours only.
"""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.models import User
from app.utils import get_logger

logger = get_logger()

CACHE_TTL_SECONDS = 30 * 60


def hours_by_day(events: List[dict], tz: ZoneInfo, start: date, end: date, user_email: str) -> Dict[date, float]:
    """Pure: Google Calendar `events.list` items → {local date: hours} for start <= day < end."""
    out: Dict[date, float] = {}
    me = (user_email or "").lower()
    for ev in events:
        if ev.get("status") == "cancelled" or ev.get("transparency") == "transparent":
            continue
        s, e = (ev.get("start") or {}).get("dateTime"), (ev.get("end") or {}).get("dateTime")
        if not s or not e:
            continue  # all-day event
        if any((a.get("self") or (a.get("email") or "").lower() == me) and a.get("responseStatus") == "declined"
               for a in ev.get("attendees") or []):
            continue
        try:
            a = datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(tz)
            b = datetime.fromisoformat(e.replace("Z", "+00:00")).astimezone(tz)
        except ValueError:
            continue
        d = a.date()
        while d <= b.date():
            if start <= d < end:
                lo = max(a, datetime.combine(d, time.min, tzinfo=tz))
                hi = min(b, datetime.combine(d + timedelta(days=1), time.min, tzinfo=tz))
                if hi > lo:
                    out[d] = out.get(d, 0.0) + (hi - lo).total_seconds() / 3600
            d += timedelta(days=1)
    return out


def _cache_key(user: User, start: date, tz: ZoneInfo) -> str:
    return f"analytics:meetings:{user.id}:{start.isoformat()}:{tz}"


def _cache_get(key: str) -> Optional[Dict[date, float]]:
    try:
        from app.redis_client import get_redis
        raw = get_redis().get(key)
        if raw:
            return {date.fromisoformat(k): v for k, v in json.loads(raw).items()}
    except Exception:  # noqa: BLE001 — cache is best-effort
        pass
    return None


def _cache_set(key: str, value: Dict[date, float]) -> None:
    try:
        from app.redis_client import get_redis
        get_redis().setex(key, CACHE_TTL_SECONDS, json.dumps({k.isoformat(): v for k, v in value.items()}))
    except Exception:  # noqa: BLE001
        pass


async def meeting_hours(db: Session, user: User, tz: ZoneInfo, start: date, end: date) -> Optional[Dict[date, float]]:
    """{local date: meeting hours} for start <= day < end, or None when the calendar can't be read."""
    if not user.googleAccessToken:
        return None
    key = _cache_key(user, start, tz)
    cached = _cache_get(key)
    if cached is not None:
        return cached
    try:
        from app.services.meetings.meetings import get_calendar_service
        calendar = await get_calendar_service(user, db)
        t_min = datetime.combine(start, time.min, tzinfo=tz).isoformat()
        t_max = datetime.combine(end, time.min, tzinfo=tz).isoformat()
        response = await run_in_threadpool(
            calendar.events().list(
                calendarId="primary", timeMin=t_min, timeMax=t_max,
                singleEvents=True, orderBy="startTime", maxResults=250,
            ).execute
        )
    except Exception as exc:  # noqa: BLE001 — fail soft: chart shows task hours only
        logger.warning("analytics_calendar_unavailable", user_id=str(user.id), error=str(exc)[:200])
        return None
    result = hours_by_day(response.get("items", []), tz, start, end, user.email)
    _cache_set(key, result)
    return result
