from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from kilasifen.api.app import create_app
from kilasifen.api.deps import get_query_service
from kilasifen.application.queries.service import QueryService
from kilasifen.config import get_settings
from kilasifen.domain.certificates.models import Certificate
from kilasifen.domain.documents.models import Document
from kilasifen.domain.emitters.models import Emitter
from kilasifen.domain.jobs.models import Job
from kilasifen.engine.sdk.errors import SifenUnexpectedResponseError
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
from kilasifen.infrastructure.db.repositories.jobs import SqlAlchemyJobRepository
from kilasifen.infrastructure.db.session import (
    build_engine,
    build_session_factory,
    session_scope,
)
from kilasifen.infrastructure.sifen.query import DocumentQueryOutcome, RucQueryOutcome
from kilasifen.testing.database import managed_test_database_url
from kilasifen.testing.typed_documents import (
    FICTIONAL_EMITTER_DV,
    FICTIONAL_EMITTER_RUC,
)
from tests._fake_sifen import TEST_QR_FIELD

API_KEY = "secret-key"


@pytest.fixture(autouse=True)
def clear_settings_cache() -> Iterator[None]:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:
    with managed_test_database_url(tmp_path=tmp_path, name="queries") as database_url:
        encryption_key = Fernet.generate_key().decode()
        monkeypatch.setenv("KILA_SIFEN_API_KEYS", f'["{API_KEY}"]')
        monkeypatch.setenv("KILA_SIFEN_DATABASE_URL", database_url)
        monkeypatch.setenv("KILA_SIFEN_ENCRYPTION_KEY", encryption_key)

        engine = build_engine(database_url)
        Base.metadata.create_all(engine)
        session_factory = build_session_factory(engine)
        _seed_query_context(
            session_factory=session_factory,
            certificate_store=EncryptedCertificateStore(encryption_key),
        )

        app = create_app()

        def _get_fake_query_service() -> QueryService:
            with session_scope(session_factory) as session:
                yield QueryService(
                    emitter_repository=SqlAlchemyEmitterRepository(
                        session,
                        EncryptedCertificateStore(encryption_key),
                    ),
                    certificate_repository=SqlAlchemyCertificateRepository(session),
                    document_repository=SqlAlchemyDocumentRepository(session),
                    job_repository=SqlAlchemyJobRepository(session),
                    certificate_store=EncryptedCertificateStore(encryption_key),
                    query_gateway=FakeQueryGateway(),
                )

        app.dependency_overrides[get_query_service] = _get_fake_query_service
        with TestClient(app) as test_client:
            yield test_client


def test_query_ruc_returns_normalized_business_payload(client: TestClient) -> None:
    response = client.get(
        "/v1/emitters/emitter-1/queries/ruc/44444401-7",
        headers={"X-API-Key": API_KEY},
    )

    assert response.status_code == 200
    payload = response.json()["data"]["ruc_query"]
    assert payload["queried_ruc"] == "44444401"
    assert payload["status"] == "found"
    assert payload["result_code"] == "0300"
    assert payload["result_message"] == "Consulta exitosa"
    assert payload["taxpayer"]["ruc"] == "44444401"
    assert payload["taxpayer"]["legal_name"] == "EMISOR FICTICIO SA"
    assert payload["taxpayer"]["state_code"] == "ACT"
    assert payload["taxpayer"]["state"] == "Activo"
    assert payload["taxpayer"]["electronic_taxpayer"] is True


