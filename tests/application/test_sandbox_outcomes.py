from copy import deepcopy

import pytest

from kilasifen.application.sandbox.service import SandboxOutcomePolicy
from kilasifen.domain.emitters.environments import TaxEnvironmentError
from kilasifen.domain.sandbox import SandboxOutcome


def test_policy_persists_a_versioned_directive_without_mutating_payload() -> None:
    payload = {"typed_contract": {"contract": "factura_v1"}}
    original = deepcopy(payload)

    result = SandboxOutcomePolicy().apply(
        payload,
        SandboxOutcome.APPROVED_WITH_OBSERVATION,
        tax_environment="test",
    )

    assert payload == original
    assert result == {
        **original,
        "sandbox": {
            "version": 1,
            "outcome": "approved_with_observation",
        },
    }


@pytest.mark.parametrize("tax_environment", ["production", "staging", "", None])
def test_policy_rejects_requested_outcomes_outside_a_test_emitter(
    tax_environment,
) -> None:
    with pytest.raises(TaxEnvironmentError) as exc_info:
        SandboxOutcomePolicy().apply(
            {"typed_contract": {}},
            SandboxOutcome.APPROVED,
            tax_environment=tax_environment,
        )

    assert exc_info.value.code == "sandbox.test_emitter_required"
    assert exc_info.value.details == {"required_tax_environment": "test"}


def test_policy_removes_untrusted_caller_directive_without_header() -> None:
    result = SandboxOutcomePolicy().apply(
        {
            "generated_xml": None,
            "sandbox": {"version": 1, "outcome": "approved"},
        },
        None,
        tax_environment="production",
    )

    assert result == {"generated_xml": None}


@pytest.mark.parametrize("tax_environment", ["production", "staging", None])
def test_policy_refuses_persisted_directive_outside_a_test_emitter(
    tax_environment,
) -> None:
    with pytest.raises(TaxEnvironmentError) as exc_info:
        SandboxOutcomePolicy().resolve(
            {"sandbox": {"version": 1, "outcome": "approved"}},
            tax_environment=tax_environment,
        )

    assert exc_info.value.code == "sandbox.test_emitter_required"


def test_policy_resolves_a_persisted_directive_of_a_test_emitter() -> None:
    outcome = SandboxOutcomePolicy().resolve(
        {"sandbox": {"version": 1, "outcome": "transport_timeout"}},
        tax_environment="test",
    )

    assert outcome is SandboxOutcome.TRANSPORT_TIMEOUT


def test_a_snapshot_without_directive_resolves_to_no_outcome_anywhere() -> None:
    assert (
        SandboxOutcomePolicy().resolve(
            {"typed_contract": {}}, tax_environment="production"
        )
        is None
    )
