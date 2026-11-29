"""Document jobs reach the SIFEN host of their emitter, and only it (ADR-0006).

The worker, the emission engine, the signer and the engine transport are the
real ones; only the HTTP session is a double (``tests._fake_sifen``), so each
test sees where every request was addressed and nothing leaves the process.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import update

from kilasifen.config import Settings
from kilasifen.domain.certificates.models import Certificate
from kilasifen.domain.common.paraguay_time import paraguay_now
from kilasifen.domain.jobs.models import Job
from kilasifen.infrastructure.crypto.certificate_store import EncryptedCertificateStore
from kilasifen.infrastructure.db.base import Base
from kilasifen.infrastructure.db.models import DocumentModel, EmitterModel, JobModel
from kilasifen.infrastructure.db.repositories.certificates import (
    SqlAlchemyCertificateRepository,
)
from kilasifen.infrastructure.db.repositories.documents import (
    SqlAlchemyDocumentRepository,
)
from kilasifen.infrastructure.db.repositories.emitters import (
    SqlAlchemyEmitterRepository,
)
from kilasifen.infrastructure.db.repositories.jobs import SqlAlchemyJobRepository
from kilasifen.infrastructure.db.repositories.stampings import (
    SqlAlchemyStampingRepository,
)
from kilasifen.infrastructure.db.session import (
    build_engine,
    build_session_factory,
    session_scope,
)
from kilasifen.infrastructure.jobs import workers
from kilasifen.infrastructure.jobs.workers import process_document_job
from kilasifen.infrastructure.sifen.de_facts import paraguay_today
from kilasifen.testing.database import managed_test_database_url
from kilasifen.testing.typed_documents import (
    factura_payload,
    fictional_emitter,
    fictional_stamping,
    typed_document,
)
from tests._fake_sifen import PRODUCTION_HOST, TEST_HOST, fake_sifen

_CERTIFICATE = Path(__file__).resolve().parents[1] / "test_cert.pfx"
_CERTIFICATE_PASSWORD = "test1234"
_KEY = Fernet.generate_key().decode()
#: Fictitious emitters: (id, RUC, DV, environment).
_TEST_EMITTER = ("emitter-test", "44444401", "7", "test")
_PRODUCTION_EMITTER = ("emitter-production", "80111111", "0", "production")


def _production_installation() -> Settings:
    """The configuration validator's only way to reach SIFEN production."""

    return Settings(
        environment="production",
        sifen_environment="production",
        enable_production=True,
        api_keys=["boundary-bootstrap-key"],
        encryption_key=_KEY,
        database_url="postgresql://kila@db.internal/kila",
        redis_url="redis://redis.internal:6379/0",
    )


def _test_installation() -> Settings:
    return Settings(environment="test", sifen_environment="test")


@pytest.fixture
def database(tmp_path: Path) -> Iterator[str]:
    with managed_test_database_url(tmp_path=tmp_path, name="boundary") as url:
        Base.metadata.create_all(build_engine(url))
        yield url


def _use(monkeypatch, settings: Settings) -> None:
    monkeypatch.setattr(workers, "get_settings", lambda: settings)


def _seed_emitter(database: str, emitter: tuple[str, str, str, str]) -> None:
    emitter_id, ruc, dv, tax_environment = emitter
    store = EncryptedCertificateStore(_KEY)
    now = datetime.now(timezone.utc)
    with session_scope(build_session_factory(build_engine(database))) as session:
        SqlAlchemyEmitterRepository(session, store).save(
            fictional_emitter(
                id=emitter_id, ruc=ruc, dv=dv, tax_environment=tax_environment
            )
        )
        SqlAlchemyCertificateRepository(session).save(
            Certificate(
                id=f"cert-{emitter_id}",
                emitter_id=emitter_id,
                logical_name="principal",
                encrypted_p12=store.encrypt_bytes(_CERTIFICATE.read_bytes()),
                encrypted_password=store.encrypt_text(_CERTIFICATE_PASSWORD),
                fingerprint=None,
                serial_number=None,
                subject_summary=None,
                detected_ruc=ruc,
                valid_from=None,
                valid_until=None,
                is_active=True,
                status="uploaded",
                created_at=now,
                updated_at=now,
            )
        )
        stamping = fictional_stamping()
        SqlAlchemyStampingRepository(session).save(
            replace(stamping, id=f"stamp-{emitter_id}", emitter_id=emitter_id)
        )


