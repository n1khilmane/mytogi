"""Worker heartbeat file that replaces the `celery inspect ping` healthchecks."""
import time

from app.jobs import celery_app as ca


def test_worker_ready_starts_touching_the_heartbeat_file(tmp_path, monkeypatch):
    path = tmp_path / "hb"
    monkeypatch.setenv("CELERY_HEARTBEAT_FILE", str(path))
    ca._start_heartbeat(sender=None)
    deadline = time.time() + 3
    while not path.exists() and time.time() < deadline:
        time.sleep(0.05)
    assert path.exists()


def test_heartbeat_interval_is_under_the_healthcheck_window():
    # compose: healthy while the file is younger than 120 s
    assert ca.HEARTBEAT_INTERVAL_SECONDS * 2 < 120
