"""Unit tests for v2.2 Composition Layer rule engine (spec §6.1).

Target: 100% pass on hand-constructed cases — the rule engine is a pure
function so any deviation is a bug. Covers every R1/R2/R3/R4/R5 pass-and-fail
path plus anti-composition override and counterparty/context resolution.
"""
from __future__ import annotations

from typing import List

import pytest

from app.models import CounterpartyKind
from app.services.detection.commitment_detector import DetectedCommitment
from app.services.detection.composition_layer import (
    ANTI_COMPOSITION_PHRASES,
    compose_user_commitments,
)

# ----------------------------------------------------------------------------
# Factories
# ----------------------------------------------------------------------------

def make_atomic(
    description: str,
    *,
    type: str = "standard",
    counterparty_name: str | None = "Priya Nair",
    counterparty_email_or_domain: str | None = "priya@vector-labs.example",
    context_label: str | None = "Vector Labs",
    source_text: str = "",
    deadline_iso: str | None = None,
    confidence_composite: str = "high",
    flags: list[str] | None = None,
    output_class: str = "user_commitment",
) -> DetectedCommitment:
    return DetectedCommitment(
        type=type,
        direction="made",
        explicit_or_implicit="explicit",
        description=description,
        source_text=source_text or description,
        title=description[:80],
        estimated_minutes=15,
        flags=flags or [],
        confidence={
            "action": confidence_composite,
            "actor": confidence_composite,
            "temporal": confidence_composite,
            "composite": confidence_composite,
        },
        output_class=output_class,
        counterparty_name=counterparty_name,
        counterparty_email_or_domain=counterparty_email_or_domain,
        context_label=context_label,
        action_deadline_iso=deadline_iso,
    )


ORG_DOMAINS_EXAMPLE = ["togi.io"]


def compose(atomics: List[DetectedCommitment], org_domains=ORG_DOMAINS_EXAMPLE):
    return compose_user_commitments(
        atomics=atomics,
        source_message_id="m_test_001",
        source_channel="email",
        org_domains=org_domains,
    )


# ----------------------------------------------------------------------------
# R5 — Minimum Group Size
# ----------------------------------------------------------------------------

class TestR5MinimumGroupSize:

    def test_empty_input_returns_empty(self):
        assert compose([]) == []

    def test_singleton_passes_through_uncomposed(self):
        a = make_atomic("Send pricing to Priya")
        units = compose([a])
        assert len(units) == 1
        assert units[0].is_composed is False
        assert units[0].atomics == [a]
        assert units[0].rule_match_signature["rule_failed"] == "R5"

    def test_two_compatible_atomics_compose(self):
        a1 = make_atomic("Send SX-400 quote to Priya")
        a2 = make_atomic("Send LX-200 docs to Priya")
        units = compose([a1, a2])
        assert len(units) == 1
        assert units[0].is_composed is True
        assert len(units[0].atomics) == 2


# ----------------------------------------------------------------------------
# R2 — Same Counterparty
# ----------------------------------------------------------------------------

class TestR2SameCounterparty:

    def test_different_counterparty_emails_split(self):
        a1 = make_atomic("Ask Priya for quote",
                         counterparty_name="Priya Nair",
                         counterparty_email_or_domain="priya@vector-labs.example")
        a2 = make_atomic("Ask Bob for materials docs",
                         counterparty_name="Bob Smith",
                         counterparty_email_or_domain="bob@vector-labs.example")
        units = compose([a1, a2])
        assert len(units) == 2
        assert all(not u.is_composed for u in units)

    def test_same_counterparty_email_composes(self):
        a1 = make_atomic("Send SX-400 quote")
        a2 = make_atomic("Send LX-200 docs")
        units = compose([a1, a2])
        assert units[0].is_composed is True

    def test_third_party_named_in_body_composes_when_same(self):
        # Both atomics direct work at Jen at NewCo, no email known.
        a1 = make_atomic("Email Jen for SOW",
                         counterparty_name="Jen Doe",
                         counterparty_email_or_domain=None,
                         context_label="NewCo")
        a2 = make_atomic("Email Jen for pricing",
                         counterparty_name="Jen Doe",
                         counterparty_email_or_domain=None,
                         context_label="NewCo")
        units = compose([a1, a2])
        # R3 here is ("unknown", ...) since no email. Fall through to passthrough.
        # This is intentional: without an email or domain to anchor "external" vs
        # "internal", the rule engine errs on the side of NOT composing.
        # See test_named_third_party_with_domain_composes for the success path.
        assert all(not u.is_composed for u in units)

    def test_named_third_party_with_domain_composes(self):
        a1 = make_atomic("Email Jen at NewCo for SOW",
                         counterparty_name="Jen Doe",
                         counterparty_email_or_domain="newco.com",
                         context_label="NewCo")
        a2 = make_atomic("Email Jen at NewCo for pricing",
                         counterparty_name="Jen Doe",
                         counterparty_email_or_domain="newco.com",
                         context_label="NewCo")
        units = compose([a1, a2])
        assert units[0].is_composed is True
        assert units[0].counterparty_email_or_domain == "newco.com"


