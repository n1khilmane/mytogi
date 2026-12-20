"""SEC-7: CI deploys as a restricted user, and the host hardening files say what the spec requires."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HOST = ROOT / "scripts" / "host"
WORKFLOWS = ROOT / ".github" / "workflows"

pytestmark = pytest.mark.skipif(not HOST.exists(), reason="repo root files not in image")


def test_no_workflow_ssh_as_root():
    for wf in WORKFLOWS.glob("*.yml"):
        assert "root@" not in wf.read_text(), wf.name


def test_frontend_deploy_uses_deploy_user_with_default():
    text = (WORKFLOWS / "frontend-ci.yml").read_text()
    assert "secrets.DEPLOY_USER || 'deploy'" in text


def test_sshd_dropin_directives():
    text = (HOST / "sshd-hardening.conf").read_text()
    assert "PermitRootLogin @PERMIT_ROOT_LOGIN@" in text
    assert "X11Forwarding no" in text
    assert "MaxAuthTries 5" in text


def test_apply_sshd_guards_root_lockout():
    text = (HOST / "apply-sshd.sh").read_text()
    assert "prohibit-password|no" in text
    assert "requires --admin" in text and "sshd -t" in text


def test_deploy_user_key_is_forced_to_rrsync_write_only():
    text = (HOST / "create-deploy-user.sh").read_text()
    assert 'command="%s -wo %s"' in text
    assert "DIST=/opt/togi/togi/dist" in text
    assert "restrict," in text


def test_fail2ban_and_autoreboot():
    assert "[sshd]" in (HOST / "fail2ban-sshd.local").read_text()
    assert "enabled  = true" in (HOST / "fail2ban-sshd.local").read_text()
    apt = (HOST / "52togi-unattended-upgrades").read_text()
    assert 'Automatic-Reboot "true"' in apt and "Automatic-Reboot-Time" in apt


@pytest.mark.skipif(shutil.which("bash") is None, reason="no bash")
@pytest.mark.parametrize("script", ["apply-sshd.sh", "create-deploy-user.sh"])
def test_scripts_parse(script):
    subprocess.run(["bash", "-n", str(HOST / script)], check=True)
