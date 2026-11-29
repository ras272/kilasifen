"""Application policy for persisting deterministic sandbox directives.

``X-Kila-Test-Outcome`` fakes what SIFEN answers without contacting it, so a
directive is only honoured for an emitter of the SIFEN test environment, in
any installation (ADR-0006). It is refused for a production emitter when it
is attached and again every time it is read back, so a directive that reached
the database by any other route never fakes a production outcome.
"""

from copy import deepcopy
from typing import Any

from kilasifen.domain.common.errors import UnprocessableEntityError
from kilasifen.domain.emitters.environments import (
    TEST_ENVIRONMENT,
    TaxEnvironmentError,
)
from kilasifen.domain.sandbox import SandboxOutcome

SANDBOX_DIRECTIVE_KEY = "sandbox"
_SANDBOX_DIRECTIVE_VERSION = 1


class SandboxOutcomePolicy:
    """Attach and resolve sandbox directives, only for test emitters."""

    def apply(
        self,
        payload_snapshot: dict[str, Any] | None,
        requested_outcome: SandboxOutcome | None,
        *,
        tax_environment: str | None,
    ) -> dict[str, Any] | None:
        """Return a copied snapshot with only a trusted sandbox directive.

        ``tax_environment`` is the environment of the document's emitter.

        Raises:
            TaxEnvironmentError: ``sandbox.test_emitter_required`` when an
                outcome is requested for an emitter that is not of test.
        """

        snapshot = deepcopy(payload_snapshot)
        if snapshot is not None:
            snapshot.pop(SANDBOX_DIRECTIVE_KEY, None)

        if requested_outcome is None:
            return snapshot
        _require_test_emitter(tax_environment)

        snapshot = snapshot or {}
        snapshot[SANDBOX_DIRECTIVE_KEY] = {
            "version": _SANDBOX_DIRECTIVE_VERSION,
            "outcome": requested_outcome.value,
        }
        return snapshot

    def resolve(
        self,
        payload_snapshot: dict[str, Any] | None,
        *,
        tax_environment: str | None,
    ) -> SandboxOutcome | None:
        """Resolve a persisted directive, refusing it outside a test emitter.

        Raises:
            TaxEnvironmentError: ``sandbox.test_emitter_required`` when the
                snapshot carries a directive and the emitter is not of test.
        """

        if not isinstance(payload_snapshot, dict):
            return None
        directive = payload_snapshot.get(SANDBOX_DIRECTIVE_KEY)
        if not isinstance(directive, dict):
            return None

        _require_test_emitter(tax_environment)
        if directive.get("version") != _SANDBOX_DIRECTIVE_VERSION:
            raise UnprocessableEntityError("sandbox.directive_version_unsupported")
        try:
            return SandboxOutcome(str(directive["outcome"]))
        except (KeyError, ValueError) as exc:
            raise UnprocessableEntityError("sandbox.outcome_invalid") from exc


def _require_test_emitter(tax_environment: str | None) -> None:
    if tax_environment != TEST_ENVIRONMENT:
        raise TaxEnvironmentError(
            "sandbox.test_emitter_required",
            details={"required_tax_environment": TEST_ENVIRONMENT},
        )
