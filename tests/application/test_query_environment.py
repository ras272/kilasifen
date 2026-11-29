"""API queries reach the emitter's environment only, and refuse before SIFEN."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import update

from kilasifen.application.queries.service import QueryService
from kilasifen.domain.emitters.environments import TaxEnvironmentError
from kilasifen.infrastructure.crypto.certificate_store import EncryptedCertificateStore
from kilasifen.infrastructure.db.models import DocumentModel, EmitterModel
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
from kilasifen.infrastructure.db.session import session_scope
from kilasifen.infrastructure.sifen.query import KilaSifenQueryGateway
from kilasifen.testing.database import managed_test_database_url
from tests._fake_sifen import PRODUCTION_QR_FIELD, TEST_QR_FIELD, fake_sifen
from tests.application.test_query_service_locks import _seed


@pytest.fixture
def store() -> EncryptedCertificateStore:
    return EncryptedCertificateStore(Fernet.generate_key().decode())


@pytest.fixture
def session_factory(tmp_path: Path, store: EncryptedCertificateStore) -> Iterator:
    with managed_test_database_url(tmp_path=tmp_path, name="query_env") as url:
        yield _seed(url, store, status="retry_pending")


def _service(session, store, gateway) -> QueryService:
    return QueryService(
        emitter_repository=SqlAlchemyEmitterRepository(session, store),
        certificate_repository=SqlAlchemyCertificateRepository(session),
        document_repository=SqlAlchemyDocumentRepository(session),
        job_repository=SqlAlchemyJobRepository(session),
        certificate_store=store,
        query_gateway=gateway,
    )


def _rewrite(session_factory, *, emitter=None, document=None, signed=None) -> None:
    with session_scope(session_factory) as session:
        if emitter is not None:
            session.execute(update(EmitterModel).values(tax_environment=emitter))
        if document is not None:
            session.execute(update(DocumentModel).values(sifen_environment=document))
        if signed is not None:
            session.execute(update(DocumentModel).values(signed_xml=signed))


def test_a_document_whose_record_disagrees_is_never_queried(
    monkeypatch, session_factory, store
) -> None:
    _rewrite(session_factory, document="production")

    with fake_sifen(monkeypatch) as sifen, session_scope(session_factory) as session:
        service = _service(session, store, KilaSifenQueryGateway("production"))
        with pytest.raises(TaxEnvironmentError) as refused:
            service.query_document(
                emitter_id="emitter-1", document_id="document-1", reconcile=True
            )

    assert refused.value.code == "sifen.environment_mismatch"
    assert sifen.calls == []


def test_a_test_installation_never_queries_for_a_production_emitter(
    monkeypatch, session_factory, store
) -> None:
    # A real production emitter left in an installation moved back to test.
    _rewrite(
        session_factory,
        emitter="production",
        document="production",
        signed=f"<rDE><Signature/>{PRODUCTION_QR_FIELD}</rDE>",
    )

    with fake_sifen(monkeypatch) as sifen, session_scope(session_factory) as session:
        service = _service(session, store, KilaSifenQueryGateway("test"))
        with pytest.raises(TaxEnvironmentError) as document_refused:
            service.query_document(emitter_id="emitter-1", document_id="document-1")
        with pytest.raises(TaxEnvironmentError) as ruc_refused:
            service.query_ruc(emitter_id="emitter-1", ruc="80025298-5")

    assert document_refused.value.code == "sifen.environment_not_allowed"
    assert ruc_refused.value.code == "sifen.environment_not_allowed"
    assert sifen.calls == []


@pytest.mark.parametrize("reconcile", [False, True])
@pytest.mark.parametrize(
    ("environment", "signed"),
    [
        # Signed for sifen-test; both rows rewritten to production by hand.
        ("production", f"<rDE><Signature/>{TEST_QR_FIELD}</rDE>"),
        # Signed for production; both rows rewritten to test by hand.
        ("test", f"<rDE><Signature/>{PRODUCTION_QR_FIELD}</rDE>"),
        # A document with a CDC and no signed DE.
        ("test", None),
    ],
)
def test_a_cdc_is_only_asked_where_its_document_was_signed(
    monkeypatch, session_factory, store, environment, signed, reconcile: bool
) -> None:
    _rewrite(session_factory, emitter=environment, document=environment)
    with session_scope(session_factory) as session:
        session.execute(update(DocumentModel).values(signed_xml=signed))

    with fake_sifen(monkeypatch) as sifen, session_scope(session_factory) as session:
        service = _service(session, store, KilaSifenQueryGateway("production"))
        with pytest.raises(TaxEnvironmentError) as refused:
            service.query_document(
                emitter_id="emitter-1", document_id="document-1", reconcile=reconcile
            )

    assert refused.value.code == "sifen.environment_qr_mismatch"
    assert sifen.calls == []
    with session_scope(session_factory) as session:
        document = SqlAlchemyDocumentRepository(session).get("document-1")
    # The doubt is kept: nothing was asked, nothing changed.
    assert document.internal_status == "retry_pending"
    assert document.last_query_at is None
