"""SEC-9: prod Redis requires a password and every consumer URL carries it."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "docker-compose.prod.yml"
ENV_EXAMPLE = ROOT / ".env.prod.example"

pytestmark = pytest.mark.skipif(
    not (COMPOSE.exists() and ENV_EXAMPLE.exists()), reason="repo root files not in image"
)


def _redis_service():
    yaml = pytest.importorskip("yaml")
    return yaml.safe_load(COMPOSE.read_text())["services"]["redis"]


def test_redis_starts_with_requirepass_and_refuses_empty_password():
    cmd = " ".join(_redis_service()["command"])
    assert '--requirepass "$$REDIS_PASSWORD"' in cmd
    assert "REDIS_PASSWORD:?" in cmd  # fail closed if unset


def test_redis_gets_password_from_env_prod():
    assert ".env.prod" in _redis_service()["env_file"]


def test_redis_healthcheck_authenticates():
    test = " ".join(_redis_service()["healthcheck"]["test"])
    assert "REDISCLI_AUTH" in test and "PONG" in test


def _env_example():
    out = {}
    for line in ENV_EXAMPLE.read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


@pytest.mark.parametrize("key", ["REDIS_URL", "RATE_LIMIT_STORAGE_URL"])
def test_env_example_redis_urls_carry_password(key):
    env = _env_example()
    assert "REDIS_PASSWORD" in env
    assert env[key].startswith("redis://:") and "@redis:6379/" in env[key]


def test_no_prod_service_overrides_redis_url_without_password():
    # REDIS_URL (broker, backend, socketio) must come only from .env.prod.
    assert "REDIS_URL" not in COMPOSE.read_text()
