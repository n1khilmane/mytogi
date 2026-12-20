"""Pin the harvest prompt-reconstruction parsers against the prompt template frames.

tests/fixtures/golden/prompt_samples.jsonl holds one synthetic prompt per
(callSite, promptVersion) pair. If a detection prompt template changes shape,
this test fails loudly — silent parser drift would corrupt every future golden
harvest. When templates change intentionally: re-run the sample capture (see
scripts/harvest/) and update the parser regexes together.
"""
import json
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from scripts.harvest.reconstruct_body import detect_mode, parse_prompt  # noqa: E402

SAMPLES_PATH = BACKEND_DIR / "tests" / "fixtures" / "golden" / "prompt_samples.jsonl"


def _samples():
    if not SAMPLES_PATH.exists():
        return []
    with SAMPLES_PATH.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


@pytest.mark.parametrize(
    "sample", _samples(),
    ids=lambda s: f"{s['callSite']}:{s['promptVersion']}",
)
def test_real_prompt_reconstructs(sample):
    parsed = parse_prompt(sample["callSite"], sample["promptText"])
    assert parsed is not None, (
        f"template drift: {sample['callSite']}/{sample['promptVersion']} no longer "
        "matches its reconstruction regex"
    )
    assert parsed["body"], "reconstructed body is empty"
    assert parsed["subject"] is not None
    assert parsed["from_addr"]


def test_samples_fixture_present_and_covers_all_call_sites():
    samples = _samples()
    assert samples, f"missing fixture {SAMPLES_PATH}"
    call_sites = {s["callSite"] for s in samples}
    assert {"detect_commitments", "detect_completion"} <= call_sites


def test_unknown_call_site_returns_none():
    assert parse_prompt("score_commitment", "whatever") is None


def test_detect_mode_fingerprints():
    assert detect_mode("detect_commitments", "... OUTBOUND DELEGATION MODE ...") == "outbound_delegation"
    assert detect_mode("detect_commitments", "... COUNTERPARTY DETECTION MODE ...") == "counterparty"
    assert detect_mode("detect_commitments", "plain inbound prompt") == "normal"
    assert detect_mode("detect_completion", "anything") is None
