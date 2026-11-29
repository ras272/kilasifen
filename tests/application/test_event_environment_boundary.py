"""An event whose SIFEN environment is refused is never sent (ADR-0006).

The refusal is final: the job fails with ``environment_refused`` and nothing
is scheduled, so it can never turn into a resend. An event SIFEN may already
hold is left for an operator.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import update

import kilasifen.application.events.service as event_service_module
from kilasifen.application.events.attempts import (
    EventAttempt,
    EventEnvironmentRefused,
    run_event_attempt,
)
from kilasifen.application.events.service import EventService
from kilasifen.domain.emitters.environments import TaxEnvironmentError
from kilasifen.infrastructure.crypto.certificate_store import EncryptedCertificateStore
from kilasifen.infrastructure.db.base import Base
from kilasifen.infrastructure.db.models import DocumentModel, EmitterModel, EventModel
from kilasifen.infrastructure.db.repositories.certificates import (
    SqlAlchemyCertificateRepository,
)
from kilasifen.infrastructure.db.repositories.documents import (
    SqlAlchemyDocumentRepository,
)
from kilasifen.infrastructure.db.repositories.emitters import (
    SqlAlchemyEmitterRepository,
)
from kilasifen.infrastructure.db.repositories.events import SqlAlchemyEventRepository
from kilasifen.infrastructure.db.repositories.jobs import SqlAlchemyJobRepository
from kilasifen.infrastructure.db.session import (
    build_engine,
    build_session_factory,
    session_scope,
)
from kilasifen.infrastructure.jobs.workers import process_event_job
from kilasifen.infrastructure.sifen.event import KilaSifenEventGateway
from kilasifen.infrastructure.sifen.query import KilaSifenQueryGateway
from kilasifen.testing.database import managed_test_database_url
from tests._fake_sifen import fake_sifen
from tests.api.test_events_api import RecordingEventQueue, _seed_event_context
from tests.application.test_event_attempt_transactions import (
    _Context,
    _Gateway,
    _load,
    _Query,
    _run,
    _session,
)

_REFUSED = TaxEnvironmentError(
    "sifen.environment_not_allowed",
    details={"tax_environment": "production", "allowed": ["test"]},
)


@pytest.fixture
def cancellation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_Context]:
    """A queued cancellation of a test emitter's document."""

    monkeypatch.setattr(
        event_service_module,
        "build_signed_cancel_event_group_xml",
        lambda **_: "<gGroupGesEve>evento firmado</gGroupGesEve>",
    )
    with managed_test_database_url(tmp_path=tmp_path, name="event_env") as url:
        key = Fernet.generate_key().decode()
        store = EncryptedCertificateStore(key)
        engine = build_engine(url)
        Base.metadata.create_all(engine)
        factory = build_session_factory(engine)
        _seed_event_context(session_factory=factory, certificate_store=store)
        with session_scope(factory) as session:
            event, job = EventService(
                event_repository=SqlAlchemyEventRepository(session),
                emitter_repository=SqlAlchemyEmitterRepository(session, store),
                document_repository=SqlAlchemyDocumentRepository(session),
                certificate_repository=SqlAlchemyCertificateRepository(session),
                job_repository=SqlAlchemyJobRepository(session),
                certificate_store=store,
                submission_gateway=_Gateway(),
                queue=RecordingEventQueue(),
                database_url=url,
                encryption_key=key,
            ).cancel_document(
                emitter_id="emitter-1",
                document_id="doc-fe-recent",
                motivo="Cancelacion de prueba",
            )
        yield _Context(url, key, job.id, event.id)


class _RefusingGateway(_Gateway):
    def submit_prepared(self, **kwargs):
        raise _REFUSED


class _RefusingQuery(_Query):
    def query_document(self, **kwargs):
        self.calls += 1
        raise _REFUSED


def _attempt(*, after_uncertain_attempt: bool = False) -> EventAttempt:
    return EventAttempt(
        job_id="job-1",
        event_id="event-1",
        attempt_number=1,
        request_xml="<rEnviEventoDe/>",
        emitter=None,
        certificate_bytes=b"",
        certificate_password="",
        event_type="cancel_document",
        document_cdc="01444444017001001000000012026042711234567895",
        after_uncertain_attempt=after_uncertain_attempt,
    )


