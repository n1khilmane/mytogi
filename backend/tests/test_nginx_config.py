"""Edge config invariants (security audit: XFF rate-limit bypass, /health exposure).

The api trusts X-Forwarded-For from any peer (FORWARDED_ALLOW_IPS=*, port bound to
loopback) and keys rate limits on it, so nginx must overwrite the header with the real
peer address, never append to a client-supplied one."""
import re
from pathlib import Path

import pytest

CONF = Path(__file__).resolve().parents[2] / "nginx" / "conf.d" / "togi.conf"

pytestmark = pytest.mark.skipif(not CONF.exists(), reason="nginx config not in checkout")


def _conf() -> str:
    return CONF.read_text(encoding="utf-8")


def test_xff_is_overwritten_not_appended():
    conf = _conf()
    assert "$proxy_add_x_forwarded_for" not in conf
    assert re.search(r"proxy_set_header X-Forwarded-For \$remote_addr;", conf)


def test_login_and_register_use_login_limit():
    conf = _conf()
    m = re.search(r"location ~ \^/api/auth/\(login\|register\)\$ \{(.*?)\n    \}", conf, re.S)
    assert m, "missing auth location"
    assert "limit_req zone=login_limit" in m.group(1)


def test_only_exact_health_is_public():
    conf = _conf()
    assert "location = /health {" in conf
    assert not re.search(r"location /health\s*\{", conf)
    sub = re.search(r"location /health/ \{(.*?)\}", conf, re.S)
    assert sub and "return 404" in sub.group(1)