def _seed_document(
    database: str, *, emitter_id: str, name: str, number: int, **changes
) -> str:
    """Queue one typed factura of ``emitter_id``; returns its job id."""

    issued_now = paraguay_now().strftime("%Y-%m-%dT%H:%M:%S")
    document = replace(
        typed_document(factura_payload(numero=number, fecha_emision=issued_now)),
        id=f"doc-{name}",
        emitter_id=emitter_id,
        **changes,
    )
    now = datetime.now(timezone.utc)
    job = Job(
        id=f"job-{name}",
        emitter_id=emitter_id,
        related_entity_type="document",
        related_entity_id=document.id,
        job_type="document.emit",
        status="queued",
        attempts=0,
        error_snapshot=None,
        scheduled_at=now,
        started_at=None,
        finished_at=None,
        worker_correlation_id=None,
        created_at=now,
        updated_at=now,
    )
    with session_scope(build_session_factory(build_engine(database))) as session:
        SqlAlchemyDocumentRepository(session).save(document)
        SqlAlchemyJobRepository(session).save(job)
    return job.id


def _run(database: str, job_id: str) -> dict[str, str]:
    return process_document_job(
        job_id=job_id,
        database_url=database,
        encryption_key=_KEY,
        current_date=paraguay_today(),
    )


def _load(database: str, name: str):
    with session_scope(build_session_factory(build_engine(database))) as session:
        document = SqlAlchemyDocumentRepository(session).get(f"doc-{name}")
        job = SqlAlchemyJobRepository(session).get(f"job-{name}")
    return document, job


def test_a_production_installation_issues_a_test_emitter_against_the_test_host(
    monkeypatch, database: str
) -> None:
    _use(monkeypatch, _production_installation())
    _seed_emitter(database, _TEST_EMITTER)
    jobs = [
        _seed_document(database, emitter_id="emitter-test", name=name, number=number)
        for number, name in enumerate(("first", "second"), start=1)
    ]

    with fake_sifen(monkeypatch) as sifen:
        results = [_run(database, job_id) for job_id in jobs]

    assert [result["document_status"] for result in results] == ["approved"] * 2
    assert [(call.host, call.service) for call in sifen.calls] == [
        (TEST_HOST, "recep_de"),
        (TEST_HOST, "recep_de"),
    ]
    assert PRODUCTION_HOST not in sifen.hosts
    document, _ = _load(database, "first")
    assert "consultas-test/qr?" in document.signed_xml


def test_a_production_installation_sends_interleaved_emitters_to_their_hosts(
    monkeypatch, database: str
) -> None:
    _use(monkeypatch, _production_installation())
    _seed_emitter(database, _TEST_EMITTER)
    _seed_emitter(database, _PRODUCTION_EMITTER)
    order = [
        ("t1", "emitter-test", 1),
        ("p1", "emitter-production", 1),
        ("p2", "emitter-production", 2),
        ("t2", "emitter-test", 2),
    ]
    jobs = [
        _seed_document(database, emitter_id=emitter_id, name=name, number=number)
        for name, emitter_id, number in order
    ]

    with fake_sifen(monkeypatch) as sifen:
        results = [_run(database, job_id) for job_id in jobs]

    assert [result["document_status"] for result in results] == ["approved"] * 4
    assert sifen.hosts == [TEST_HOST, PRODUCTION_HOST, PRODUCTION_HOST, TEST_HOST]
    production, _ = _load(database, "p1")
    test, _ = _load(database, "t1")
    assert "consultas/qr?" in production.signed_xml
    assert "consultas-test/qr?" in test.signed_xml


def test_a_test_installation_refuses_a_production_emitter_at_send_time(
    monkeypatch, database: str
) -> None:
    # A production emitter left by an installation moved back to test.
    _use(monkeypatch, _test_installation())
    _seed_emitter(database, _PRODUCTION_EMITTER)
    job_id = _seed_document(
        database, emitter_id="emitter-production", name="refused", number=1
    )

    with fake_sifen(monkeypatch) as sifen:
        result = _run(database, job_id)

    document, job = _load(database, "refused")
    assert sifen.calls == []
    assert result["job_status"] == "failed"
    assert document.internal_status == "failed"
    assert document.signed_xml is None
    assert document.sifen_request_xml is None
    assert job.error_snapshot["category"] == "environment_refused"
    assert job.error_snapshot["code"] == "sifen.environment_not_allowed"
    assert job.error_snapshot["details"] == {
        "tax_environment": "production",
        "allowed": ["test"],
    }


def test_a_refused_reconciliation_leaves_the_document_pending(
    monkeypatch, database: str
) -> None:
    _use(monkeypatch, _test_installation())
    _seed_emitter(database, _PRODUCTION_EMITTER)
    job_id = _seed_document(
        database,
        emitter_id="emitter-production",
        name="pending",
        number=1,
        internal_status="retry_pending",
        cdc="01801111110001001000000122026112911234567896",
        signed_xml="<rDE/>",
    )

    with fake_sifen(monkeypatch) as sifen:
        _run(database, job_id)

    document, job = _load(database, "pending")
    assert sifen.calls == []
    assert document.internal_status == "retry_pending"
    assert job.status == "failed"
    assert job.error_snapshot["category"] == "environment_refused"


