"""What an installation reaches and which emitter environments exist (ADR-0006)."""

import pytest

from kilasifen.domain.emitters.environments import (
    TaxEnvironmentError,
    allowed_tax_environments,
    require_allowed_tax_environment,
    require_known_tax_environment,
)


def test_a_test_installation_reaches_only_test_emitters() -> None:
    assert allowed_tax_environments("test") == frozenset({"test"})


def test_a_production_installation_reaches_both_environments() -> None:
    assert allowed_tax_environments("production") == frozenset(
        {"test", "production"}
    )


@pytest.mark.parametrize("reach", ["staging", "", "PRODUCTION", None])
def test_an_unknown_installation_reach_is_an_error(reach) -> None:
    with pytest.raises(TaxEnvironmentError) as refused:
        allowed_tax_environments(reach)

    assert refused.value.code == "sifen.environment_unknown"


@pytest.mark.parametrize("value", ["test", "production"])
def test_the_two_environments_are_known(value: str) -> None:
    assert require_known_tax_environment(value) == value


@pytest.mark.parametrize("value", ["staging", "", " test", "Test", None])
def test_any_other_environment_is_unknown(value) -> None:
    with pytest.raises(TaxEnvironmentError) as refused:
        require_known_tax_environment(value)

    assert refused.value.code == "sifen.environment_unknown"


def test_an_environment_outside_the_allowed_set_is_refused() -> None:
    with pytest.raises(TaxEnvironmentError) as refused:
        require_allowed_tax_environment("production", allowed_tax_environments("test"))

    assert refused.value.code == "sifen.environment_not_allowed"
    assert refused.value.details == {
        "tax_environment": "production",
        "allowed": ["test"],
    }


def test_the_refusal_is_a_422_with_a_stable_code() -> None:
    error = TaxEnvironmentError("sifen.environment_unknown")

    # The API answers it as any UnprocessableEntityError: str() is the code.
    assert str(error) == "sifen.environment_unknown"