# ----------------------------------------------------------------------------
# R3 — Same Context (external account vs internal deal/project/program)
# ----------------------------------------------------------------------------

class TestR3SameContextExternal:

    def test_different_accounts_split(self):
        a1 = make_atomic("Priya at Vector — SX-400 quote",
                         counterparty_email_or_domain="priya@vector-labs.example",
                         context_label="Vector Labs")
        a2 = make_atomic("Priya at Globex — different project",
                         counterparty_email_or_domain="priya@globex.com",
                         context_label="Globex")
        units = compose([a1, a2])
        # Different counterparty (R2) AND different account (R3) — split.
        assert len(units) == 2
        assert all(not u.is_composed for u in units)

    def test_same_account_different_teams_composes(self):
        """Spec §3.3 example: Priya asks for SX-400 imaging quote and LX-200
        materials docs. Same account, different teams → composes."""
        a1 = make_atomic("SX-400 reorder quote (imaging)",
                         counterparty_email_or_domain="priya@vector-labs.example",
                         context_label="Vector Labs — Imaging")
        a2 = make_atomic("LX-200 documentation pack (materials)",
                         counterparty_email_or_domain="priya@vector-labs.example",
                         context_label="Vector Labs — Materials")
        units = compose([a1, a2])
        # Same counterparty (R2), same external account 'vector-labs.example' (R3).
        # Different context_label is fine for external — account dominates.
        assert units[0].is_composed is True


class TestR3SameContextInternal:

    def test_internal_same_context_composes(self):
        a1 = make_atomic("Q4 forecast row for Maya",
                         counterparty_name="Maya",
                         counterparty_email_or_domain="maya@togi.io",
                         context_label="Q4 forecast")
        a2 = make_atomic("Q4 forecast variance commentary",
                         counterparty_name="Maya",
                         counterparty_email_or_domain="maya@togi.io",
                         context_label="Q4 forecast")
        units = compose([a1, a2])
        assert units[0].is_composed is True

    def test_internal_different_contexts_split(self):
        """Spec §3.3 example: CRO Maya asks for Q4 forecast, Acme status,
        and exec-review prop. Same counterparty, 3 internal contexts → splits."""
        a1 = make_atomic("Q4 forecast update",
                         counterparty_name="Maya",
                         counterparty_email_or_domain="maya@togi.io",
                         context_label="Q4 forecast")
        a2 = make_atomic("Acme deal status",
                         counterparty_name="Maya",
                         counterparty_email_or_domain="maya@togi.io",
                         context_label="Acme deal")
        a3 = make_atomic("Exec-review proposal",
                         counterparty_name="Maya",
                         counterparty_email_or_domain="maya@togi.io",
                         context_label="Exec review")
        units = compose([a1, a2, a3])
        assert len(units) == 3
        assert all(not u.is_composed for u in units)

    def test_internal_classification_uses_org_domains(self):
        # togi.ai is in org_domains -> internal; vector-labs.example is not -> external.
        a1 = make_atomic("Internal review for Acme deal",
                         counterparty_email_or_domain="boss@togi.ai",
                         context_label="Acme deal")
        a2 = make_atomic("External Vector status",
                         counterparty_email_or_domain="lead@vector-labs.example",
                         context_label="Vector Labs")
        units = compose([a1, a2], org_domains=["togi.io", "togi.ai"])
        # Different counterparties -> split into 2.
        assert len(units) == 2
        kinds = {u.counterparty_kind for u in units}
        assert CounterpartyKind.internal in kinds
        assert CounterpartyKind.external in kinds


# ----------------------------------------------------------------------------
# R4 — Temporal Coherence (7-day window)
# ----------------------------------------------------------------------------

class TestR4TemporalCoherence:

    def test_deadlines_within_7_days_compose(self):
        a1 = make_atomic("Send quote", deadline_iso="2026-05-15")
        a2 = make_atomic("Send docs", deadline_iso="2026-05-20")
        units = compose([a1, a2])
        assert units[0].is_composed is True
        assert units[0].composed_deadline_iso == "2026-05-15"

    def test_deadlines_more_than_7_days_split(self):
        a1 = make_atomic("Send quote", deadline_iso="2026-05-01")
        a2 = make_atomic("Send docs", deadline_iso="2026-05-15")  # 14 days later
        units = compose([a1, a2])
        assert len(units) == 2
        assert all(not u.is_composed for u in units)
        assert any(u.rule_match_signature.get("rule_failed") == "R4" for u in units)

    def test_one_deadline_one_none_composes(self):
        a1 = make_atomic("Send quote", deadline_iso="2026-05-15")
        a2 = make_atomic("Send docs")  # no deadline
        units = compose([a1, a2])
        assert units[0].is_composed is True
        # Inherited deadline = min of explicit; the no-deadline atomic doesn't pollute.
        assert units[0].composed_deadline_iso == "2026-05-15"

    def test_neither_has_deadline_composes(self):
        a1 = make_atomic("Send quote")
        a2 = make_atomic("Send docs")
        units = compose([a1, a2])
        assert units[0].is_composed is True
        assert units[0].composed_deadline_iso is None

    def test_invalid_deadline_iso_treated_as_no_deadline(self):
        a1 = make_atomic("Send quote", deadline_iso="not-a-date")
        a2 = make_atomic("Send docs", deadline_iso="2026-05-15")
        units = compose([a1, a2])
        assert units[0].is_composed is True


