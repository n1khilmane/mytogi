"""HTTP client for Togi backend REST APIs."""
import httpx
import structlog
from typing import Optional

from app.config import settings

logger = structlog.get_logger()

TIMEOUT = httpx.Timeout(30.0)


async def _get_client(auth_token: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=settings.TOGI_BACKEND_URL,
        headers={"Authorization": f"Bearer {auth_token}"},
        timeout=TIMEOUT,
    )


async def get_tasks(
    auth_token: str,
    user_id: str,
    status: Optional[str] = None,
    deal_id: Optional[str] = None,
    title_search: Optional[str] = None,
    limit: int = 20,
    db=None,
) -> list[dict]:
    async with await _get_client(auth_token) as client:
        resp = await client.get("/api/tasks/")
        resp.raise_for_status()
        tasks = resp.json()

    # Client-side filtering (backend doesn't support query params for these)
    if status:
        tasks = [t for t in tasks if t.get("status") == status]
    if deal_id:
        tasks = [t for t in tasks if t.get("dealId") == deal_id]
    if title_search:
        q = title_search.lower()
        tasks = [t for t in tasks if q in (t.get("title") or "").lower()]
    tasks = tasks[:int(limit)]

    # Enrich email-sourced tasks with the actual Gmail threadId from thread_summaries.
    # sourceRef holds the email subject (may have Re:/Fwd: prefix); normalize before matching.
    if db and tasks:
        import re as _re
        from sqlalchemy import text

        def _normalize(subject: str) -> str:
            return _re.sub(r'^(Re|Fwd|Fw)\s*:\s*', '', subject or '', flags=_re.IGNORECASE).strip()

        email_tasks = [t for t in tasks if t.get("source") == "email" and t.get("sourceRef")]
        if email_tasks:
            normalized_subjects = list({_normalize(t["sourceRef"]) for t in email_tasks})
            rows = db.execute(
                text("""
                    SELECT subject, "threadId"
                    FROM thread_summaries
                    WHERE "userId" = :user_id
                      AND REGEXP_REPLACE(subject, '^(Re|Fwd|Fw)\\s*:\\s*', '', 'gi') = ANY(:subjects)
                    ORDER BY "lastMessageAt" DESC NULLS LAST
                """),
                {"user_id": user_id, "subjects": normalized_subjects},
            ).fetchall()
            # Map normalized subject → most recent threadId
            norm_to_thread: dict = {}
            for subject, thread_id in rows:
                norm = _normalize(subject)
                if norm not in norm_to_thread:
                    norm_to_thread[norm] = thread_id
            for t in email_tasks:
                t["gmailThreadId"] = norm_to_thread.get(_normalize(t["sourceRef"]))

    return tasks


async def get_suggestions(auth_token: str) -> list[dict]:
    async with await _get_client(auth_token) as client:
        resp = await client.get("/api/suggestions")
        resp.raise_for_status()
        return resp.json()


async def get_deal_context(user_id: str, deal_id: str, db=None) -> Optional[dict]:
    """Fetch the user's deal context directly from shared database."""
    if db is None:
        return None

    from sqlalchemy import text
    result = db.execute(
        text("""
            SELECT id, "dealId", "dealName", "dealValue", "dealStage",
                   probability, snapshot, "snapshotVersion", "tokenCount",
                   "lastActivityAt", "createdAt", "updatedAt"
            FROM deal_contexts WHERE "userId" = :user_id AND "dealId" = :deal_id
        """),
        {"user_id": user_id, "deal_id": deal_id},
    ).fetchone()

    if not result:
        return None

    return {
        "id": str(result[0]),
        "dealId": result[1],
        "dealName": result[2],
        "dealValue": result[3],
        "dealStage": result[4],
        "probability": result[5],
        "snapshot": result[6],
        "snapshotVersion": result[7],
        "tokenCount": result[8],
        "lastActivityAt": str(result[9]) if result[9] else None,
    }


async def search_deals(
    user_id: str,
    query: str,
    db=None,
    limit: int = 10,
) -> list[dict]:
    """Search deal contexts by name for a specific user."""
    if db is None:
        return []

    from sqlalchemy import text
    results = db.execute(
        text("""
            SELECT id, "dealId", "dealName", "dealValue", "dealStage",
                   probability, "lastActivityAt"
            FROM deal_contexts
            WHERE "userId" = :user_id AND "dealName" ILIKE :q
            ORDER BY "lastActivityAt" DESC NULLS LAST
            LIMIT :limit
        """),
        {"user_id": user_id, "q": f"%{query}%", "limit": limit},
    ).fetchall()

    return [
        {
            "dealId": r[1],
            "dealName": r[2],
            "dealValue": r[3],
            "dealStage": r[4],
            "probability": r[5],
            "lastActivityAt": str(r[6]) if r[6] else None,
        }
        for r in results
    ]


async def search_contacts(
    user_id: str,
    query: str,
    deal_id: Optional[str] = None,
    db=None,
) -> list[dict]:
    """Search the user's contacts from shared database."""
    if db is None:
        return []

    from sqlalchemy import text
    sql = """
        SELECT id, email, name, company, title, "inferredRole",
               "powerLevel", sentiment, "lastContactAt", "totalInteractions", "dealId"
        FROM contacts
        WHERE "userId" = :user_id AND (name ILIKE :q OR email ILIKE :q OR company ILIKE :q)
    """
    params = {"user_id": user_id, "q": f"%{query}%"}

    if deal_id:
        sql += ' AND "dealId" = :deal_id'
        params["deal_id"] = deal_id

    sql += " LIMIT 20"

    results = db.execute(text(sql), params).fetchall()
    return [
        {
            "id": str(r[0]),
            "email": r[1],
            "name": r[2],
            "company": r[3],
            "title": r[4],
            "inferredRole": r[5],
            "powerLevel": r[6],
            "sentiment": r[7],
            "lastContactAt": str(r[8]) if r[8] else None,
            "totalInteractions": r[9],
            "dealId": r[10],
        }
        for r in results
    ]


async def get_thread_summary(user_id: str, thread_id: str, db=None) -> Optional[dict]:
    """Fetch the user's thread summary from shared database."""
    if db is None:
        return None

    from sqlalchemy import text
    result = db.execute(
        text("""
            SELECT id, "threadId", subject, summary, "pendingAction",
                   status, participants, "lastMessageAt"
            FROM thread_summaries WHERE "userId" = :user_id AND "threadId" = :thread_id
        """),
        {"user_id": user_id, "thread_id": thread_id},
    ).fetchone()

    if not result:
        return None

    return {
        "id": str(result[0]),
        "threadId": result[1],
        "subject": result[2],
        "summary": result[3],
        "pendingAction": result[4],
        "status": result[5],
        "participants": result[6],
        "lastMessageAt": str(result[7]) if result[7] else None,
    }