def test_query_ruc_returns_the_computed_dv_for_autocompletion(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def found(self, **kwargs) -> RucQueryOutcome:
        return RucQueryOutcome(
            queried_ruc=FICTIONAL_EMITTER_RUC,
            request_xml="<query-ruc-request/>",
            response_raw="<query-ruc-response/>",
            result_code="0502",
            result_message="RUC encontrado",
            status="found",
            taxpayer_ruc=FICTIONAL_EMITTER_RUC,
            taxpayer_legal_name="CONTRIBUYENTE FICTICIO SA",
            taxpayer_state_code="ACT",
            taxpayer_state="ACTIVO",
            electronic_taxpayer=False,
            taxpayer_dv=FICTIONAL_EMITTER_DV,
        )

    monkeypatch.setattr(FakeQueryGateway, "query_ruc", found)

    response = client.get(
        f"/v1/emitters/emitter-1/queries/ruc/{FICTIONAL_EMITTER_RUC}",
        headers={"X-API-Key": API_KEY},
    )

    assert response.status_code == 200
    taxpayer = response.json()["data"]["ruc_query"]["taxpayer"]
    assert (taxpayer["ruc"], taxpayer["dv"]) == (
        FICTIONAL_EMITTER_RUC,
        FICTIONAL_EMITTER_DV,
    )


def test_query_ruc_without_an_answer_from_sifen_is_a_503(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unanswered(self, **kwargs) -> RucQueryOutcome:
        raise SifenUnexpectedResponseError(
            expected_root="rResEnviConsRUC",
            actual_root="rRetEnviDe",
            code="0160",
            response_message="XML Mal Formado.",
        )

    monkeypatch.setattr(FakeQueryGateway, "query_ruc", unanswered)

    response = client.get(
        f"/v1/emitters/emitter-1/queries/ruc/{FICTIONAL_EMITTER_RUC}",
        headers={"X-API-Key": API_KEY},
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "queries.sifen_unavailable"


def test_query_document_returns_normalized_payload_and_persists_trace(
    client: TestClient,
) -> None:
    response = client.get(
        "/v1/emitters/emitter-1/queries/documents/document-1",
        headers={"X-API-Key": API_KEY},
    )

    assert response.status_code == 200
    payload = response.json()["data"]["document_query"]
    assert payload["document_id"] == "document-1"
    assert payload["cdc"] == "01800123450001001001001012026042411234567891"
    assert payload["status"] == "found"
    assert payload["result_code"] == "0300"
    assert payload["result_message"] == "Consulta DE exitosa"
    assert payload["content_xml"] == "<rDE version='150'/>"
    assert payload["cancelled"] is False
    assert payload["events"] == []

    engine = build_engine(get_settings().database_url)
    session_factory = build_session_factory(engine)
    with session_scope(session_factory) as session:
        document = SqlAlchemyDocumentRepository(session).get("document-1")

    assert document is not None
    assert document.last_query_request_xml == "<query-document-request/>"
    assert document.last_query_response_raw == "<query-document-response/>"
    assert document.internal_status == "approved"
    assert document.sifen_status == "approved"
    assert document.sifen_result_code == "0260"
    assert document.sifen_result_message == "Autorizacion satisfactoria"
    assert document.last_query_at is not None


def test_query_document_reconciles_transport_uncertainty_without_resubmission(
    client: TestClient,
) -> None:
    engine = build_engine(get_settings().database_url)
    session_factory = build_session_factory(engine)
    with session_scope(session_factory) as session:
        documents = SqlAlchemyDocumentRepository(session)
        document = documents.get("document-1")
        assert document is not None
        documents.save(
            replace(
                document,
                internal_status="reconciliation_required",
                sifen_status="reconciliation_required",
            )
        )

    response = client.post(
        "/v1/emitters/emitter-1/queries/documents/document-1/reconcile",
        headers={"X-API-Key": API_KEY},
    )

    assert response.status_code == 200
    assert response.json()["data"]["document_query"]["status"] == "found"
    with session_scope(session_factory) as session:
        reconciled = SqlAlchemyDocumentRepository(session).get("document-1")
        job = SqlAlchemyJobRepository(session).get_for_entity(
            "document",
            "document-1",
        )

    assert reconciled is not None
    assert reconciled.internal_status == "approved"
    assert reconciled.sifen_status == "approved"
    assert reconciled.sifen_result_code == "0300"
    # DECISIONES F62: the copy in xContenDE never replaces the signed XML.
    assert reconciled.signed_xml == f"<rDE><Signature/>{TEST_QR_FIELD}</rDE>"
    assert reconciled.sifen_approved_at is not None
    assert reconciled.sifen_request_xml == "<emit-request/>"
    assert reconciled.sifen_response_raw == "<emit-response/>"
    assert reconciled.last_query_request_xml == "<query-document-request/>"
    assert reconciled.last_query_response_raw == "<query-document-response/>"
    assert job is not None
    assert job.status == "succeeded"
    assert job.error_snapshot is None
    assert job.finished_at is not None


@dataclass(slots=True)
class FakeQueryGateway:
    def query_ruc(self, **kwargs) -> RucQueryOutcome:
        return RucQueryOutcome(
            queried_ruc="44444401",
            request_xml="<query-ruc-request/>",
            response_raw="<query-ruc-response/>",
            result_code="0300",
            result_message="Consulta exitosa",
            status="found",
            taxpayer_ruc="44444401",
            taxpayer_legal_name="EMISOR FICTICIO SA",
            taxpayer_state_code="ACT",
            taxpayer_state="Activo",
            electronic_taxpayer=True,
        )

    def query_document(self, **kwargs) -> DocumentQueryOutcome:
        return DocumentQueryOutcome(
            cdc="01800123450001001001001012026042411234567891",
            request_xml="<query-document-request/>",
            response_raw="<query-document-response/>",
            result_code="0300",
            result_message="Consulta DE exitosa",
            status="found",
            content_xml="<rDE version='150'/>",
            processed_at=datetime(2026, 4, 24, 12, 0, tzinfo=timezone.utc),
        )


def _seed_query_context(
    *,
    session_factory,
    certificate_store: EncryptedCertificateStore,
) -> None:
    emitter = Emitter(
        id="emitter-1",
        external_id="erp-emisor",
        ruc="44444401",
        dv="7",
        legal_name="EMISOR FICTICIO SA",
        tax_environment="test",
        status="active",
        csc="ABCD0000000000000000000000000000",
        csc_id="0001",
        created_at=_now(),
        updated_at=_now(),
    )
    certificate = Certificate(
        id="cert-1",
        emitter_id="emitter-1",
        logical_name="principal",
        encrypted_p12=certificate_store.encrypt_bytes(b"fake-cert"),
        encrypted_password=certificate_store.encrypt_text("secret"),
        fingerprint="fingerprint",
        serial_number=None,
        subject_summary=None,
        detected_ruc="44444401",
        valid_from=None,
        valid_until=None,
        is_active=True,
        status="uploaded",
        created_at=_now(),
        updated_at=_now(),
    )
    document = Document(
        id="document-1",
        emitter_id="emitter-1",
        external_id="erp-doc-1",
        idempotency_key="idem-1",
        document_type="factura",
        payload_snapshot={"total": "100000"},
        generated_xml="<rDE/>",
        signed_xml=f"<rDE><Signature/>{TEST_QR_FIELD}</rDE>",
        sifen_request_xml="<emit-request/>",
        sifen_response_raw="<emit-response/>",
        last_query_request_xml=None,
        last_query_response_raw=None,
        last_query_at=None,
        cdc="01800123450001001001001012026042411234567891",
        internal_status="approved",
        sifen_status="approved",
        sifen_result_code="0260",
        sifen_result_message="Autorizacion satisfactoria",
        created_at=_now(),
        updated_at=_now(),
    )
    job = Job(
        id="job-1",
        emitter_id="emitter-1",
        related_entity_type="document",
        related_entity_id="document-1",
        job_type="document.emit",
        status="failed",
        attempts=5,
        error_snapshot={"category": "reconciliation_required"},
        scheduled_at=_now(),
        started_at=_now(),
        finished_at=_now(),
        worker_correlation_id=None,
        created_at=_now(),
        updated_at=_now(),
    )

    with session_scope(session_factory) as session:
        SqlAlchemyEmitterRepository(session, certificate_store).save(emitter)
        SqlAlchemyCertificateRepository(session).save(certificate)
        SqlAlchemyDocumentRepository(session).save(document)
        SqlAlchemyJobRepository(session).save(job)


def _now() -> datetime:
    return datetime.now(timezone.utc)
