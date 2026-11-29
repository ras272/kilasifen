"""SIFEN environments: where an emitter issues and how far an installation reaches.

Every emitter issues in exactly one SIFEN environment, its ``tax_environment``:
``test`` (documents without fiscal value) or ``production``. An installation
declares how far it may reach with ``KILA_SIFEN_SIFEN_ENVIRONMENT``: ``test``
reaches only test emitters, ``production`` reaches both (ADR-0006). Any other
value is an error; nothing ever falls through to production.
"""

from __future__ import annotations

from kilasifen.domain.common.errors import UnprocessableEntityError

TEST_ENVIRONMENT = "test"
PRODUCTION_ENVIRONMENT = "production"
TAX_ENVIRONMENTS = frozenset({TEST_ENVIRONMENT, PRODUCTION_ENVIRONMENT})

#: Emitter environments each installation reach accepts.
_ALLOWED_BY_REACH: dict[str, frozenset[str]] = {
    TEST_ENVIRONMENT: frozenset({TEST_ENVIRONMENT}),
    PRODUCTION_ENVIRONMENT: TAX_ENVIRONMENTS,
}


class TaxEnvironmentError(UnprocessableEntityError):
    """The SIFEN environment of an operation is unknown, inconsistent or refused.

    Raised before any network call; nothing is sent. ``code`` says which rule
    failed and ``details`` carries the environments involved (never secrets).
    """


def allowed_tax_environments(installation_reach: str | None) -> frozenset[str]:
    """Emitter environments an installation with ``installation_reach`` accepts.

    ``installation_reach`` is ``KILA_SIFEN_SIFEN_ENVIRONMENT``.

    Raises:
        TaxEnvironmentError: ``sifen.environment_unknown`` for any other value.
    """

    allowed = _ALLOWED_BY_REACH.get(str(installation_reach))
    if allowed is None:
        raise _unknown(installation_reach)
    return allowed


def require_known_tax_environment(value: str | None) -> str:
    """Return ``value`` when it is ``test`` or ``production``.

    Raises:
        TaxEnvironmentError: ``sifen.environment_unknown`` otherwise.
    """

    if value not in TAX_ENVIRONMENTS:
        raise _unknown(value)
    return str(value)


def require_allowed_tax_environment(value: str | None, allowed: frozenset[str]) -> str:
    """Return ``value`` when it is known and inside ``allowed``.

    Raises:
        TaxEnvironmentError: ``sifen.environment_unknown`` or
            ``sifen.environment_not_allowed``.
    """

    environment = require_known_tax_environment(value)
    if environment not in allowed:
        raise TaxEnvironmentError(
            "sifen.environment_not_allowed",
            details={"tax_environment": environment, "allowed": sorted(allowed)},
        )
    return environment


def require_recorded_environment(
    *, record: str, recorded: str | None, emitter: str | None
) -> str:
    """Return the environment a document or event recorded, if it is its emitter's.

    ``record`` names what recorded it (``document`` or ``event``).

    Raises:
        TaxEnvironmentError: ``sifen.environment_unknown`` when either value is
            unknown, ``sifen.environment_mismatch`` when they differ.
    """

    recorded_environment = require_known_tax_environment(recorded)
    emitter_environment = require_known_tax_environment(emitter)
    if recorded_environment != emitter_environment:
        raise TaxEnvironmentError(
            "sifen.environment_mismatch",
            details={
                "record": record,
                "recorded": recorded_environment,
                "emitter": emitter_environment,
            },
        )
    return recorded_environment


def _unknown(value: object) -> TaxEnvironmentError:
    return TaxEnvironmentError(
        "sifen.environment_unknown",
        details={"value": None if value is None else str(value)[:32]},
    )
