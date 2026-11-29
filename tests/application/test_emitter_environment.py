"""An emitter's environment must be one the installation allows (ADR-0006)."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import pytest

from kilasifen.application.emitters.service import EmitterService
from kilasifen.domain.common.errors import ConflictError, UnprocessableEntityError
from kilasifen.domain.documents.models import Document
from kilasifen.domain.documents.numbering import NumberingAdjustment
from kilasifen.domain.events.models import Event
from kilasifen.infrastructure.db.base import Base
from kilasifen.infrastructure.db.repositories.document_numbering_sequences import (
    SqlAlchemyDocumentNumberingSequenceRepository,
)
from kilasifen.infrastructure.db.repositories.documents import (
    SqlAlchemyDocumentRepository,
)
from kilasifen.infrastructure.db.repositories.emitters import (
    SqlAlchemyEmitterRepository,
)
from kilasifen.infrastructure.db.repositories.events import SqlAlchemyEventRepository
from kilasifen.infrastructure.db.repositories.stampings import (
    SqlAlchemyStampingRepository,
)
from kilasifen.infrastructure.db.session import (
    build_engine,
    build_session_factory,
    session_scope,
)
from kilasifen.testing.typed_documents import (
    factura_payload,
    fictional_stamping,
    typed_document,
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


# --- An emitter's environment is fixed once it has issued ------------------

_SERIES = {"establishment": "001", "point": "001", "document_type": "factura"}


def _production_service(session) -> EmitterService:
    return EmitterService(
        SqlAlchemyEmitterRepository(session), deployment_tax_environment="production"
    )


def _move(service: EmitterService, emitter_id: str, tax_environment: str):
    return service.update_emitter(
        emitter_id,
        legal_name=None,
        tax_environment=tax_environment,
        csc=None,
        csc_id=None,
    )


def _new_test_emitter(session_factory) -> str:
    with session_scope(session_factory) as session:
        emitter = _create(
            _production_service(session), ruc=_TEST_RUC, tax_environment="test"
        )
    return emitter.id


def _document(emitter_id: str, status: str) -> Document:
    return replace(
        typed_document(factura_payload()),
        id=f"doc-{status}",
        emitter_id=emitter_id,
        internal_status=status,
    )


def _event(emitter_id: str, status: str) -> Event:
    now = datetime.now(timezone.utc)
    return Event(
        id=f"event-{status}",
        emitter_id=emitter_id,
        document_id=None,
        event_type="inutilize_numbers",
        input_payload=None,
        generated_xml=None,
        signed_xml=None,
        sifen_request_xml=None,
        sifen_response_raw=None,
        status=status,
        sifen_result_code=None,
        sifen_result_message=None,
        created_at=now,
        updated_at=now,
    )


def _assert_locked(session_factory, emitter_id: str) -> None:
    with session_scope(session_factory) as session:
        with pytest.raises(ConflictError) as refused:
            _move(_production_service(session), emitter_id, "production")

    assert refused.value.code == "emitters.tax_environment_locked"
    assert refused.value.details == {"tax_environment": "test"}
    with session_scope(session_factory) as session:
        stored = SqlAlchemyEmitterRepository(session).get(emitter_id)
    assert stored is not None
    assert stored.tax_environment == "test"


def test_an_emitter_that_has_not_issued_may_change_its_environment(
    session_factory,
) -> None:
    emitter_id = _new_test_emitter(session_factory)
    with session_scope(session_factory) as session:
        moved = _move(_production_service(session), emitter_id, "production")
        back = _move(_production_service(session), emitter_id, "test")

    assert moved.tax_environment == "production"
    assert back.tax_environment == "test"


def test_configuration_alone_does_not_fix_the_environment(session_factory) -> None:
    emitter_id = _new_test_emitter(session_factory)
    with session_scope(session_factory) as session:
        stamping = fictional_stamping()
        SqlAlchemyStampingRepository(session).save(
            replace(stamping, emitter_id=emitter_id)
        )
        # A series looked at or declared at zero hands out no number.
        SqlAlchemyDocumentNumberingSequenceRepository(session).lock_for_adjustment(
            emitter_id=emitter_id, **_SERIES
        )

    with session_scope(session_factory) as session:
        moved = _move(_production_service(session), emitter_id, "production")

    assert moved.tax_environment == "production"


@pytest.mark.parametrize("status", ["queued", "failed", "rejected", "approved"])
def test_a_document_in_any_state_fixes_the_environment(
    session_factory, status: str
) -> None:
    emitter_id = _new_test_emitter(session_factory)
    with session_scope(session_factory) as session:
        SqlAlchemyDocumentRepository(session).save(_document(emitter_id, status))

    _assert_locked(session_factory, emitter_id)


@pytest.mark.parametrize("status", ["queued", "failed", "rejected"])
def test_an_event_in_any_state_fixes_the_environment(
    session_factory, status: str
) -> None:
    emitter_id = _new_test_emitter(session_factory)
    with session_scope(session_factory) as session:
        SqlAlchemyEventRepository(session).save(_event(emitter_id, status))

    _assert_locked(session_factory, emitter_id)


def test_a_numbering_series_in_use_fixes_the_environment(session_factory) -> None:
    emitter_id = _new_test_emitter(session_factory)
    with session_scope(session_factory) as session:
        SqlAlchemyDocumentNumberingSequenceRepository(session).reserve_next_number(
            emitter_id=emitter_id, **_SERIES
        )

    _assert_locked(session_factory, emitter_id)


def test_a_numbering_adjustment_fixes_the_environment(session_factory) -> None:
    emitter_id = _new_test_emitter(session_factory)
    with session_scope(session_factory) as session:
        SqlAlchemyDocumentNumberingSequenceRepository(session).record_adjustment(
            NumberingAdjustment(
                id="adjustment-1",
                emitter_id=emitter_id,
                previous_last_number=0,
                new_last_number=0,
                consumer_id=None,
                credential_id=None,
                created_at=datetime.now(timezone.utc),
                **_SERIES,
            )
        )

    _assert_locked(session_factory, emitter_id)


def test_repeating_the_same_environment_is_not_a_change(session_factory) -> None:
    emitter_id = _new_test_emitter(session_factory)
    with session_scope(session_factory) as session:
        SqlAlchemyDocumentRepository(session).save(_document(emitter_id, "approved"))

    with session_scope(session_factory) as session:
        kept = _move(_production_service(session), emitter_id, "test")

    assert kept.tax_environment == "test"


def test_the_environment_change_locks_the_emitter_row(session_factory) -> None:
    emitter_id = _new_test_emitter(session_factory)
    with session_scope(session_factory) as session:
        repository = _LockTrackingRepository(session)
        _move(
            EmitterService(repository, deployment_tax_environment="production"),
            emitter_id,
            "production",
        )

    # Document and event creation take the same lock first.
    assert repository.calls[:2] == ["lock", "has_issued"]


class _LockTrackingRepository(SqlAlchemyEmitterRepository):
    def __init__(self, session) -> None:
        super().__init__(session)
        self.calls: list[str] = []

    def get_status_for_update(self, emitter_id: str) -> str | None:
        self.calls.append("lock")
        return super().get_status_for_update(emitter_id)

    def has_issued(self, emitter_id: str) -> bool:
        self.calls.append("has_issued")
        return super().has_issued(emitter_id)
