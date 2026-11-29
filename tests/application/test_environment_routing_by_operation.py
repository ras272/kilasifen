"""One installation, two emitters: every operation reaches its own host.

ADR-0006's core promise at worker and service level. The installation
reaches production and holds a test emitter and a production emitter. Each
operation (cancellation, inutilization, nomination, the xContEv
verification query, RUC and CDC queries through the query service, and the
worker's reconciliation by CDC) is run for both emitters, interleaved, and
asserted to target the host of its emitter. Gateways, signers, the event
builders and the engine transport are real; only the HTTP session is the
double of ``tests._fake_sifen``, which records the server of every request.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from kilasifen.application.events.service import EventService
from kilasifen.application.queries.service import QueryService
from kilasifen.config import Settings
from kilasifen.domain.certificates.models import Certificate
from kilasifen.domain.jobs.models import Job
from kilasifen.infrastructure.crypto.certificate_store import EncryptedCertificateStore
from kilasifen.infrastructure.db.base import Base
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
from kilasifen.infrastructure.db.repositories.inutilized_number_ranges import (
    SqlAlchemyInutilizedNumberRangeRepository,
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
from kilasifen.infrastructure.jobs.workers import (
    process_document_job,
    process_event_job,
)
from kilasifen.infrastructure.sifen.de_facts import paraguay_today
from kilasifen.infrastructure.sifen.event import KilaSifenEventGateway
from kilasifen.infrastructure.sifen.query import KilaSifenQueryGateway
from kilasifen.infrastructure.sifen.typed_xml_builder import (
    DCARQR_PENDING_SIGNATURE,
    build_typed_document_xml,
)
from kilasifen.testing.database import managed_test_database_url
from kilasifen.testing.typed_documents import (
    FICTIONAL_RECEIVER,
    factura_payload,
    fictional_emitter,
    fictional_stamping,
    typed_document,
)
from tests._fake_sifen import PRODUCTION_HOST, TEST_HOST, fake_sifen
from tests.api.test_events_api import RecordingEventQueue

_CERTIFICATE = Path(__file__).resolve().parents[1] / "test_cert.pfx"
_KEY = Fernet.generate_key().decode()
_HOSTS = {"test": TEST_HOST, "production": PRODUCTION_HOST}
_QR_LINKS = {
    "test": "https://ekuatia.set.gov.py/consultas-test/qr?nVersion=150",
    "production": "https://ekuatia.set.gov.py/consultas/qr?nVersion=150",
}
#: Fictitious emitters, by environment: (RUC, DV).
_RUCS = {"test": ("44444401", "7"), "production": ("80111111", "0")}
#: Both emitters, interleaved in every test.
_ORDER = ("test", "production", "production", "test")
_INNOMINADO = {"naturaleza": 2, "tipo_operacion": 2, "tipo_documento_identidad": 5}
_RECEPTOR = {
    "naturaleza": 1,
    "tipo_operacion": 1,
    "tipo_contribuyente": 2,
    "ruc": "80025298-5",
    "razon_social": "CLIENTE FICTICIO SA",
}


@dataclass
class _Installation:
    database: str
    store: EncryptedCertificateStore

    def session(self):
        return session_scope(build_session_factory(build_engine(self.database)))


def _production_reach() -> Settings:
    return Settings(
        environment="production",
        sifen_environment="production",
        enable_production=True,
        api_keys=["routing-bootstrap-key"],
        encryption_key=_KEY,
        database_url="postgresql://kila@db.internal/kila",
        redis_url="redis://redis.internal:6379/0",
    )


@pytest.fixture
def installation(tmp_path: Path, monkeypatch) -> Iterator[_Installation]:
    monkeypatch.setattr(workers, "get_settings", _production_reach)
    with managed_test_database_url(tmp_path=tmp_path, name="by_operation") as url:
        Base.metadata.create_all(build_engine(url))
        installed = _Installation(database=url, store=EncryptedCertificateStore(_KEY))
        for environment in _RUCS:
            _seed_emitter(installed, environment)
        yield installed


def _seed_emitter(installation: _Installation, environment: str) -> None:
    ruc, dv = _RUCS[environment]
    now = datetime.now(timezone.utc)
    store = installation.store
    emitter = fictional_emitter(
        id=environment, ruc=ruc, dv=dv, tax_environment=environment
    )
    with installation.session() as session:
        SqlAlchemyEmitterRepository(session, store).save(emitter)
        SqlAlchemyCertificateRepository(session).save(
            Certificate(
                id=f"cert-{environment}",
                emitter_id=environment,
                logical_name="principal",
                encrypted_p12=store.encrypt_bytes(_CERTIFICATE.read_bytes()),
                encrypted_password=store.encrypt_text("test1234"),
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
            replace(stamping, id=f"stamp-{environment}", emitter_id=environment)
        )
        documents = SqlAlchemyDocumentRepository(session)
        for name, cliente in (("fe", FICTIONAL_RECEIVER), ("innominado", _INNOMINADO)):
            documents.save(_signed_invoice(emitter, name, cliente=dict(cliente)))


def _signed_invoice(emitter, name: str, *, cliente: dict, **changes):
    """An approved factura of ``emitter``, signed for its environment."""

    environment = emitter.tax_environment
    document = typed_document(factura_payload(cliente=cliente))
    built = build_typed_document_xml(
        document=document, emitter=emitter, stamping=fictional_stamping()
    ).generated_xml
    signed = built.replace(DCARQR_PENDING_SIGNATURE, _QR_LINKS[environment])
    now = datetime.now(timezone.utc)
    values = {
        "internal_status": "approved",
        "sifen_status": "approved",
        "sifen_approved_at": now,
        **changes,
    }
    return replace(
        document,
        id=f"{name}-{environment}",
        emitter_id=environment,
        cdc=re.search(r'<DE Id="(\d{44})"', signed).group(1),
        signed_xml=signed,
        **values,
    )


def _event_service(session, installation: _Installation) -> EventService:
    store = installation.store
    return EventService(
        event_repository=SqlAlchemyEventRepository(session),
        emitter_repository=SqlAlchemyEmitterRepository(session, store),
        document_repository=SqlAlchemyDocumentRepository(session),
        certificate_repository=SqlAlchemyCertificateRepository(session),
        job_repository=SqlAlchemyJobRepository(session),
        certificate_store=store,
        submission_gateway=KilaSifenEventGateway("production"),
        inutilized_range_repository=SqlAlchemyInutilizedNumberRangeRepository(
            session
        ),
        stamping_repository=SqlAlchemyStampingRepository(session),
        queue=RecordingEventQueue(),
        database_url=installation.database,
        encryption_key=_KEY,
        deployment_tax_environment="production",
    )


def _run_event(installation: _Installation, job_id: str) -> dict:
    return process_event_job(
        job_id=job_id,
        database_url=installation.database,
        encryption_key=_KEY,
        submission_gateway=KilaSifenEventGateway("production"),
        query_gateway=KilaSifenQueryGateway("production"),
    )


def _queue_event(installation: _Installation, create) -> str:
    with installation.session() as session:
        _event, job = create(_event_service(session, installation))[:2]
    return job.id


def _expected(service: str) -> list[tuple[str, str]]:
    return [(_HOSTS[environment], service) for environment in _ORDER]


def _calls(sifen) -> list[tuple[str, str]]:
    return [(call.host, call.service) for call in sifen.calls]


def test_each_cancellation_reaches_its_emitters_host(
    installation: _Installation, monkeypatch
) -> None:
    jobs = []
    for environment in _ORDER[:2]:
        jobs.append(
            _queue_event(
                installation,
                lambda service, env=environment: service.cancel_document(
                    emitter_id=env,
                    document_id=f"fe-{env}",
                    motivo="Cancelacion por error de carga",
                ),
            )
        )

    with fake_sifen(monkeypatch) as sifen:
        results = [_run_event(installation, job_id) for job_id in jobs]

    assert [result["event_status"] for result in results] == ["approved"] * 2
    assert _calls(sifen) == _expected("evento")[:2]


def test_each_inutilization_reaches_its_emitters_host(
    installation: _Installation, monkeypatch
) -> None:
    jobs = [
        _queue_event(
            installation,
            lambda service, env=environment, first=index * 10 + 30: (
                service.inutilize_numbers(
                    emitter_id=env,
                    timbrado=fictional_stamping().number,
                    document_type="factura",
                    establishment="001",
                    point="001",
                    numero_desde=first,
                    numero_hasta=first + 5,
                    motivo="Rango no utilizado por contingencia",
                )
            ),
        )
        for index, environment in enumerate(_ORDER)
    ]

    with fake_sifen(monkeypatch) as sifen:
        results = [_run_event(installation, job_id) for job_id in jobs]

    assert [result["event_status"] for result in results] == ["approved"] * 4
    assert _calls(sifen) == _expected("evento")


def test_each_nomination_reaches_its_emitters_host(
    installation: _Installation, monkeypatch
) -> None:
    jobs = [
        _queue_event(
            installation,
            lambda service, env=environment: service.nominate_document(
                emitter_id=env,
                document_id=f"innominado-{env}",
                motivo="Nominacion de la factura",
                receptor=dict(_RECEPTOR),
            ),
        )
        for environment in _ORDER[:2]
    ]

    with fake_sifen(monkeypatch) as sifen:
        results = [_run_event(installation, job_id) for job_id in jobs]

    assert [result["event_status"] for result in results] == ["approved"] * 2
    assert _calls(sifen) == _expected("evento")[:2]


def test_each_cancellation_is_verified_in_its_emitters_environment(
    installation: _Installation, monkeypatch
) -> None:
    """An uncertain cancellation is first read back from xContEv (F70)."""

    jobs = []
    for environment in _ORDER[:2]:
        job_id = _queue_event(
            installation,
            lambda service, env=environment: service.cancel_document(
                emitter_id=env,
                document_id=f"fe-{env}",
                motivo="Cancelacion por error de carga",
            ),
        )
        with installation.session() as session:
            events = SqlAlchemyEventRepository(session)
            jobs_repository = SqlAlchemyJobRepository(session)
            event = events.get(jobs_repository.get(job_id).related_entity_id)
            events.save(replace(event, status="retry_pending"))
        jobs.append(job_id)

    with fake_sifen(monkeypatch) as sifen:
        for job_id in jobs:
            _run_event(installation, job_id)

    # The verification query is the only call: its 0420 leaves the event for
    # an operator and nothing is sent.
    assert _calls(sifen) == _expected("cons_de")[:2]


def test_each_query_through_the_service_reaches_its_emitters_host(
    installation: _Installation, monkeypatch
) -> None:
    with fake_sifen(monkeypatch) as sifen, installation.session() as session:
        service = QueryService(
            emitter_repository=SqlAlchemyEmitterRepository(session, installation.store),
            certificate_repository=SqlAlchemyCertificateRepository(session),
            document_repository=SqlAlchemyDocumentRepository(session),
            job_repository=SqlAlchemyJobRepository(session),
            certificate_store=installation.store,
            query_gateway=KilaSifenQueryGateway(
                "production", sleep=lambda _seconds: None
            ),
        )
        for environment in _ORDER:
            service.query_ruc(emitter_id=environment, ruc="80025298-5")
            service.query_document(
                emitter_id=environment, document_id=f"fe-{environment}"
            )

    assert _calls(sifen) == [
        (_HOSTS[environment], service_name)
        for environment in _ORDER
        for service_name in ("cons_ruc", "cons_de")
    ]


def test_each_reconciliation_of_the_worker_reaches_its_emitters_host(
    installation: _Installation, monkeypatch
) -> None:
    now = datetime.now(timezone.utc)
    jobs = []
    with installation.session() as session:
        documents = SqlAlchemyDocumentRepository(session)
        for index, environment in enumerate(_ORDER):
            emitter = SqlAlchemyEmitterRepository(session, installation.store).get(
                environment
            )
            document = documents.save(
                replace(
                    _signed_invoice(
                        emitter,
                        f"doubt{index}",
                        cliente=dict(FICTIONAL_RECEIVER),
                        internal_status="retry_pending",
                        sifen_status="retry_pending",
                        sifen_approved_at=None,
                    ),
                    sifen_request_xml="<rEnviDe/>",
                )
            )
            job = SqlAlchemyJobRepository(session).save(
                Job(
                    id=f"job-doubt{index}",
                    emitter_id=environment,
                    related_entity_type="document",
                    related_entity_id=document.id,
                    job_type="document.emit",
                    status="retry_scheduled",
                    attempts=1,
                    error_snapshot=None,
                    scheduled_at=now,
                    started_at=now,
                    finished_at=None,
                    worker_correlation_id=None,
                    created_at=now,
                    updated_at=now,
                )
            )
            jobs.append(job.id)

    with fake_sifen(monkeypatch) as sifen:
        results = [
            process_document_job(
                job_id=job_id,
                database_url=installation.database,
                encryption_key=_KEY,
                current_date=paraguay_today(),
            )
            for job_id in jobs
        ]

    # 0420 everywhere: each document goes back to the queue of its own host.
    assert [result["document_status"] for result in results] == ["queued"] * 4
    assert _calls(sifen) == _expected("cons_de")
