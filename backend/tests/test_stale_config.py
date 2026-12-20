"""SEC-20 / SEC-22: root .env is not tracked; Sentry stays uninitialised until PII scrubbing exists."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.skipif(shutil.which("git") is None or not (ROOT / ".git").exists(), reason="no git checkout")
def test_root_env_is_not_tracked_and_is_ignored():
    tracked = subprocess.run(
        ["git", "ls-files", ".env"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()
    assert tracked == ""
    ignored = subprocess.run(["git", "check-ignore", ".env"], cwd=ROOT, capture_output=True, text=True)
    assert ignored.returncode == 0


def test_sentry_not_initialised_without_scrubbing():
    # If this fails, someone wired Sentry: set send_default_pii=False,
    # include_local_variables=False and a before_send that masks emails, then update this test.
    files = list((Path(__file__).resolve().parents[1] / "app").rglob("*.py"))
    assert len(files) > 10, "scanned no app files: the path is wrong, the check would pass vacuously"
    for path in files:
        src = path.read_text(encoding="utf-8")
        assert "sentry_sdk.init" not in src and "from sentry_sdk import" not in src, path
