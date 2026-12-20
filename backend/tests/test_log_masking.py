"""SEC-21: logs carry ids, and a structlog processor masks any email that slips through."""
import pathlib

import structlog

from app.utils import mask_emails


def test_masks_event_text_and_values():
    out = mask_emails(None, "info", {
        "event": "skip mail from jane.doe@acme.com",
        "sender": "Bob <bob@x.io>",
        "n": 3,
        "nested": {"to": ["a@b.co", "plain"]},
        "error": "403 for user@gmail.com",
    })
    assert out["event"] == "skip mail from j***@acme.com"
    assert out["sender"] == "Bob <b***@x.io>"
    assert out["n"] == 3
    assert out["nested"] == {"to": ["a***@b.co", "plain"]}
    assert out["error"] == "403 for u***@gmail.com"


def test_leaves_non_email_text_alone():
    ev = {"event": "scan done", "user_id": "5ec1a7e0-0000", "note": "handle @mention and a@b"}
    assert mask_emails(None, "info", ev) == ev


def test_processor_is_last_before_renderer():
    procs = structlog.get_config()["processors"]
    assert procs[-2] is mask_emails and isinstance(procs[-1], structlog.processors.JSONRenderer)


def test_app_and_worker_entrypoints_configure_masking():
    """Both the API and the Celery worker import app.utils, which configures structlog."""
    root = pathlib.Path(__file__).resolve().parent.parent / "app"
    assert "from app.utils import mask_emails" in (root / "main.py").read_text(encoding="utf-8")
    assert "from app.utils import mask_emails" in (root / "jobs" / "celery_app.py").read_text(encoding="utf-8")


def test_scan_worker_log_calls_do_not_carry_addresses():
    """The scan worker used to log sender_email / from_address / subject in its log calls."""
    import re
    root = pathlib.Path(__file__).resolve().parent.parent / "app"
    for rel in ("services/gmail/gmail.py", "services/detection/kill_filter.py",
                "services/detection/commitment_detector.py", "services/intelligence/state_extractor.py"):
        src = (root / rel).read_text(encoding="utf-8")
        for call in re.findall(r"logger\.\w+\((?:[^()]|\([^()]*\))*\)", src):
            # subjects and LLM response previews are email content too
            assert not re.search(r"\b(sender_email|from_address|subject|preview)=", call), call


def test_mask_value_keeps_namedtuples_and_skips_strings_without_at():
    from collections import namedtuple

    from app.utils import _mask_value
    Pt = namedtuple("Pt", "a b")
    p = Pt("x", "y")
    assert _mask_value(p) is p
    assert _mask_value(("jane@acme.com",)) == ("j***@acme.com",)
    long = "a" * 50000
    assert _mask_value(long) is long
