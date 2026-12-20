"""SEC-14: CSP report-uri collector logs violations without query strings and is per-IP limited."""
import json

from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from app.main import app
from tests.test_nginx_security_headers import _directive, _header

client = TestClient(app)
HEADERS = {"Content-Type": "application/csp-report"}


def _report(**fields):
    return json.dumps({"csp-report": {
        "document-uri": "https://app.togi.example/dashboard?token=SECRET#frag",
        "effective-directive": "script-src-elem",
        "blocked-uri": "https://evil.example/x.js?email=a@b.com",
        **fields,
    }})


def test_report_logged_without_query_or_fragment():
    with capture_logs() as logs:
        r = client.post("/api/csp-report", content=_report(), headers=HEADERS)
    assert r.status_code == 204
    (log,) = [e for e in logs if e["event"] == "csp_violation"]
    assert log["directive"] == "script-src-elem"
    assert log["blocked"] == "https://evil.example/x.js"
    assert log["document"] == "https://app.togi.example/dashboard"
    assert "SECRET" not in json.dumps(logs) and "a@b.com" not in json.dumps(logs)


def test_keyword_blocked_uri_passes_through():
    with capture_logs() as logs:
        client.post("/api/csp-report", content=_report(**{"blocked-uri": "inline"}), headers=HEADERS)
    assert [e["blocked"] for e in logs if e["event"] == "csp_violation"] == ["inline"]


def test_garbage_and_oversized_bodies_are_accepted_but_not_logged():
    with capture_logs() as logs:
        assert client.post("/api/csp-report", content=b"not json", headers=HEADERS).status_code == 204
        assert client.post("/api/csp-report", content=b"[1, 2]", headers=HEADERS).status_code == 204
        big = _report(**{"script-sample": "x" * 10_000})
        assert client.post("/api/csp-report", content=big, headers=HEADERS).status_code == 204
    assert not [e for e in logs if e["event"] == "csp_violation"]


def test_rate_limited_per_ip():
    codes = [client.post("/api/csp-report", content=_report(), headers=HEADERS).status_code for _ in range(61)]
    assert codes[:60] == [204] * 60 and codes[60] == 429


def test_report_only_policy_points_at_collector():
    assert _directive(_header("Content-Security-Policy-Report-Only"), "report-uri") == ["/api/csp-report"]