def test_a_refused_job_is_not_retried_by_itself(monkeypatch, database: str) -> None:
    _use(monkeypatch, _test_installation())
    _seed_emitter(database, _PRODUCTION_EMITTER)
    job_id = _seed_document(
        database, emitter_id="emitter-production", name="final", number=1
    )

    with fake_sifen(monkeypatch) as sifen:
        first = _run(database, job_id)
        again = _run(database, job_id)

    _, job = _load(database, "final")
    assert sifen.calls == []
    assert first["job_status"] == again["job_status"] == "failed"
    assert job.attempts == 1


# --- The record, the emitter and the host must agree ------------------------


def _tamper(database: str, *, emitter=None, document=None, **document_values):
    """Write a disagreement the API no longer allows straight into the rows."""

    engine = build_engine(database)
    with engine.begin() as connection:
        if emitter is not None:
            connection.execute(
                update(EmitterModel)
                .where(EmitterModel.id == "emitter-test")
                .values(tax_environment=emitter)
            )
        values = dict(document_values)
        if document is not None:
            values["sifen_environment"] = document
        if values:
            connection.execute(
                update(DocumentModel)
                .where(DocumentModel.id == "doc-t")
                .values(**values)
            )
    engine.dispose()


def _queue_again(database: str) -> None:
    """Leave an issued document waiting for a resend of its signed DE."""

    _tamper(database, internal_status="queued", sifen_status=None)
    engine = build_engine(database)
    with engine.begin() as connection:
        connection.execute(
            update(JobModel)
            .where(JobModel.id == "job-t")
            .values(status="queued", finished_at=None)
        )
    engine.dispose()


def _assert_refused(database: str, sifen, code: str) -> None:
    document, job = _load(database, "t")
    assert sifen.calls == []
    assert job.status == "failed"
    assert job.error_snapshot["category"] == "environment_refused"
    assert job.error_snapshot["code"] == code


@pytest.mark.parametrize(
    ("emitter", "document", "code"),
    [
        ("production", None, "sifen.environment_mismatch"),
        (None, "production", "sifen.environment_mismatch"),
        ("staging", None, "sifen.environment_unknown"),
        (None, "staging", "sifen.environment_unknown"),
    ],
)
def test_a_document_that_disagrees_with_its_emitter_is_never_sent(
    monkeypatch, database: str, emitter, document, code: str
) -> None:
    _use(monkeypatch, _production_installation())
    _seed_emitter(database, _TEST_EMITTER)
    job_id = _seed_document(database, emitter_id="emitter-test", name="t", number=1)
    _tamper(database, emitter=emitter, document=document)

    with fake_sifen(monkeypatch) as sifen:
        _run(database, job_id)

    _assert_refused(database, sifen, code)
    stored, _ = _load(database, "t")
    assert stored.internal_status == "failed"
    assert stored.sifen_request_xml is None


def test_the_same_signed_document_travels_again_to_its_own_host(
    monkeypatch, database: str
) -> None:
    _use(monkeypatch, _production_installation())
    _seed_emitter(database, _TEST_EMITTER)
    job_id = _seed_document(database, emitter_id="emitter-test", name="t", number=1)
    with fake_sifen(monkeypatch):
        _run(database, job_id)
    signed, _ = _load(database, "t")
    _queue_again(database)

    with fake_sifen(monkeypatch) as sifen:
        result = _run(database, job_id)

    resent, _ = _load(database, "t")
    assert result["document_status"] == "approved"
    assert sifen.hosts == [TEST_HOST]
    assert resent.signed_xml == signed.signed_xml


def test_a_test_signed_document_never_travels_to_production(
    monkeypatch, database: str
) -> None:
    _use(monkeypatch, _production_installation())
    _seed_emitter(database, _TEST_EMITTER)
    job_id = _seed_document(database, emitter_id="emitter-test", name="t", number=1)
    with fake_sifen(monkeypatch):
        _run(database, job_id)
    _queue_again(database)
    # Both the record and the emitter rewritten to production by hand: only
    # the QR link of the signed DE still tells where it was signed for.
    _tamper(database, emitter="production", document="production")

    with fake_sifen(monkeypatch) as sifen:
        _run(database, job_id)

    _assert_refused(database, sifen, "sifen.environment_qr_mismatch")
    document, _ = _load(database, "t")
    assert document.internal_status == "failed"
    assert "consultas-test/qr?" in document.signed_xml


# --- The sandbox follows the emitter ----------------------------------------


def _with_directive(database: str, name: str, outcome: str) -> None:
    """Store a sandbox directive on the document, bypassing the API."""

    with session_scope(build_session_factory(build_engine(database))) as session:
        documents = SqlAlchemyDocumentRepository(session)
        document = documents.get(f"doc-{name}")
        snapshot = {
            **document.payload_snapshot,
            "sandbox": {"version": 1, "outcome": outcome},
        }
        documents.save(replace(document, payload_snapshot=snapshot))


