"""A document or event records its emitter's environment, once (ADR-0006)."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import update

from kilasifen.domain.emitters.environments import TaxEnvironmentError
from kilasifen.domain.events.models import Event
from kilasifen.infrastructure.db.base import Base
from kilasifen.infrastructure.db.models import EmitterModel
from kilasifen.infrastructure.db.repositories.documents import (
    SqlAlchemyDocumentRepository,
)
from kilasifen.infrastructure.db.repositories.emitters import (
    SqlAlchemyEmitterRepository,
)
from kilasifen.infrastructure.db.repositories.events import SqlAlchemyEventRepository
from kilasifen.infrastructure.db.session import (
    build_engine,
    build_session_factory,
    session_scope,
)
from kilasifen.testing.typed_documents import (
    factura_payload,
    fictional_emitter,
    typed_document,
)


@pytest.fixture
def session_factory(tmp_path: Path) -> Iterator:
    engine = build_engine(f"sqlite:///{tmp_path / 'record.sqlite3'}")
    Base.metadata.create_all(engine)
    factory = build_session_factory(engine)
    with session_scope(factory) as session:
        repository = SqlAlchemyEmitterRepository(session)
        repository.save(fictional_emitter(id="emitter-test", csc=None))
        repository.save(
            fictional_emitter(
                id="emitter-production",
                ruc="80111111",
                dv="0",
                tax_environment="production",
                csc=None,
            )
        )
    yield factory
    engine.dispose()


def _document(emitter_id: str, **changes):
    return replace(
        typed_document(factura_payload()),
        id=f"doc-{emitter_id}",
        emitter_id=emitter_id,
        **changes,
    )


def _event(emitter_id: str, **changes) -> Event:
    now = datetime.now(timezone.utc)
    return replace(
        Event(
            id=f"event-{emitter_id}",
            emitter_id=emitter_id,
            document_id=None,
            event_type="inutilize_numbers",
            input_payload=None,
            generated_xml=None,
            signed_xml=None,
            sifen_request_xml=None,
            sifen_response_raw=None,
            status="queued",
            sifen_result_code=None,
            sifen_result_message=None,
            created_at=now,
            updated_at=now,
        ),
        **changes,
    )


@pytest.mark.parametrize("emitter_id", ["emitter-test", "emitter-production"])
def test_a_new_document_and_event_record_their_emitters_environment(
    session_factory, emitter_id: str
) -> None:
    expected = emitter_id.removeprefix("emitter-")
    with session_scope(session_factory) as session:
        saved_document = SqlAlchemyDocumentRepository(session).save(
            _document(emitter_id)
        )
        saved_event = SqlAlchemyEventRepository(session).save(_event(emitter_id))

    with session_scope(session_factory) as session:
        document = SqlAlchemyDocumentRepository(session).get(f"doc-{emitter_id}")
        event = SqlAlchemyEventRepository(session).get(f"event-{emitter_id}")

    assert saved_document.sifen_environment == expected
    assert saved_event.sifen_environment == expected
    assert document.sifen_environment == expected
    assert event.sifen_environment == expected


def test_a_declared_environment_that_is_not_the_emitters_is_refused(
    session_factory,
) -> None:
    with session_scope(session_factory) as session:
        with pytest.raises(TaxEnvironmentError) as document_refused:
            SqlAlchemyDocumentRepository(session).save(
                _document("emitter-test", sifen_environment="production")
            )
        with pytest.raises(TaxEnvironmentError) as event_refused:
            SqlAlchemyEventRepository(session).save(
                _event("emitter-production", sifen_environment="test")
            )

    assert document_refused.value.code == "sifen.environment_mismatch"
    assert event_refused.value.code == "sifen.environment_mismatch"


def test_an_emitter_with_an_unknown_environment_cannot_record_anything(
    session_factory,
) -> None:
    with session_scope(session_factory) as session:
        session.execute(
            update(EmitterModel)
            .where(EmitterModel.id == "emitter-test")
            .values(tax_environment="staging")
        )
        with pytest.raises(TaxEnvironmentError) as refused:
            SqlAlchemyDocumentRepository(session).save(_document("emitter-test"))

    assert refused.value.code == "sifen.environment_unknown"


def test_the_record_is_never_written_again(session_factory) -> None:
    with session_scope(session_factory) as session:
        documents = SqlAlchemyDocumentRepository(session)
        events = SqlAlchemyEventRepository(session)
        document = documents.save(_document("emitter-test"))
        event = events.save(_event("emitter-test"))
        documents.save(
            replace(document, sifen_environment="production", internal_status="failed")
        )
        events.save(replace(event, sifen_environment="production", status="failed"))

    with session_scope(session_factory) as session:
        document = SqlAlchemyDocumentRepository(session).get("doc-emitter-test")
        event = SqlAlchemyEventRepository(session).get("event-emitter-test")

    assert (document.internal_status, document.sifen_environment) == ("failed", "test")
    assert (event.status, event.sifen_environment) == ("failed", "test")
