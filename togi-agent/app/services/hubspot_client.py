"""HubSpot CRM API client for deal management, notes, contacts, and tasks."""
import time
import structlog
from typing import Optional
from sqlalchemy import text
import httpx

from app.crypto import decrypt_secret
from app.config import settings

logger = structlog.get_logger()

HUBSPOT_BASE = settings.HUBSPOT_API_URL

# HubSpot v4 association type IDs
ASSOC_DEAL_NOTE = 214
ASSOC_CONTACT_NOTE = 202
ASSOC_DEAL_TASK = 216
ASSOC_CONTACT_TASK = 204

# Allowlisted deal properties for updates
DEAL_PROPERTY_ALLOWLIST = {"amount", "closedate", "dealname", "description", "hs_next_step"}


def _get_hubspot_api_key(user_id: str, db) -> Optional[str]:
    """Read HubSpot API key from User table. Returns None if not configured."""
    result = db.execute(
        text('SELECT "hubspotApiKey" FROM users WHERE id = :user_id'),
        {"user_id": user_id},
    ).fetchone()

    if not result or not result[0]:
        return None
    return decrypt_secret(result[0])


def _not_connected_error() -> dict:
    return {"error": "HubSpot is not connected. Go to Settings to add your API key."}


async def _handle_response(resp: httpx.Response, context: str) -> dict:
    """Handle non-2xx HubSpot API responses."""
    if resp.status_code == 401:
        return {"error": "HubSpot API key is invalid or expired. Update it in Settings."}
    if resp.status_code == 403:
        return {"error": "HubSpot API key lacks required scopes. Ensure crm.objects.* scopes are enabled in your Private App."}
    if resp.status_code == 404:
        return {"error": f"{context} not found in HubSpot."}
    if resp.status_code == 429:
        return {"error": "HubSpot rate limit reached. Try again in a moment."}

    try:
        body = resp.json()
        msg = body.get("message", resp.text[:200])
    except Exception:
        msg = resp.text[:200]
    return {"error": f"HubSpot API error ({resp.status_code}): {msg}"}


async def _associate(client: httpx.AsyncClient, from_type: str, from_id: str,
                     to_type: str, to_id: str, assoc_type_id: int) -> None:
    """Create an association between two HubSpot objects."""
    url = f"{HUBSPOT_BASE}/crm/v4/objects/{from_type}/{from_id}/associations/{to_type}/{to_id}"
    resp = await client.put(url, json=[{
        "associationCategory": "HUBSPOT_DEFINED",
        "associationTypeId": assoc_type_id,
    }])
    if resp.status_code >= 400:
        logger.warning("hubspot_association_failed", from_type=from_type, from_id=from_id,
                        to_type=to_type, to_id=to_id, status=resp.status_code)


# --- Public API functions ---

async def get_deal(user_id: str, deal_id: str, db) -> dict:
    """Fetch live deal details from HubSpot."""
    api_key = _get_hubspot_api_key(user_id, db)
    if not api_key:
        return _not_connected_error()

    properties = "dealname,amount,dealstage,closedate,pipeline,hubspot_owner_id,hs_lastmodifieddate"

    async with httpx.AsyncClient(
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=30.0,
    ) as client:
        resp = await client.get(
            f"{HUBSPOT_BASE}/crm/v3/objects/deals/{deal_id}",
            params={"properties": properties},
        )
        if resp.status_code != 200:
            return await _handle_response(resp, f"Deal {deal_id}")

        data = resp.json()
        props = data.get("properties", {})

        return {
            "dealId": deal_id,
            "dealName": props.get("dealname"),
            "amount": props.get("amount"),
            "stage": props.get("dealstage"),
            "closeDate": props.get("closedate"),
            "pipeline": props.get("pipeline"),
            "owner": props.get("hubspot_owner_id"),
            "lastModified": props.get("hs_lastmodifieddate"),
        }


