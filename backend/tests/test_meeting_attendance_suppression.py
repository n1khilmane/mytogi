"""Meeting-attendance suppression (Maya/mpg counterparty + Jordan/calendar-invite user).

Verifies the deterministic classifier used by the post-processor to drop atomics whose
action is merely "attend/join a meeting/call" — on BOTH sides:
  - counterparty: "waiting on {X} to attend a meeting" (§ Waiting On Others noise), and
  - user_commitment: "Attend meeting with {X}" (the noise a Google Calendar invite makes
    under § Your Commitments).
Genuine prep-work deliverables ("prepare/send/review … for the meeting") use non-attendance
verbs and must survive. Pure-function tests (no DB) over the regex helper.
"""
from app.services.detection.commitment_detector import DetectedCommitment
from app.services.detection.post_processor import _is_meeting_attendance


def _atomic(title: str, description: str = "") -> DetectedCommitment:
    return DetectedCommitment(
        type="dependency",
        direction="received",
        explicit_or_implicit="explicit",
        description=description or title,
        source_text=title,
        title=title,
    )


# --- Should be suppressed (pure attendance noise) ---
SUPPRESS = [
    # user_commitment side — the reported bug (Google Calendar invite → "Your Commitments")
    "Attend meeting with Wei Chen",              # exact screenshot case
    "Attend meeting with Wei Chen by 7/14",
    "Join the call with Wei",
    # counterparty side (pre-existing)
    "Attend meeting by 7/14",
    "Adam Dukehart - Attend meeting",
    "Likai Yang - Attend meeting by 7/14",
    "Join the call to review pricing",
    "Attend the weekly sync",
    "Confirm attendance at the kickoff meeting",
    "Attend demo on Friday",
    "Join the standup",
    "Be present for the 1-on-1",
    # Sep 2026 prod leaks — long verb→noun span + missing nouns
    "Attend the 2pm coffee break with Rafael Costa",
    "Attend SI Global Dashboard Progress Review",
    "Attend the SI Global Dashboard Progress Review meeting on Monday",
    "Join the quarterly town hall",
    "Attend the team retro",
]


# --- Should NOT be suppressed (real deliverables, incl. prep work for a meeting) ---
KEEP = [
    "Send the signed proposal",
    "Provide pricing for TT20",
    "Review the contract and reply",
    "Schedule the meeting",           # scheduling is a real task, not attendance
    "Share meeting notes",            # 'meeting' noun but no attendance verb
    "Attend to the customer's request",  # 'attend to' = handle, no meeting noun nearby
    "Join the partner program",       # 'program' is not a meeting noun
    "Follow up on the meeting action items",
    # Prep work requested for a meeting — must survive (product rule: an invite yields a
    # commitment ONLY when prep is requested). These lead with non-attendance verbs.
    "Prepare the slide deck before the meeting with Wei",
    "Send the pre-read ahead of the call",
    "Review the agenda before the sync",
    "Draft talking points for the demo",
    # Mixed attendance + deliverable — the attendance phrase must not eat a real task
    # (PR-6 review finding: widened regex would have suppressed these).
    "Attend the pricing review and present the updated proposal to Acme",
    "Join the sync and share the Q3 numbers afterwards",
]


def test_meeting_attendance_suppressed():
    for t in SUPPRESS:
        assert _is_meeting_attendance(_atomic(t)) is True, f"expected suppress: {t!r}"


def test_real_deliverables_kept():
    for t in KEEP:
        assert _is_meeting_attendance(_atomic(t)) is False, f"expected keep: {t!r}"


def test_matches_on_description_when_title_blank():
    a = _atomic("", description="waiting on Adam to attend the meeting")
    assert _is_meeting_attendance(a) is True