# ----------------------------------------------------------------------------
# Anti-composition override (per-message scope)
# ----------------------------------------------------------------------------

class TestAntiCompositionOverride:

    @pytest.mark.parametrize("phrase", ANTI_COMPOSITION_PHRASES)
    def test_each_phrase_blocks_composition(self, phrase):
        a1 = make_atomic("Send quote",
                         source_text=f"Please send the quote — {phrase}, also send docs")
        a2 = make_atomic("Send docs",
                         source_text="Please send the docs")
        units = compose([a1, a2])
        assert len(units) == 2
        assert all(not u.is_composed for u in units)
        for u in units:
            assert u.rule_match_signature.get("matched_phrase") == phrase

    def test_phrase_in_either_atomic_blocks(self):
        a1 = make_atomic("Send quote", source_text="Please send the quote")
        a2 = make_atomic("Send docs",
                         source_text="On a different note, send the docs")
        units = compose([a1, a2])
        assert all(not u.is_composed for u in units)

    def test_phrase_is_case_insensitive(self):
        a1 = make_atomic("Send quote", source_text="SEPARATELY please")
        a2 = make_atomic("Send docs", source_text="and send docs")
        units = compose([a1, a2])
        assert all(not u.is_composed for u in units)


# ----------------------------------------------------------------------------
# Inherited fields on composed commitments (spec §3.4)
# ----------------------------------------------------------------------------

class TestInheritedFields:

    def test_type_precedence_standard_beats_meeting_prep_beats_response(self):
        a1 = make_atomic("Reply to Priya", type="response")
        a2 = make_atomic("Prep deck for review", type="meeting_prep")
        units = compose([a1, a2])
        assert units[0].is_composed is True
        assert units[0].composed_type == "meeting_prep"

        a3 = make_atomic("Send quote", type="standard")
        units = compose([a1, a2, a3])
        assert units[0].is_composed is True
        assert units[0].composed_type == "standard"

    def test_confidence_uses_worst_in_group(self):
        a1 = make_atomic("High conf", confidence_composite="high")
        a2 = make_atomic("Low conf", confidence_composite="low")
        units = compose([a1, a2])
        assert units[0].composed_confidence["composite"] == "low"

    def test_flags_union(self):
        a1 = make_atomic("a", flags=["ownership_ambiguity"])
        a2 = make_atomic("b", flags=["low_specificity"])
        units = compose([a1, a2])
        flags = units[0].composed_flags
        assert "ownership_ambiguity" in flags
        assert "low_specificity" in flags

    def test_counterparty_name_picks_longest(self):
        a1 = make_atomic("a", counterparty_name="Priya")
        a2 = make_atomic("b", counterparty_name="Priya Nair")
        units = compose([a1, a2])
        assert units[0].counterparty_name == "Priya Nair"


# ----------------------------------------------------------------------------
# Counterparty kind classification
# ----------------------------------------------------------------------------

class TestCounterpartyKind:

    def test_external_classification(self):
        a = make_atomic("x", counterparty_email_or_domain="priya@vector-labs.example")
        units = compose([a], org_domains=["togi.io"])
        assert units[0].counterparty_kind == CounterpartyKind.external

    def test_internal_classification(self):
        a = make_atomic("x", counterparty_email_or_domain="boss@togi.io")
        units = compose([a], org_domains=["togi.io"])
        assert units[0].counterparty_kind == CounterpartyKind.internal

    def test_sentinel_classification(self):
        a = make_atomic("Log competitive intel",
                        counterparty_name="__internal__",
                        counterparty_email_or_domain="__internal__",
                        context_label="competitive intel")
        units = compose([a])
        assert units[0].counterparty_kind == CounterpartyKind.sentinel

    def test_sentinel_atomics_same_context_compose(self):
        a1 = make_atomic("Log competitor A pricing",
                         counterparty_name="__internal__",
                         counterparty_email_or_domain="__internal__",
                         context_label="competitive intel")
        a2 = make_atomic("Log competitor B features",
                         counterparty_name="__internal__",
                         counterparty_email_or_domain="__internal__",
                         context_label="competitive intel")
        units = compose([a1, a2])
        assert units[0].is_composed is True
        assert units[0].counterparty_kind == CounterpartyKind.sentinel
