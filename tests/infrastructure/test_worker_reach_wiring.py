"""The workers hand every service and gateway the installation's reach.

The document and event jobs build their gateways and services from their
settings. If ``KILA_SIFEN_SIFEN_ENVIRONMENT`` stopped reaching one of them,
the ``"test"`` default would refuse every production emitter of a production
installation (ADR-0006). These tests run the real construction and read the
reach each object ends up with; nothing is sent.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet

from kilasifen.config import Settings
from kilasifen.domain.common.errors import NotFoundError
from kilasifen.domain.emitters.environments import TaxEnvironmentError
from kilasifen.infrastructure.crypto.certificate_store import EncryptedCertificateStore
from kilasifen.infrastructure.db.base import Base
from kilasifen.infrastructure.db.session import build_engine
from kilasifen.infrastructure.jobs import workers
from kilasifen.infrastructure.jobs.document_attempts import AttemptAction
from kilasifen.infrastructure.sifen.event import KilaSifenEventGateway
from kilasifen.infrastructure.sifen.query import KilaSifenQueryGateway
from kilasifen.infrastructure.sifen.routing import sifen_route
from kilasifen.testing.database import managed_test_database_url
from kilasifen.testing.typed_documents import factura_payload, typed_document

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


@pytest.fixture(params=sorted(_REACHES))
def reach(request) -> tuple[Settings, frozenset[str]]:
    return _settings(request.param), _REACHES[request.param]


class _Session:
    """Stands for the worker session: the constructors only keep it."""


def test_the_event_service_of_the_worker_gets_the_reach(reach) -> None:
    settings, expected = reach

    service = workers._build_event_service(
        _Session(),
        settings=settings,
        certificate_store=EncryptedCertificateStore(_KEY),
        submission_gateway=KilaSifenEventGateway(settings.sifen_environment),
        webhook_queue=None,
        database_url=settings.database_url,
        encryption_key=_KEY,
    )

    assert service.allowed_tax_environments == expected


def test_the_event_job_builds_its_gateways_with_the_reach(
    reach, monkeypatch, tmp_path: Path
) -> None:
    settings, expected = reach
    built: list = []

    class _EventGateway(KilaSifenEventGateway):
        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            built.append(self)

    class _QueryGateway(KilaSifenQueryGateway):
        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            built.append(self)

    monkeypatch.setattr(workers, "get_settings", lambda: settings)
    monkeypatch.setattr(workers, "KilaSifenEventGateway", _EventGateway)
    monkeypatch.setattr(workers, "KilaSifenQueryGateway", _QueryGateway)
    with managed_test_database_url(tmp_path=tmp_path, name="event_wiring") as url:
        Base.metadata.create_all(build_engine(url))
        # No such job: the gateways are built, then the job is not found.
        with pytest.raises(NotFoundError):
            workers.process_event_job(
                job_id="missing-job", database_url=url, encryption_key=_KEY
            )

    assert [type(gateway) for gateway in built] == [_EventGateway, _QueryGateway]
    assert [gateway.allowed_environments for gateway in built] == [expected] * 2


@pytest.mark.parametrize("sandbox", [False, True])
def test_the_document_job_builds_its_gateways_with_the_reach(
    reach, sandbox: bool
) -> None:
    settings, expected = reach
    document = typed_document(factura_payload())
    if sandbox:
        document = replace(
            document,
            payload_snapshot={
                **document.payload_snapshot,
                "sandbox": {"version": 1, "outcome": "approved"},
            },
        )
    runtime = workers._DocumentRuntime(
        settings=settings,
        certificate_store=EncryptedCertificateStore(_KEY),
        emission_engine=None,
        query_gateway=None,
        current_date=date(2026, 11, 29),
        worker_correlation_id=None,
    )

    engine, query_gateway = workers._document_gateways(
        runtime, document, sifen_route("test")
    )

    assert engine.allowed_environments == expected
    if not sandbox:
        assert query_gateway.allowed_environments == expected


def test_the_document_route_of_the_worker_uses_the_reach(reach) -> None:
    settings, expected = reach
    runtime = workers._DocumentRuntime(
        settings=settings,
        certificate_store=EncryptedCertificateStore(_KEY),
        emission_engine=None,
        query_gateway=None,
        current_date=date(2026, 11, 29),
        worker_correlation_id=None,
    )
    document = replace(
        typed_document(factura_payload()), sifen_environment="production"
    )
    emitter = SimpleNamespace(tax_environment="production")

    def route():
        return workers._document_route(
            runtime, document, emitter, AttemptAction.PREPARE
        )

    if "production" in expected:
        assert route().tax_environment == "production"
    else:
        with pytest.raises(TaxEnvironmentError) as refused:
            route()
        assert refused.value.code == "sifen.environment_not_allowed"