def _move_emitter_to_production(context: _Context) -> None:
    # An installation moved back to test, with an emitter of production whose
    # document and event were recorded as production.
    with _session(context) as session:
        session.execute(
            update(EmitterModel)
            .where(EmitterModel.id == "emitter-1")
            .values(tax_environment="production")
        )
        for table in (DocumentModel, EventModel):
            session.execute(
                update(table)
                .where(table.emitter_id == "emitter-1")
                .values(sifen_environment="production")
            )


def test_a_refusal_at_send_time_is_final(cancellation: _Context) -> None:
    result = run_event_attempt(_RefusingGateway(), None, _attempt())
    event, job = _load(cancellation)

    updated_event, updated_job, protocol = result.apply(event, job)

    assert isinstance(result, EventEnvironmentRefused)
    assert updated_event.status == "failed"
    assert updated_job.status == "failed"
    assert updated_job.error_snapshot["category"] == "environment_refused"
    assert updated_job.error_snapshot["code"] == "sifen.environment_not_allowed"
    assert protocol is None


def test_a_refused_reconciliation_leaves_the_event_for_an_operator(
    cancellation: _Context,
) -> None:
    gateway = _Gateway()
    query = _RefusingQuery()

    result = run_event_attempt(
        gateway, query, _attempt(after_uncertain_attempt=True)
    )
    event, job = _load(cancellation)
    updated_event, updated_job, _ = result.apply(event, job)

    assert query.calls == 1
    assert gateway.submitted_requests == []
    assert updated_event.status == "reconciliation_required"
    assert updated_job.status == "failed"
    assert updated_job.error_snapshot["category"] == "environment_refused"


def test_a_test_installation_never_sends_an_event_of_a_production_emitter(
    cancellation: _Context, monkeypatch
) -> None:
    _move_emitter_to_production(cancellation)

    with fake_sifen(monkeypatch) as sifen:
        payload = process_event_job(
            job_id=cancellation.job_id,
            database_url=cancellation.database_url,
            encryption_key=cancellation.encryption_key,
            submission_gateway=KilaSifenEventGateway("test"),
            query_gateway=KilaSifenQueryGateway("test"),
        )

    event, job = _load(cancellation)
    assert sifen.calls == []
    assert payload["retryable"] is False
    assert event.status == "failed"
    assert event.sifen_request_xml is None
    assert job.status == "failed"
    assert job.error_snapshot["category"] == "environment_refused"
    assert job.error_snapshot["details"] == {
        "tax_environment": "production",
        "allowed": ["test"],
    }


def test_an_uncertain_event_refused_at_preparation_is_not_failed(
    cancellation: _Context, monkeypatch
) -> None:
    with _session(cancellation) as session:
        events = SqlAlchemyEventRepository(session)
        events.save(replace(events.get(cancellation.event_id), status="retry_pending"))
    _move_emitter_to_production(cancellation)

    with fake_sifen(monkeypatch) as sifen:
        _run(cancellation, KilaSifenEventGateway("test"))

    event, job = _load(cancellation)
    assert sifen.calls == []
    assert event.status == "reconciliation_required"
    assert job.error_snapshot["category"] == "environment_refused"


@pytest.mark.parametrize(
    ("table", "record"),
    [(EventModel, "event"), (DocumentModel, "document")],
)
def test_an_event_whose_record_disagrees_with_its_emitter_is_never_sent(
    cancellation: _Context, monkeypatch, table, record: str
) -> None:
    with _session(cancellation) as session:
        session.execute(update(table).values(sifen_environment="production"))

    with fake_sifen(monkeypatch) as sifen:
        _run(cancellation, KilaSifenEventGateway("production"))

    event, job = _load(cancellation)
    assert sifen.calls == []
    assert event.status == "failed"
    assert event.sifen_request_xml is None
    assert job.error_snapshot["category"] == "environment_refused"
    assert job.error_snapshot["code"] == "sifen.environment_mismatch"
    assert job.error_snapshot["details"]["record"] == record
