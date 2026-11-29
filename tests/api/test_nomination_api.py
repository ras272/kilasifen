"""Nominacion of an innominado invoice and the notes on it (NT 14, NT 15)."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

import kilasifen.application.events.service as event_service_module
from kilasifen.api.app import create_app
from kilasifen.api.deps import get_event_service, get_fiscal_clock
from kilasifen.application.events.service import EventService
from kilasifen.config import get_settings
from kilasifen.domain.certificates.models import Certificate
from kilasifen.domain.common.paraguay_time import PARAGUAY_TZ
from kilasifen.engine.sdk.fiscal import calculate_mod11_dv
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
from kilasifen.infrastructure.db.repositories.jobs import SqlAlchemyJobRepository
from kilasifen.infrastructure.db.session import (
    build_engine,
    build_session_factory,
    session_scope,
)
from kilasifen.infrastructure.sifen.event import (
    EventSubmissionOutcome,
    PreparedEventSubmission,
)
from kilasifen.infrastructure.sifen.typed_xml_builder import (
    DCARQR_PENDING_SIGNATURE,
    build_typed_document_xml,
)
from kilasifen.testing.database import managed_test_database_url
from kilasifen.testing.fiscal_profiles import fictional_fiscal_profile_payload
from kilasifen.testing.typed_documents import (
    FICTIONAL_EMITTER_DV,
    FICTIONAL_EMITTER_NAME,
    FICTIONAL_EMITTER_RUC,
    FICTIONAL_RECEIVER,
    factura_payload,
    fictional_emitter,
    fictional_stamping,
    typed_document,
)
from tests._fake_sifen import TEST_QR_LINK

ADMIN = {"X-API-Key": "secret-key"}
_FISCAL_NOW = datetime(2026, 4, 25, 12, 0, 0, tzinfo=PARAGUAY_TZ)
_INNOMINADO = {"naturaleza": 2, "tipo_operacion": 2, "tipo_documento_identidad": 5}
_CDC_INNOMINADO = "01444444017001001000010222026100611589812124"
_CDC_NOMINAL = "01444444017001001000010322026100611589812125"
_RECEPTOR_RUC = "44444402"
RECEPTOR = {
    "naturaleza": 1,
    "tipo_operacion": 1,
    "tipo_contribuyente": 2,
    "ruc": f"{_RECEPTOR_RUC}-{calculate_mod11_dv(_RECEPTOR_RUC)}",
    "razon_social": "CLIENTE NOMINADO SA",
}


@pytest.fixture(autouse=True)
def clear_settings_cache() -> Iterator[None]:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class _Gateway:
    """Answers every event with ``outcome`` (0600 by default)."""

    def __init__(self) -> None:
        self.outcome = EventSubmissionOutcome(
            response_raw="<rRetEnviEventoDe/>",
            status="approved",
            result_code="0600",
            result_message="Evento registrado correctamente",
            protocol="5501",
        )

    def prepare_event(self, *, event, **kwargs) -> PreparedEventSubmission:
        del kwargs
        return PreparedEventSubmission(
            signed_xml=event.generated_xml, request_xml="<rEnviEventoDe/>"
        )

    def submit_prepared(self, **kwargs) -> EventSubmissionOutcome:
        del kwargs
        return self.outcome


class _Webhooks:
    def __init__(self) -> None:
        self.published: list[dict] = []

    def publish_event(self, *, emitter_id: str, event_type: str, payload: dict | None):
        self.published.append({"event_type": event_type, "payload": payload})
        return []


@pytest.fixture
def context(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[dict]:
    with managed_test_database_url(tmp_path=tmp_path, name="nomination") as url:
        key = Fernet.generate_key().decode()
        monkeypatch.setenv("KILA_SIFEN_API_KEYS", '["secret-key"]')
        monkeypatch.setenv("KILA_SIFEN_DATABASE_URL", url)
        monkeypatch.setenv("KILA_SIFEN_ENCRYPTION_KEY", key)
        built: list = []

        def fake_builder(**kwargs) -> str:
            built.append(kwargs["receiver"])
            return "<gGroupGesEve/>"

        monkeypatch.setattr(
            event_service_module,
            "build_signed_nomination_event_group_xml",
            fake_builder,
        )
        engine = build_engine(url)
        Base.metadata.create_all(engine)
        session_factory = build_session_factory(engine)
        store = EncryptedCertificateStore(key)
        gateway = _Gateway()
        webhooks = _Webhooks()

        app = create_app()
        app.dependency_overrides[get_fiscal_clock] = lambda: lambda: _FISCAL_NOW

        def event_service():
            with session_scope(session_factory) as session:
                yield EventService(
                    event_repository=SqlAlchemyEventRepository(session),
                    emitter_repository=SqlAlchemyEmitterRepository(session, store),
                    document_repository=SqlAlchemyDocumentRepository(session),
                    certificate_repository=SqlAlchemyCertificateRepository(session),
                    job_repository=SqlAlchemyJobRepository(session),
                    certificate_store=store,
                    submission_gateway=gateway,
                    webhook_publisher=webhooks,
                )

        app.dependency_overrides[get_event_service] = event_service
        with TestClient(app) as client:
            emitter_id = _create_emitter(client)
            _seed(session_factory, store, emitter_id)
            yield {
                "client": client,
                "emitter_id": emitter_id,
                "gateway": gateway,
                "webhooks": webhooks,
                "built": built,
                "session_factory": session_factory,
            }


def _create_emitter(client: TestClient) -> str:
    response = client.post(
        "/v1/emitters",
        headers=ADMIN,
        json={
            "ruc": FICTIONAL_EMITTER_RUC,
            "dv": FICTIONAL_EMITTER_DV,
            "legal_name": FICTIONAL_EMITTER_NAME,
            "tax_environment": "test",
            "fiscal_profile": fictional_fiscal_profile_payload(),
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["emitter"]["id"]


def _invoice(doc_id: str, emitter_id: str, *, cliente: dict, cdc: str, **changes):
    document = typed_document(factura_payload(cliente=cliente))
    # The QR the platform writes after signing, for the test environment.
    signed = (
        build_typed_document_xml(
            document=document,
            emitter=fictional_emitter(),
            stamping=fictional_stamping(),
        )
        .generated_xml.replace(DCARQR_PENDING_SIGNATURE, TEST_QR_LINK)
    )
    values = {"internal_status": "approved", "sifen_status": "approved", **changes}
    return replace(
        document,
        id=doc_id,
        emitter_id=emitter_id,
        cdc=cdc,
        signed_xml=signed,
        **values,
    )


def _seed(session_factory, store: EncryptedCertificateStore, emitter_id: str) -> None:
    now = datetime.now(timezone.utc)
    with session_scope(session_factory) as session:
        SqlAlchemyCertificateRepository(session).save(
            Certificate(
                id="cert-1",
                emitter_id=emitter_id,
                logical_name="principal",
                encrypted_p12=store.encrypt_bytes(b"fake-cert"),
                encrypted_password=store.encrypt_text("secret"),
                fingerprint="fingerprint",
                serial_number=None,
                subject_summary=None,
                detected_ruc=FICTIONAL_EMITTER_RUC,
                valid_from=None,
                valid_until=None,
                is_active=True,
                status="uploaded",
                created_at=now,
                updated_at=now,
            )
        )
        documents = SqlAlchemyDocumentRepository(session)
        documents.save(
            _invoice(
                "fe-innominado", emitter_id, cliente=_INNOMINADO, cdc=_CDC_INNOMINADO
            )
        )
        documents.save(
            _invoice(
                "fe-nominal",
                emitter_id,
                cliente=dict(FICTIONAL_RECEIVER),
                cdc=_CDC_NOMINAL,
            )
        )
        documents.save(
            _invoice(
                "fe-queued",
                emitter_id,
                cliente=_INNOMINADO,
                cdc="01444444017001001000010422026100611589812126",
                internal_status="queued",
                sifen_status=None,
            )
        )
        documents.save(
            _invoice(
                "fe-cancelled",
                emitter_id,
                cliente=_INNOMINADO,
                cdc="01444444017001001000010522026100611589812127",
                internal_status="cancelled",
                sifen_status="cancelled",
            )
        )
        documents.save(
            _invoice(
                "nc-1",
                emitter_id,
                cliente=dict(FICTIONAL_RECEIVER),
                cdc="01444444017001001000010622026100611589812128",
                document_type="nota_credito",
            )
        )


def _nominate(context: dict, document_id: str, **body):
    payload = {"motivo": "Nominacion de la factura", "receptor": RECEPTOR, **body}
    return context["client"].post(
        f"/v1/emitters/{context['emitter_id']}/documents/{document_id}/nominate",
        headers=ADMIN,
        json=payload,
    )


def _codes(response) -> list[str]:
    errors = (response.json()["error"].get("details") or {}).get("errors") or []
    return [entry.get("code") for entry in errors]


def test_an_innominado_invoice_is_nominated_and_shows_its_receiver(context) -> None:
    response = _nominate(context, "fe-innominado")

    assert response.status_code == 201, response.text
    event = response.json()["data"]["event"]
    assert (event["event_type"], event["status"]) == ("nominate_document", "approved")
    assert context["built"][0].ruc == _RECEPTOR_RUC
    published = context["webhooks"].published
    assert [item["event_type"] for item in published] == ["document.nominated"]
    assert published[0]["payload"]["receptor"]["razon_social"] == "CLIENTE NOMINADO SA"
    assert published[0]["payload"]["sifen_environment"] == "test"

    document = context["client"].get(
        f"/v1/emitters/{context['emitter_id']}/documents/fe-innominado", headers=ADMIN
    ).json()["data"]
    assert document["nomination"]["status"] == "approved"
    assert document["nomination"]["receptor"]["ruc"] == RECEPTOR["ruc"]


@pytest.mark.parametrize(
    ("document_id", "code"),
    [
        ("fe-nominal", "events.nominate.receiver_not_innominado"),
        ("fe-queued", "events.nominate.document_not_approved"),
        ("fe-cancelled", "events.nominate.document_cancelled"),
        ("nc-1", "events.nominate.not_a_factura"),
    ],
)
def test_only_an_approved_innominado_invoice_can_be_nominated(
    context, document_id: str, code: str
) -> None:
    response = _nominate(context, document_id)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == code


def test_an_invoice_is_nominated_once(context) -> None:
    assert _nominate(context, "fe-innominado").status_code == 201

    again = _nominate(context, "fe-innominado")

    assert again.status_code == 409
    assert again.json()["error"]["code"] == "events.nominate.already_nominated"


def test_a_pending_nomination_blocks_another_one(context) -> None:
    context["gateway"].outcome = EventSubmissionOutcome(
        response_raw="<rRetEnviEventoDe/>",
        status="submitted",
        result_code=None,
        result_message=None,
        protocol=None,
    )
    assert _nominate(context, "fe-innominado").status_code == 201

    again = _nominate(context, "fe-innominado")

    assert again.status_code == 409
    assert again.json()["error"]["code"] == "events.nominate.already_pending"


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"receptor": _INNOMINADO}, "events.nominate.receptor.innominado_not_allowed"),
        (
            {"receptor": {**RECEPTOR, "tipo_operacion": 2}},
            "events.nominate.receptor.tipo_operacion_not_allowed",
        ),
        ({"motivo": "Nominacion\nde la factura"}, "events.invalid_motivo_whitespace"),
    ],
    ids=["innominado", "taxpayer-b2c", "motivo-line-break"],
)
def test_an_invalid_nomination_is_refused_before_signing(
    context, body: dict, code: str
) -> None:
    response = _nominate(context, "fe-innominado", **body)

    assert response.status_code == 422
    assert code in _codes(response)
    assert context["built"] == []


def _credit_note(context: dict, cliente: dict, *, key: str):
    return context["client"].post(
        f"/v1/emitters/{context['emitter_id']}/documents/notas-credito",
        headers=ADMIN,
        json={
            "external_id": key,
            "idempotency_key": key,
            "nota_credito": {
                "fecha": "2026-04-25T10:00:00",
                "cliente": cliente,
                "documento_asociado": {"cdc": _CDC_INNOMINADO},
                "items": [
                    {"descripcion": "Devolucion", "cantidad": 1, "precio_unitario": 500}
                ],
            },
        },
    )


def test_a_note_on_an_innominado_invoice_needs_its_nomination(context) -> None:
    response = _credit_note(context, RECEPTOR, key="nc-before")

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "documents.documento_asociado.nomination_required"
    assert error["details"]["document_id"] == "fe-innominado"


def test_a_note_on_a_nominated_invoice_names_the_nominated_receiver(context) -> None:
    assert _nominate(context, "fe-innominado").status_code == 201

    other = {**RECEPTOR, "ruc": f"{FICTIONAL_EMITTER_RUC}-{FICTIONAL_EMITTER_DV}"}
    refused = _credit_note(context, other, key="nc-other")
    accepted = _credit_note(context, RECEPTOR, key="nc-nominated")

    assert refused.status_code == 422
    assert (
        refused.json()["error"]["code"]
        == "documents.documento_asociado.receptor_not_nominated"
    )
    assert accepted.status_code == 201, accepted.text


def _factura(context: dict, *, key: str, **changes):
    payload = factura_payload(**changes)
    payload.pop("numero", None)
    payload["fecha_emision"] = "2026-04-25T10:00:00"
    return context["client"].post(
        f"/v1/emitters/{context['emitter_id']}/documents/facturas",
        headers=ADMIN,
        json={"external_id": key, "idempotency_key": key, "factura": payload},
    )


def test_informacion_emisor_is_kept_only_when_sent(context) -> None:
    with_info = _factura(context, key="fe-info", informacion_emisor="  Pedido 4471  ")
    without = _factura(context, key="fe-plain")

    assert with_info.status_code == 201, with_info.text
    assert without.status_code == 201, without.text
    with session_scope(context["session_factory"]) as session:
        documents = SqlAlchemyDocumentRepository(session)
        stored = documents.get(with_info.json()["data"]["document"]["id"])
        plain = documents.get(without.json()["data"]["document"]["id"])
    typed = stored.payload_snapshot["typed_contract"]["payload"]
    plain_typed = plain.payload_snapshot["typed_contract"]["payload"]
    assert typed["informacion_emisor"] == "Pedido 4471"
    assert "informacion_emisor" not in plain_typed


def test_informacion_emisor_is_a_single_line(context) -> None:
    response = _factura(context, key="fe-lines", informacion_emisor="linea 1\nlinea 2")

    assert response.status_code == 422
    assert "documents.informacion_emisor.line_breaks_not_allowed" in _codes(response)