async def get_pipeline_stages(user_id: str, db) -> list[dict]:
    """Fetch all deal pipelines and their stages."""
    api_key = _get_hubspot_api_key(user_id, db)
    if not api_key:
        return [_not_connected_error()]

    async with httpx.AsyncClient(
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=30.0,
    ) as client:
        resp = await client.get(f"{HUBSPOT_BASE}/crm/v3/pipelines/deals")
        if resp.status_code != 200:
            return [await _handle_response(resp, "Pipelines")]

        pipelines = resp.json().get("results", [])
        return [
            {
                "pipelineId": p["id"],
                "pipelineName": p.get("label", p["id"]),
                "stages": [
                    {"stageId": s["id"], "label": s.get("label", s["id"])}
                    for s in p.get("stages", [])
                ],
            }
            for p in pipelines
        ]


async def update_deal_stage(user_id: str, deal_id: str, stage_name: str, db) -> dict:
    """Move a deal to a new pipeline stage by human-readable name."""
    api_key = _get_hubspot_api_key(user_id, db)
    if not api_key:
        return _not_connected_error()

    async with httpx.AsyncClient(
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=30.0,
    ) as client:
        # 1. Get current deal to find its pipeline
        deal_resp = await client.get(
            f"{HUBSPOT_BASE}/crm/v3/objects/deals/{deal_id}",
            params={"properties": "dealstage,pipeline"},
        )
        if deal_resp.status_code != 200:
            return await _handle_response(deal_resp, f"Deal {deal_id}")

        deal_props = deal_resp.json().get("properties", {})
        current_pipeline = deal_props.get("pipeline", "default")
        current_stage = deal_props.get("dealstage")

        # 2. Get pipeline stages
        pipe_resp = await client.get(f"{HUBSPOT_BASE}/crm/v3/pipelines/deals/{current_pipeline}")
        if pipe_resp.status_code != 200:
            return await _handle_response(pipe_resp, f"Pipeline {current_pipeline}")

        stages = pipe_resp.json().get("stages", [])
        stage_map = {s.get("label", "").lower(): s for s in stages}

        # 3. Match stage name (case-insensitive, partial match)
        target = stage_name.lower().strip()
        exact_match = stage_map.get(target)
        if exact_match:
            matched_stage = exact_match
        else:
            # Partial match
            partial = [s for label, s in stage_map.items() if target in label]
            if len(partial) == 1:
                matched_stage = partial[0]
            elif len(partial) > 1:
                return {
                    "error": f"Multiple stages match '{stage_name}'. Did you mean one of these?",
                    "available_stages": [s.get("label") for s in partial],
                }
            else:
                return {
                    "error": f"Stage '{stage_name}' not found.",
                    "available_stages": [s.get("label") for s in stages],
                }

        # 4. Find current stage label for the response
        current_stage_label = current_stage
        for s in stages:
            if s["id"] == current_stage:
                current_stage_label = s.get("label", current_stage)
                break

        # 5. Update deal
        update_resp = await client.patch(
            f"{HUBSPOT_BASE}/crm/v3/objects/deals/{deal_id}",
            json={"properties": {"dealstage": matched_stage["id"]}},
        )
        if update_resp.status_code != 200:
            return await _handle_response(update_resp, "Deal stage update")

        return {
            "dealId": deal_id,
            "previousStage": current_stage_label,
            "newStage": matched_stage.get("label"),
        }


async def update_deal_properties(user_id: str, deal_id: str, properties: dict, db) -> dict:
    """Update deal properties (allowlisted fields only)."""
    api_key = _get_hubspot_api_key(user_id, db)
    if not api_key:
        return _not_connected_error()

    # Filter to allowlisted properties
    filtered = {k: v for k, v in properties.items() if k in DEAL_PROPERTY_ALLOWLIST}
    if not filtered:
        return {"error": f"No valid properties to update. Allowed: {', '.join(sorted(DEAL_PROPERTY_ALLOWLIST))}"}

    async with httpx.AsyncClient(
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=30.0,
    ) as client:
        resp = await client.patch(
            f"{HUBSPOT_BASE}/crm/v3/objects/deals/{deal_id}",
            json={"properties": filtered},
        )
        if resp.status_code != 200:
            return await _handle_response(resp, f"Deal {deal_id} update")

        return {"dealId": deal_id, "updatedProperties": filtered}


