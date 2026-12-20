"""Approval-time validation of user edits to a proposed tool call.

Edits may only change the content fields of a proposal (per-tool allowlist below), must keep
each value's type, and must not smuggle extra mail headers into a draft. Targets (deal_id,
contact_id, thread_id) are never editable: the user approved acting on THAT record
(security audit 2026-10-30)."""

EDITABLE_ARGS = {
    "draft_email": {"to", "subject", "body"},
    "update_deal_stage": {"stage_name"},
    "update_deal_properties": {"properties"},
    "log_crm_note": {"body"},
    "create_crm_contact": {"email", "firstname", "lastname", "company", "phone", "jobtitle"},
    "create_crm_task": {"subject", "body", "due_date", "priority"},
}

# Draft arguments that become RFC 5322 headers: CR/LF would add headers (e.g. Bcc).
HEADER_ARGS = {"draft_email": {"to", "subject"}}


class ApprovalError(ValueError):
    """Edits that cannot be applied to the approved action."""


def has_newline(value) -> bool:
    items = value if isinstance(value, list) else [value]
    return any(isinstance(v, str) and ("\r" in v or "\n" in v) for v in items)


def merge_edits(tool_name: str, proposed: dict, edits: dict | None) -> dict:
    """Return proposed args with `edits` applied, or raise ApprovalError."""
    merged = dict(proposed)
    allowed = EDITABLE_ARGS.get(tool_name, set())
    for key, value in (edits or {}).items():
        if key not in allowed or key not in proposed:
            raise ApprovalError(f"argument '{key}' cannot be edited")
        if type(value) is not type(proposed[key]):
            raise ApprovalError(f"argument '{key}' must keep its type")
        merged[key] = value
    for key in HEADER_ARGS.get(tool_name, ()):
        if key in merged and has_newline(merged[key]):
            raise ApprovalError(f"argument '{key}' must be a single line")
    return merged
