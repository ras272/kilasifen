"""The API wiring hands every service and gateway the installation's reach.

Production-reach tests elsewhere replace these services or build them by
hand, so nothing else would notice if ``api/deps.py`` stopped passing
``KILA_SIFEN_SIFEN_ENVIRONMENT``: the ``"test"`` default would then refuse
every production emitter of a production installation (ADR-0006). These
tests build the real dependencies from settings and read the reach each
object ends up with. Only constructors run; nothing touches the database.
"""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet

from kilasifen.api import deps
from kilasifen.config import Settings

_KEY = Fernet.generate_key().decode()
_REACHES = {
    "test": frozenset({"test"}),
    "production": frozenset({"test", "production"}),
}


def _settings(reach: str) -> Settings:
    if reach == "test":
        return Settings(
            environment="test", sifen_environment="test", encryption_key=_KEY
        )
    return Settings(
        environment="production",
        sifen_environment="production",
        enable_production=True,
        api_keys=["wiring-bootstrap-key"],
        encryption_key=_KEY,
        database_url="postgresql://kila@db.internal/kila",
        redis_url="redis://redis.internal:6379/0",
    )


class _Session:
    """Stands for the request session: the constructors only keep it."""

    def commit(self) -> None:  # the query service keeps the bound method
        return None


@pytest.fixture(params=sorted(_REACHES))
def reach(request, monkeypatch) -> frozenset[str]:
    settings = _settings(request.param)
    monkeypatch.setattr(deps, "get_settings", lambda: settings)
    return _REACHES[request.param]


def test_the_emitter_service_gets_the_reach(reach) -> None:
    service = deps.get_emitter_service(session=_Session())

    assert service.allowed_tax_environments == reach


def test_the_document_service_gets_the_reach(reach) -> None:
    service = deps.get_document_service(session=_Session(), clock=lambda: None)

    assert service.allowed_tax_environments == reach


def test_the_numbering_series_service_gets_the_reach(reach) -> None:
    service = deps.get_numbering_series_service(session=_Session())

    assert service.allowed_tax_environments == reach


def test_the_event_service_and_its_gateways_get_the_reach(reach) -> None:
    service = deps.get_event_service(session=_Session())

    assert service.allowed_tax_environments == reach
    assert service.submission_gateway.allowed_environments == reach
    assert service.query_gateway.allowed_environments == reach


def test_the_query_service_gateway_gets_the_reach(reach) -> None:
    service = deps.get_query_service(session=_Session())

    assert service.query_gateway.allowed_environments == reach
