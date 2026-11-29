"""The emitter API keeps each emitter inside what the installation allows."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from kilasifen.api.app import create_app
from kilasifen.api.deps import _emitter_repository, get_db_session, get_emitter_service
from kilasifen.application.emitters.service import EmitterService
from kilasifen.config import get_settings
from kilasifen.infrastructure.db.base import Base
from kilasifen.infrastructure.db.models import (
    DocumentModel,
    DocumentNumberingSequenceModel,
    EmitterModel,
    EventModel,
)
from kilasifen.infrastructure.db.repositories.documents import (
    SqlAlchemyDocumentRepository,
)
from kilasifen.infrastructure.db.session import build_engine, session_scope
from kilasifen.testing.database import managed_test_database_url
from kilasifen.testing.fiscal_profiles import fictional_fiscal_profile_payload
from tests._raw_xml import raw_document_payload

API_KEY = "environment-key"
_HEADERS = {"X-API-Key": API_KEY}


@pytest.fixture(autouse=True)
def clear_settings_cache() -> Iterator[None]:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:
    with managed_test_database_url(
        tmp_path=tmp_path, name="emitter_environment"
    ) as database_url:
        monkeypatch.setenv("KILA_SIFEN_API_KEYS", f'["{API_KEY}"]')
        monkeypatch.setenv("KILA_SIFEN_DATABASE_URL", database_url)
        monkeypatch.setenv("KILA_SIFEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
        monkeypatch.setenv("KILA_SIFEN_SIFEN_ENVIRONMENT", "test")
        Base.metadata.create_all(build_engine(database_url))
        with TestClient(create_app()) as test_client:
            yield test_client


def _create(client: TestClient, *, tax_environment: str):
    return client.post(
        "/v1/emitters",
        headers=_HEADERS,
        json={
            "external_id": f"erp-{tax_environment}",
            "ruc": "44444401",
            "dv": "7",
            "legal_name": "EMISOR FICTICIO SA",
            "tax_environment": tax_environment,
        },
    )


def test_a_test_installation_refuses_a_production_emitter(client: TestClient) -> None:
    response = _create(client, tax_environment="production")

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "emitters.tax_environment_mismatch"
    assert error["details"] == {"allowed": ["test"]}
    listed = client.get("/v1/emitters", headers=_HEADERS)
    assert listed.json()["data"]["emitters"] == []


def test_a_test_installation_refuses_moving_an_emitter_to_production(
    client: TestClient,
) -> None:
    emitter_id = _create(client, tax_environment="test").json()["data"]["emitter"][
        "id"
    ]

    response = client.patch(
        f"/v1/emitters/{emitter_id}",
        headers=_HEADERS,
        json={"tax_environment": "production"},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "emitters.tax_environment_mismatch"
    fetched = client.get(f"/v1/emitters/{emitter_id}", headers=_HEADERS)
    assert fetched.json()["data"]["emitter"]["tax_environment"] == "test"


def test_an_unknown_environment_is_refused_by_the_contract(client: TestClient) -> None:
    response = _create(client, tax_environment="staging")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "request.validation_failed"


def _reach_production(client: TestClient) -> None:
    """Serve the emitter routes as an installation that reaches production."""

    def production_emitter_service(session=Depends(get_db_session)):
        return EmitterService(
            _emitter_repository(session), deployment_tax_environment="production"
        )

    client.app.dependency_overrides[get_emitter_service] = production_emitter_service


def _create_with_profile(client: TestClient, *, external_id: str, ruc: str, dv: str):
    response = client.post(
        "/v1/emitters",
        headers=_HEADERS,
        json={
            "external_id": external_id,
            "ruc": ruc,
            "dv": dv,
            "legal_name": "EMISOR FICTICIO SA",
            "tax_environment": "test",
            "fiscal_profile": fictional_fiscal_profile_payload(),
        },
    )
    assert response.status_code == 201
    return response.json()["data"]["emitter"]["id"]


def _issue_factura(client: TestClient, emitter_id: str) -> dict:
    response = client.post(
        f"/v1/emitters/{emitter_id}/documents/facturas",
        headers=_HEADERS,
        json={
            "factura": {
                "cliente": {
                    "ruc": "80025298-5",
                    "razon_social": "CLIENTE FICTICIO SA",
                    "tipo_contribuyente": 2,
                },
                "items": [
                    {"descripcion": "Servicio", "cantidad": 1, "precio_unitario": 1000}
                ],
            }
        },
    )
    assert response.status_code == 201
    return response.json()["data"]["document"]


def test_an_emitter_that_issued_keeps_its_environment(client: TestClient) -> None:
    fresh = _create_with_profile(client, external_id="fresh", ruc="44444401", dv="7")
    issued = _create_with_profile(client, external_id="issued", ruc="80111111", dv="0")
    _issue_factura(client, issued)
    _reach_production(client)

    moved = client.patch(
        f"/v1/emitters/{fresh}",
        headers=_HEADERS,
        json={"tax_environment": "production"},
    )
    locked = client.patch(
        f"/v1/emitters/{issued}",
        headers=_HEADERS,
        json={"tax_environment": "production"},
    )
    kept = client.patch(
        f"/v1/emitters/{issued}",
        headers=_HEADERS,
        json={"tax_environment": "test", "legal_name": "EMISOR RENOMBRADO SA"},
    )

    assert moved.status_code == 200
    assert moved.json()["data"]["emitter"]["tax_environment"] == "production"
    assert locked.status_code == 409
    assert locked.json()["error"]["code"] == "emitters.tax_environment_locked"
    assert locked.json()["error"]["details"] == {"tax_environment": "test"}
    assert kept.status_code == 200
    fetched = client.get(f"/v1/emitters/{issued}", headers=_HEADERS)
    assert fetched.json()["data"]["emitter"]["tax_environment"] == "test"
    assert fetched.json()["data"]["emitter"]["legal_name"] == "EMISOR RENOMBRADO SA"


def test_a_document_records_the_environment_of_its_emitter(
    client: TestClient,
) -> None:
    emitter_id = _create_with_profile(
        client, external_id="recorded", ruc="44444401", dv="7"
    )
    created = _issue_factura(client, emitter_id)

    with session_scope(client.app.state.session_factory) as session:
        documents = SqlAlchemyDocumentRepository(session).list_recent(
            emitter_id=emitter_id
        )
    fetched = client.get(
        f"/v1/emitters/{emitter_id}/documents/{created['id']}", headers=_HEADERS
    )

    assert [document.sifen_environment for document in documents] == ["test"]
    assert created["sifen_environment"] == "test"
    assert fetched.json()["data"]["document"]["sifen_environment"] == "test"


# --- What the installation does not reach is refused at creation -----------

_FACTURA = {
    "factura": {
        "cliente": {
            "ruc": "80025298-5",
            "razon_social": "CLIENTE FICTICIO SA",
            "tipo_contribuyente": 2,
        },
        "items": [{"descripcion": "Servicio", "cantidad": 1, "precio_unitario": 1000}],
    }
}


def _leave_production_emitter(client: TestClient, *, issued: bool = False) -> dict:
    """A production emitter left in an installation moved back to test.

    It was created while the installation reached production; the rows are
    rewritten here because a test installation can no longer create it.
    """

    emitter_id = _create_with_profile(
        client, external_id="left-over", ruc="80111111", dv="0"
    )
    document = None
    if issued:
        response = client.post(
            f"/v1/emitters/{emitter_id}/documents/facturas",
            headers=_HEADERS,
            json={"idempotency_key": "replay-1", **_FACTURA},
        )
        assert response.status_code == 201
        document = response.json()["data"]["document"]
    with session_scope(client.app.state.session_factory) as session:
        session.execute(
            update(EmitterModel)
            .where(EmitterModel.id == emitter_id)
            .values(tax_environment="production")
        )
        session.execute(
            update(DocumentModel)
            .where(DocumentModel.emitter_id == emitter_id)
            .values(sifen_environment="production")
        )
    return {"emitter_id": emitter_id, "document": document}


def _assert_not_allowed(response) -> None:
    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "sifen.environment_not_allowed"
    assert error["details"] == {"tax_environment": "production", "allowed": ["test"]}


def _stored(client: TestClient, emitter_id: str) -> tuple[int, int, int]:
    with session_scope(client.app.state.session_factory) as session:
        return tuple(
            session.scalar(
                select(func.count()).select_from(model).where(
                    model.emitter_id == emitter_id
                )
            )
            for model in (DocumentModel, EventModel, DocumentNumberingSequenceModel)
        )


def test_no_typed_or_raw_document_is_created_outside_the_reach(
    client: TestClient,
) -> None:
    emitter_id = _leave_production_emitter(client)["emitter_id"]

    typed = client.post(
        f"/v1/emitters/{emitter_id}/documents/facturas",
        headers=_HEADERS,
        json=_FACTURA,
    )
    raw = client.post(
        f"/v1/emitters/{emitter_id}/documents",
        headers=_HEADERS,
        json={
            "external_id": "raw-left-over",
            "document_type": "factura",
            "payload": raw_document_payload(),
        },
    )

    _assert_not_allowed(typed)
    _assert_not_allowed(raw)
    # No document, no event and no number of the production series.
    assert _stored(client, emitter_id) == (0, 0, 0)


def test_a_replay_of_an_existing_document_still_returns_it(client: TestClient) -> None:
    left_over = _leave_production_emitter(client, issued=True)

    replay = client.post(
        f"/v1/emitters/{left_over['emitter_id']}/documents/facturas",
        headers=_HEADERS,
        json={"idempotency_key": "replay-1", **_FACTURA},
    )

    assert replay.status_code == 200
    assert replay.json()["data"]["document"]["id"] == left_over["document"]["id"]


def test_no_event_or_numbering_declaration_is_created_outside_the_reach(
    client: TestClient,
) -> None:
    left_over = _leave_production_emitter(client, issued=True)
    emitter_id = left_over["emitter_id"]
    document_id = left_over["document"]["id"]
    before = _stored(client, emitter_id)

    responses = [
        client.post(
            f"/v1/emitters/{emitter_id}/documents/{document_id}/cancel",
            headers=_HEADERS,
            json={"motivo": "Cancelacion por error de carga"},
        ),
        client.post(
            f"/v1/emitters/{emitter_id}/documents/{document_id}/nominate",
            headers=_HEADERS,
            json={
                "motivo": "Nominacion de la factura",
                "receptor": {
                    "naturaleza": 1,
                    "tipo_operacion": 1,
                    "tipo_contribuyente": 2,
                    "ruc": "80025298-5",
                    "razon_social": "CLIENTE FICTICIO SA",
                },
            },
        ),
        client.post(
            f"/v1/emitters/{emitter_id}/inutilizations",
            headers=_HEADERS,
            json={
                "timbrado": "12345678",
                "document_type": "factura",
                "establishment": "001",
                "point": "001",
                "numero_desde": 30,
                "numero_hasta": 35,
                "motivo": "Rango no utilizado por contingencia",
            },
        ),
        client.post(
            f"/v1/emitters/{emitter_id}/events",
            headers=_HEADERS,
            json={
                "document_id": document_id,
                "event_type": "cancelacion",
                "payload": {"event_xml": "<gGroupGesEve/>"},
            },
        ),
        client.put(
            f"/v1/emitters/{emitter_id}/numbering/factura/002/001",
            headers=_HEADERS,
            json={"last_number": 40},
        ),
    ]

    for response in responses:
        _assert_not_allowed(response)
    assert _stored(client, emitter_id) == before
