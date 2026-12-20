"""L1 pipeline replay: real scan_emails_for_user + fake Gmail + recorded LLM
responses → assert DB end-state.

Scenarios live in tests/fixtures/replay/<flow>/<scenario_id>.json, generated
from prod-harvested golden manifests (scripts/harvest/manifest_to_replay_fixture.py)
or hand-written. Each pins pipeline BEHAVIOR for one real email: kill-filter
verdict, detection routing, post-processing, persistence.
"""
import asyncio
import glob
import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
SCENARIO_FILES = sorted(
    glob.glob(str(BACKEND_DIR / "tests" / "fixtures" / "replay" / "**" / "*.json"), recursive=True)
)


def _route_fixtures_available() -> bool:
    try:
        from tests import conftest  # type: ignore[import-not-found]
    except Exception:
        return False
    return all(hasattr(conftest, name) for name in ("client", "db_session", "test_user"))


pytestmark = pytest.mark.skipif(
    not _route_fixtures_available(),
    reason="Replay tests require DB fixtures in tests/conftest.py",
)


class FakeRedis:
    """The scan only uses the per-email failure counter — dict-backed is plenty."""

    def __init__(self):
        self._data = {}

    def get(self, key):
        return self._data.get(key)

    def set(self, key, value, ex=None):
        self._data[key] = value

    def incr(self, key):
        self._data[key] = int(self._data.get(key) or 0) + 1
        return self._data[key]

    def expire(self, key, seconds):
        return True

    def delete(self, *keys):
        for key in keys:
            self._data.pop(key, None)


def _apply_flags(monkeypatch, flags: dict):
    from app.config import settings

    for flag, value in (flags or {}).items():
        assert hasattr(settings, flag), f"unknown settings flag {flag!r} in scenario"
        monkeypatch.setattr(settings, flag, value)


def _assert_expected(db_session, user, scenario):
    from app.models import Commitment, EmailProcessed

    expected = scenario.get("expected") or {}
    message_id = scenario["gmail_message"]["id"]

    ep_expect = expected.get("email_processed")
    if ep_expect is not None:
        email_row = db_session.query(EmailProcessed).filter(
            EmailProcessed.userId == user.id,
            EmailProcessed.emailId == message_id,
        ).one_or_none()
        assert email_row is not None, "no EmailProcessed row written"
        if "killFilterPassed" in ep_expect:
            assert email_row.killFilterPassed == ep_expect["killFilterPassed"], (
                f"killFilterPassed={email_row.killFilterPassed} "
                f"(rule={email_row.killFilterRule}) expected {ep_expect['killFilterPassed']}"
            )
        if "killFilterRule" in ep_expect:
            assert email_row.killFilterRule == ep_expect["killFilterRule"]

    commitments = db_session.query(Commitment).filter(Commitment.userId == user.id).all()

    min_by_class = expected.get("min_commitments_by_class")
    if min_by_class is not None:
        counts = {}
        for commitment in commitments:
            key = commitment.outputClass.value
            counts[key] = counts.get(key, 0) + 1
        for output_class, minimum in min_by_class.items():
            assert counts.get(output_class, 0) >= minimum, (
                f"expected >= {minimum} {output_class} commitments, got {counts} "
                f"(all: {[(c.title, c.outputClass.value) for c in commitments]})"
            )

    if "commitment_count" in expected:
        assert len(commitments) == expected["commitment_count"], (
            f"expected exactly {expected['commitment_count']} commitments, "
            f"got {[(c.title, c.outputClass.value) for c in commitments]}"
        )

    for matcher in expected.get("commitments", []):
        candidates = commitments
        if "output_class" in matcher:
            candidates = [c for c in candidates if c.outputClass.value == matcher["output_class"]]
        if "title_contains" in matcher:
            needle = matcher["title_contains"].lower()
            candidates = [
                c for c in candidates
                if needle in (c.title or "").lower() or needle in (c.description or "").lower()
            ]
        if "status" in matcher:
            candidates = [c for c in candidates if c.status.value == matcher["status"]]
        assert candidates, f"no commitment matched {matcher}"


def _run_scenario(scenario_path, db_session, monkeypatch):
    from app.services.gmail.gmail import scan_emails_for_user
    from tests.factories import make_user
    from tests.replay.fake_gmail import FakeGmailService
    from tests.replay.fake_llm import ScenarioDispatcher, patch_all

    scenario = json.loads(Path(scenario_path).read_text(encoding="utf-8"))
    _apply_flags(monkeypatch, scenario.get("flags"))

    user_spec = scenario["user"]
    user = make_user(
        db_session,
        email=user_spec["email"],
        org_domains=user_spec.get("org_domains"),
        settings={"org_domains": user_spec.get("org_domains") or []},
    )

    seed = scenario.get("seed") or {}
    for sender_domain in seed.get("sender_reply_history") or []:
        from app.models import SenderReplyHistory

        db_session.add(SenderReplyHistory(userId=user.id, senderDomain=sender_domain))
    db_session.commit()

    fake_gmail = FakeGmailService(
        inbox=[scenario["gmail_message"]] if scenario.get("gmail_message") else [],
        sent=scenario.get("sent_messages") or [],
    )
    monkeypatch.setattr(
        "app.services.gmail.gmail.get_gmail_service", AsyncMock(return_value=fake_gmail)
    )

    import app.services.gmail.gmail as gmail_module
    monkeypatch.setattr(gmail_module, "get_redis", lambda: FakeRedis())

    dispatcher = ScenarioDispatcher(
        scenario.get("llm_calls") or [],
        allow_noop_defaults=scenario.get("allow_noop_defaults", True),
    )
    patch_all(monkeypatch, dispatcher)

    asyncio.run(scan_emails_for_user(str(user.id), db_session))

    _assert_expected(db_session, user, scenario)
    return dispatcher


@pytest.mark.parametrize("scenario_path", SCENARIO_FILES, ids=lambda p: Path(p).stem)
def test_pipeline_replay(scenario_path, db_session, monkeypatch):
    _run_scenario(scenario_path, db_session, monkeypatch)


@pytest.mark.skipif(not SCENARIO_FILES, reason="no replay scenarios generated yet")
def test_replay_consumes_recorded_detection():
    """Meta-check: every scenario provides at least its detection recording —
    guards against fixtures that silently no-op everything."""
    for path in SCENARIO_FILES:
        scenario = json.loads(Path(path).read_text(encoding="utf-8"))
        call_sites = {c["call_site"] for c in scenario.get("llm_calls") or []}
        assert call_sites, f"{Path(path).name} has no recorded llm_calls"