async def create_note(user_id: str, body: str, deal_id: Optional[str],
                      contact_id: Optional[str], db) -> dict:
    """Create a note in HubSpot, associated with a deal and/or contact."""
    api_key = _get_hubspot_api_key(user_id, db)
    if not api_key:
        return _not_connected_error()

    if not deal_id and not contact_id:
        return {"error": "At least one of deal_id or contact_id must be provided."}

    timestamp = str(int(time.time() * 1000))

    async with httpx.AsyncClient(
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=30.0,
    ) as client:
        # Create the note
        resp = await client.post(
            f"{HUBSPOT_BASE}/crm/v3/objects/notes",
            json={"properties": {"hs_note_body": body, "hs_timestamp": timestamp}},
        )
        if resp.status_code not in (200, 201):
            return await _handle_response(resp, "Note creation")

        note_id = resp.json().get("id")

        # Associate with deal
        if deal_id:
            await _associate(client, "notes", note_id, "deals", deal_id, ASSOC_DEAL_NOTE)

        # Associate with contact
        if contact_id:
            await _associate(client, "notes", note_id, "contacts", contact_id, ASSOC_CONTACT_NOTE)

        return {
            "noteId": note_id,
            "associatedDealId": deal_id,
            "associatedContactId": contact_id,
        }


async def create_contact(user_id: str, email: str, firstname: Optional[str],
                          lastname: Optional[str], company: Optional[str],
                          phone: Optional[str], jobtitle: Optional[str], db) -> dict:
    """Create a new contact in HubSpot."""
    api_key = _get_hubspot_api_key(user_id, db)
    if not api_key:
        return _not_connected_error()

    props = {"email": email}
    if firstname:
        props["firstname"] = firstname
    if lastname:
        props["lastname"] = lastname
    if company:
        props["company"] = company
    if phone:
        props["phone"] = phone
    if jobtitle:
        props["jobtitle"] = jobtitle

    async with httpx.AsyncClient(
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=30.0,
    ) as client:
        resp = await client.post(
            f"{HUBSPOT_BASE}/crm/v3/objects/contacts",
            json={"properties": props},
        )

        # Handle 409 conflict (contact already exists)
        if resp.status_code == 409:
            return {"error": f"A contact with email {email} already exists in HubSpot."}

        if resp.status_code not in (200, 201):
            return await _handle_response(resp, "Contact creation")

        data = resp.json()
        created_props = data.get("properties", {})
        return {
            "contactId": data.get("id"),
            "email": created_props.get("email"),
            "firstname": created_props.get("firstname"),
            "lastname": created_props.get("lastname"),
        }


async def create_task(user_id: str, subject: str, body: str, due_date: Optional[str],
                       priority: str, deal_id: Optional[str],
                       contact_id: Optional[str], db) -> dict:
    """Create a follow-up task in HubSpot linked to a deal or contact."""
    api_key = _get_hubspot_api_key(user_id, db)
    if not api_key:
        return _not_connected_error()

    # Map priority
    priority_map = {"HIGH": "HIGH", "MEDIUM": "MEDIUM", "LOW": "LOW"}
    hs_priority = priority_map.get(priority.upper(), "MEDIUM")

    # HubSpot uses hs_timestamp as the task date — set to due_date if provided, else now
    if due_date:
        from datetime import datetime as _dt
        try:
            dt = _dt.strptime(due_date, "%Y-%m-%d")
            timestamp = str(int(dt.timestamp() * 1000))
        except ValueError:
            timestamp = str(int(time.time() * 1000))
    else:
        timestamp = str(int(time.time() * 1000))

    props = {
        "hs_task_subject": subject,
        "hs_task_body": body,
        "hs_task_status": "NOT_STARTED",
        "hs_timestamp": timestamp,
        "hs_task_priority": hs_priority,
    }

    async with httpx.AsyncClient(
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=30.0,
    ) as client:
        resp = await client.post(
            f"{HUBSPOT_BASE}/crm/v3/objects/tasks",
            json={"properties": props},
        )
        if resp.status_code not in (200, 201):
            return await _handle_response(resp, "Task creation")

        task_id = resp.json().get("id")

        # Associate with deal
        if deal_id:
            await _associate(client, "tasks", task_id, "deals", deal_id, ASSOC_DEAL_TASK)

        # Associate with contact
        if contact_id:
            await _associate(client, "tasks", task_id, "contacts", contact_id, ASSOC_CONTACT_TASK)

        return {
            "taskId": task_id,
            "subject": subject,
            "dueDate": due_date,
            "associatedDealId": deal_id,
            "associatedContactId": contact_id,
        }
