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
    require_recorded_environment,
)
from kilasifen.engine import PRODUCCION, TEST, get_endpoint
from kilasifen.engine.sdk.fiscal import QR_BASE_URLS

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

#: ``dCarQR`` of a signed DE; it sits outside the signed ``<DE>``.
_QR_START = "<dCarQR>"
_QR_END = "</dCarQR>"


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

    def require_signed_for_this_environment(self, signed_xml: str | None) -> None:
        """Refuse a signed DE whose QR link belongs to another environment.

        The QR is computed when the DE is signed, from its emitter's
        environment (MT v150 §13.8: ``consultas-test`` or ``consultas``). A DE
        without that link, or with the other environment's, never travels on
        this route, also when the same signed DE is sent again.

        Raises:
            TaxEnvironmentError: ``sifen.environment_qr_mismatch``.
        """

        qr_link = _qr_link(signed_xml)
        expected = QR_BASE_URLS[self.tax_environment]
        if qr_link is None or not qr_link.startswith(expected):
            raise TaxEnvironmentError(
                "sifen.environment_qr_mismatch",
                details={
                    "tax_environment": self.tax_environment,
                    "qr_present": qr_link is not None,
                },
            )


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


def record_route(
    *,
    record: str,
    recorded_environment: str | None,
    emitter_environment: str | None,
    allowed: frozenset[str],
) -> SifenRoute:
    """Route of a document or event whose record agrees with its emitter.

    Raises:
        TaxEnvironmentError: ``sifen.environment_unknown``,
            ``sifen.environment_mismatch`` or ``sifen.environment_not_allowed``.
    """

    environment = require_recorded_environment(
        record=record, recorded=recorded_environment, emitter=emitter_environment
    )
    return allowed_route(environment, allowed=allowed)


def _qr_link(signed_xml: str | None) -> str | None:
    if not signed_xml:
        return None
    start = signed_xml.find(_QR_START)
    if start == -1:
        return None
    end = signed_xml.find(_QR_END, start + len(_QR_START))
    if end == -1:
        return None
    return signed_xml[start + len(_QR_START) : end].strip()
