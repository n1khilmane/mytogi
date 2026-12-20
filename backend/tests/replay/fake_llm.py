"""Recorded-response dispatcher standing in for gemini._generate.

Patches the module-local `_generate` name in each detection module (they import
it by value, so patching gemini itself would be a no-op). MOCK_GEMINI stays
False so ModelInvocation capture still runs.

Dispatch rules:
- detect_commitments: queued per mode (normal / counterparty / outbound_delegation),
  disambiguated by the unique instruction-block fingerprints in the prompt.
- counterparty_evaluator multiplexes 3 call sites through one _generate — the
  prompt's distinctive section headers identify which.
- state_extractor runs on every email but is out of scope — always neutral.
- A call with no recording raises by default (scenario is incomplete) unless the
  scenario allows benign no-op defaults for the counterparty sites.
"""
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Optional

from app.services.ai.invocation_capture import GenerateResult

NEUTRAL_STATE_EXTRACT = '{"snapshotDelta": {}, "threadSummary": null, "pendingAction": null}'

NOOP_RESPONSES = {
    "counterparty_evaluator.per_record": '{"decisions": []}',
    "counterparty_evaluator.coverage_gate": '{"decision": "captured", "confidence": 0.9, "reasoning": "noop"}',
    "counterparty_evaluator.responsibility_gate": '{"decision": "user", "confidence": 0.9, "reasoning": "noop"}',
    "detect_completion": '{"match_confidence": 0.0, "coverage": "none", "reasoning": "noop"}',
}


@dataclass
class RecordedCall:
    call_site: str
    response_text: str
    mode: Optional[str] = None
    prompt_version: Optional[str] = None


def _detect_mode(prompt: str) -> str:
    if "OUTBOUND DELEGATION MODE" in prompt:
        return "outbound_delegation"
    if "COUNTERPARTY DETECTION MODE" in prompt:
        return "counterparty"
    return "normal"


def _counterparty_site(prompt: str) -> str:
    if "Responsibility Gate" in prompt or "ultimately responsible" in prompt:
        return "counterparty_evaluator.responsibility_gate"
    if "Coverage Gate" in prompt or "CURRENT COUNTERPARTY RECORDS" in prompt:
        return "counterparty_evaluator.coverage_gate"
    return "counterparty_evaluator.per_record"


class ScenarioDispatcher:
    def __init__(self, llm_calls, allow_noop_defaults: bool = True):
        self._queues = defaultdict(deque)
        self._allow_noop = allow_noop_defaults
        self.served = []  # (call_site, mode) log for post-run assertions
        for call in llm_calls:
            recorded = RecordedCall(
                call_site=call["call_site"],
                response_text=call["response_text"],
                mode=call.get("mode"),
                prompt_version=call.get("prompt_version"),
            )
            self._queues[recorded.call_site].append(recorded)

    def pop(self, call_site: str, prompt: str) -> GenerateResult:
        queue = self._queues.get(call_site)
        match = None
        if queue:
            if call_site == "detect_commitments":
                mode = _detect_mode(prompt)
                match = next((c for c in queue if (c.mode or "normal") == mode), None)
                if match is not None:
                    queue.remove(match)
            else:
                match = queue.popleft()
        if match is None:
            if self._allow_noop and call_site in NOOP_RESPONSES:
                self.served.append((call_site, "noop"))
                return GenerateResult(text=NOOP_RESPONSES[call_site], latency_ms=1,
                                      model_name="fixture-noop")
            raise AssertionError(
                f"No recorded response for call_site={call_site!r} "
                f"(mode={_detect_mode(prompt) if call_site == 'detect_commitments' else '-'}) — "
                "add an llm_calls entry to the scenario fixture"
            )
        self.served.append((call_site, match.mode or "-"))
        return GenerateResult(text=match.response_text, latency_ms=1, model_name="fixture-replay")

    def unconsumed(self):
        return {site: len(q) for site, q in self._queues.items() if q}


def patch_all(monkeypatch, dispatcher: ScenarioDispatcher) -> None:
    def _make(site):
        def fake_generate(prompt, model_name=None):
            return dispatcher.pop(site, prompt)
        return fake_generate

    monkeypatch.setattr(
        "app.services.detection.commitment_detector._generate", _make("detect_commitments")
    )
    monkeypatch.setattr(
        "app.services.detection.completion_detector._generate", _make("detect_completion")
    )

    def counterparty_generate(prompt, model_name=None):
        return dispatcher.pop(_counterparty_site(prompt), prompt)

    monkeypatch.setattr(
        "app.services.detection.counterparty_evaluator._generate", counterparty_generate
    )
    monkeypatch.setattr(
        "app.services.intelligence.state_extractor._generate",
        lambda prompt, model_name=None: GenerateResult(
            text=NEUTRAL_STATE_EXTRACT, latency_ms=1, model_name="fixture-neutral"
        ),
    )
    # description_synthesizer (composition) also calls the LLM; a deterministic
    # fallback keeps composed descriptions stable without a per-scenario recording.
    try:
        from app.services.detection.description_synthesizer import DescriptionResult

        monkeypatch.setattr(
            "app.services.detection.description_synthesizer.synthesize_description",
            lambda db, user_id, atomics, counterparty_name, composed_type, framing="user": DescriptionResult(
                description="; ".join(a.title or a.description for a in atomics)[:200] or "Composed",
                source="fallback",
                model_name="fixture-replay",
            ),
        )
    except ImportError:
        pass
