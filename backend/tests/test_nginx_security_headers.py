"""SEC-14: CSP rollout. Enforced policy unchanged, stricter Report-Only candidate, headers survive nested add_header."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SNIPPET = ROOT / "nginx" / "snippets" / "security-headers.conf"
SITE = ROOT / "nginx" / "conf.d" / "togi.conf"

pytestmark = pytest.mark.skipif(not SNIPPET.exists(), reason="repo root files not in image")


def _header(name):
    m = re.search(rf'add_header {name} "([^"]*)" always;', SNIPPET.read_text())
    assert m, name
    return m.group(1)


def _directive(policy, name):
    for part in policy.split(";"):
        tokens = part.split()
        if tokens and tokens[0] == name:
            return tokens[1:]
    return None


def test_report_only_policy_is_strict():
    p = _header("Content-Security-Policy-Report-Only")
    # no unsafe-inline / unsafe-eval: Vite emits no inline scripts
    assert _directive(p, "script-src") == ["'self'"]
    assert _directive(p, "connect-src") == ["'self'", "wss://app.togi.example"]
    assert _directive(p, "object-src") == ["'none'"]
    assert _directive(p, "base-uri") == ["'self'"]


def test_enforced_policy_still_present_so_prod_cannot_break():
    p = _header("Content-Security-Policy")
    assert "'unsafe-eval'" in _directive(p, "script-src")


def test_snippet_has_all_security_headers():
    for h in ("Strict-Transport-Security", "X-Frame-Options", "X-Content-Type-Options", "Referrer-Policy"):
        _header(h)


def test_every_location_with_add_header_includes_snippet():
    text = SITE.read_text()
    assert re.search(r"^    include /etc/nginx/snippets/security-headers.conf;", text, re.M)
    # nested locations that declare add_header drop inherited ones: each must re-include.
    blocks = re.findall(r"location [^{]+\{([^{}]*)\}", text)
    assert blocks
    for body in blocks:
        if "add_header" in body:
            assert "security-headers.conf" in body, body


def test_no_inline_scripts_in_html_source():
    html = (ROOT / "index.html").read_text()
    for m in re.finditer(r"<script\b([^>]*)>", html):
        assert "src=" in m.group(1), "inline script would need a CSP hash"