def test_a_stored_directive_of_a_production_emitter_is_refused_when_resolved(
    monkeypatch, database: str
) -> None:
    _use(monkeypatch, _production_installation())
    _seed_emitter(database, _PRODUCTION_EMITTER)
    job_id = _seed_document(
        database, emitter_id="emitter-production", name="faked", number=1
    )
    _with_directive(database, "faked", "approved")

    with fake_sifen(monkeypatch) as sifen:
        result = _run(database, job_id)

    document, job = _load(database, "faked")
    assert sifen.calls == []
    assert result["document_status"] == "failed"
    assert document.sifen_response_raw is None
    assert job.error_snapshot["category"] == "environment_refused"
    assert job.error_snapshot["code"] == "sandbox.test_emitter_required"


def test_a_test_emitter_gets_its_sandbox_outcome_in_a_production_installation(
    monkeypatch, database: str
) -> None:
    _use(monkeypatch, _production_installation())
    _seed_emitter(database, _TEST_EMITTER)
    job_id = _seed_document(
        database, emitter_id="emitter-test", name="sandbox", number=1
    )
    _with_directive(database, "sandbox", "approved")

    with fake_sifen(monkeypatch) as sifen:
        result = _run(database, job_id)

    document, _ = _load(database, "sandbox")
    assert sifen.calls == []
    assert result["document_status"] == "approved"
    assert "<sandboxSifenResponse" in document.sifen_response_raw


# --- A signed DE in doubt is only reconciled where it was signed -----------


def _leave_in_doubt(monkeypatch, database: str, job_id: str) -> None:
    """First attempt signs the DE and gets an unreadable answer."""

    with fake_sifen(monkeypatch) as sifen:
        sifen.answers["recep_de"] = "<notAnAnswer/>"
        assert _run(database, job_id)["document_status"] == "retry_pending"


def _rewrite_emitter_and_document(database: str, name: str, environment: str):
    engine = build_engine(database)
    with engine.begin() as connection:
        connection.execute(
            update(EmitterModel)
            .where(EmitterModel.id == f"emitter-{name}")
            .values(tax_environment=environment)
        )
        connection.execute(
            update(DocumentModel)
            .where(DocumentModel.id == f"doc-{name}")
            .values(sifen_environment=environment)
        )
    engine.dispose()


@pytest.mark.parametrize(
    ("emitter", "rewritten_to", "signed_for"),
    [
        (_TEST_EMITTER, "production", "consultas-test/qr?"),
        (_PRODUCTION_EMITTER, "test", "consultas/qr?"),
    ],
)
def test_a_document_in_doubt_is_never_reconciled_in_the_other_environment(
    monkeypatch, database: str, emitter, rewritten_to: str, signed_for: str
) -> None:
    _use(monkeypatch, _production_installation())
    _seed_emitter(database, emitter)
    name = emitter[0].removeprefix("emitter-")
    job_id = _seed_document(database, emitter_id=emitter[0], name=name, number=1)
    _leave_in_doubt(monkeypatch, database, job_id)
    signed, _ = _load(database, name)
    assert signed_for in signed.signed_xml
    # Both rows rewritten by hand: only the signed QR still tells the truth.
    _rewrite_emitter_and_document(database, name, rewritten_to)

    with fake_sifen(monkeypatch) as sifen:
        result = _run(database, job_id)
        again = _run(database, job_id)

    document, job = _load(database, name)
    assert sifen.calls == []
    # The doubt is kept: never failed, never queued for a blind resend.
    assert result["document_status"] == again["document_status"] == "retry_pending"
    assert document.internal_status == "retry_pending"
    assert document.signed_xml == signed.signed_xml
    assert job.status == "failed"
    assert job.error_snapshot["category"] == "environment_refused"
    assert job.error_snapshot["code"] == "sifen.environment_qr_mismatch"


def test_a_document_with_a_cdc_and_no_signed_de_is_never_reconciled(
    monkeypatch, database: str
) -> None:
    _use(monkeypatch, _production_installation())
    _seed_emitter(database, _TEST_EMITTER)
    job_id = _seed_document(
        database,
        emitter_id="emitter-test",
        name="unsigned",
        number=1,
        internal_status="retry_pending",
        cdc="01444444017001001000000122026112911234567896",
    )

    with fake_sifen(monkeypatch) as sifen:
        _run(database, job_id)

    document, job = _load(database, "unsigned")
    assert sifen.calls == []
    assert document.internal_status == "retry_pending"
    assert job.error_snapshot["code"] == "sifen.environment_qr_mismatch"
    assert job.error_snapshot["details"]["qr_present"] is False
