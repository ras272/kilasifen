"""An emitter's environment must be one the installation allows (ADR-0006)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from kilasifen.application.emitters.service import EmitterService
from kilasifen.domain.common.errors import UnprocessableEntityError
from kilasifen.infrastructure.db.base import Base
from kilasifen.infrastructure.db.repositories.emitters import (
    SqlAlchemyEmitterRepository,
)
from kilasifen.infrastructure.db.session import (
    build_engine,
    build_session_factory,
    session_scope,
)

#: Fictitious RUCs with their modulo 11 DV.
_TEST_RUC = ("44444401", "7")
_PRODUCTION_RUC = ("80111111", "0")


@pytest.fixture
def session_factory(tmp_path: Path) -> Iterator:
    engine = build_engine(f"sqlite:///{tmp_path / 'emitter-environment.sqlite3'}")
    Base.metadata.create_all(engine)
    yield build_session_factory(engine)
    engine.dispose()


def _create(service: EmitterService, *, ruc: tuple[str, str], tax_environment: str):
    return service.create_emitter(
        external_id=None,
        ruc=ruc[0],
        dv=ruc[1],
        legal_name="EMISOR FICTICIO SA",
        tax_environment=tax_environment,
        csc=None,
        csc_id=None,
    )


def test_a_production_installation_accepts_test_and_production_emitters(
    session_factory,
) -> None:
    with session_scope(session_factory) as session:
        service = EmitterService(
            SqlAlchemyEmitterRepository(session),
            deployment_tax_environment="production",
        )
        test_emitter = _create(service, ruc=_TEST_RUC, tax_environment="test")
        production_emitter = _create(
            service, ruc=_PRODUCTION_RUC, tax_environment="production"
        )

    assert test_emitter.tax_environment == "test"
    assert production_emitter.tax_environment == "production"


def test_a_test_installation_refuses_a_production_emitter_at_creation(
    session_factory,
) -> None:
    with session_scope(session_factory) as session:
        service = EmitterService(SqlAlchemyEmitterRepository(session))
        with pytest.raises(UnprocessableEntityError) as refused:
            _create(service, ruc=_PRODUCTION_RUC, tax_environment="production")

    assert refused.value.code == "emitters.tax_environment_mismatch"
    assert refused.value.details == {"allowed": ["test"]}


def test_a_test_installation_refuses_moving_an_emitter_to_production(
    session_factory,
) -> None:
    with session_scope(session_factory) as session:
        service = EmitterService(SqlAlchemyEmitterRepository(session))
        emitter = _create(service, ruc=_TEST_RUC, tax_environment="test")
        with pytest.raises(UnprocessableEntityError) as refused:
            service.update_emitter(
                emitter.id,
                legal_name=None,
                tax_environment="production",
                csc=None,
                csc_id=None,
            )

    assert refused.value.code == "emitters.tax_environment_mismatch"
    with session_scope(session_factory) as session:
        stored = SqlAlchemyEmitterRepository(session).get(emitter.id)
    assert stored is not None
    assert stored.tax_environment == "test"


@pytest.mark.parametrize("value", ["staging", "", "PRODUCTION"])
def test_an_unknown_environment_is_refused_even_by_a_production_installation(
    session_factory, value: str
) -> None:
    with session_scope(session_factory) as session:
        service = EmitterService(
            SqlAlchemyEmitterRepository(session),
            deployment_tax_environment="production",
        )
        with pytest.raises(UnprocessableEntityError) as refused:
            _create(service, ruc=_TEST_RUC, tax_environment=value)

    assert refused.value.code == "emitters.tax_environment_mismatch"
    assert refused.value.details == {"allowed": ["production", "test"]}

