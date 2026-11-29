"""Which SIFEN host an operation reaches (ADR-0006).

Every call to SIFEN takes its environment from the emitter it is made for and
reaches the host through this single, explicit mapping. There is no default
branch: an environment outside the table, outside what the installation
allows, or one whose address does not resolve to its official host is refused
with :class:`~kilasifen.domain.emitters.environments.TaxEnvironmentError`
before any connection is opened.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

from kilasifen.domain.emitters.environments import (
    PRODUCTION_ENVIRONMENT,
    TEST_ENVIRONMENT,
    TaxEnvironmentError,
    require_allowed_tax_environment,
    require_known_tax_environment,
)
from kilasifen.engine import PRODUCCION, TEST, get_endpoint

#: Engine code of each environment (``PRODUCCION`` is 1 and ``TEST`` is 2).
_AMBIENTES: dict[str, int] = {
    TEST_ENVIRONMENT: TEST,
    PRODUCTION_ENVIRONMENT: PRODUCCION,
}

#: Official host of each environment's web services (MT v150 §7.10, p. 41).
#: It is only checked against what the engine resolves, never used to send:
#: a swapped engine code or an altered ``ENDPOINTS`` table is refused.
_OFFICIAL_HOSTS: dict[str, str] = {
    TEST_ENVIRONMENT: "sifen-test.set.gov.py",
    PRODUCTION_ENVIRONMENT: "sifen.set.gov.py",
}


@dataclass(frozen=True, slots=True)
class SifenRoute:
    """The environment of one SIFEN call and the engine code that reaches it."""

    tax_environment: str
    ambiente: int

    def endpoint(self, service: str) -> str:
        """Address of ``service`` in this environment, checked against its host.

        Raises:
            TaxEnvironmentError: ``sifen.environment_host_mismatch`` when the
                engine resolves another host, or none.
        """

        expected_host = _OFFICIAL_HOSTS[self.tax_environment]
        try:
            url = get_endpoint(self.ambiente, service)
        except ValueError:
            url = None
        resolved_host = urlsplit(url).hostname if url else None
        if url is None or resolved_host != expected_host:
            raise TaxEnvironmentError(
                "sifen.environment_host_mismatch",
                details={
                    "tax_environment": self.tax_environment,
                    "service": service,
                    "expected_host": expected_host,
                    "resolved_host": resolved_host,
                },
            )
        return url


def sifen_route(tax_environment: str | None) -> SifenRoute:
    """Route of a known environment, without looking at the installation.

    Raises:
        TaxEnvironmentError: ``sifen.environment_unknown``.
    """

    environment = require_known_tax_environment(tax_environment)
    return SifenRoute(tax_environment=environment, ambiente=_AMBIENTES[environment])


def allowed_route(
    tax_environment: str | None, *, allowed: frozenset[str]
) -> SifenRoute:
    """Route of an emitter's environment that the installation allows.

    Raises:
        TaxEnvironmentError: ``sifen.environment_unknown`` or
            ``sifen.environment_not_allowed``.
    """

    return sifen_route(require_allowed_tax_environment(tax_environment, allowed))

