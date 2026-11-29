from collections.abc import Iterator
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import update

from kilasifen.api.app import create_app
from kilasifen.config import get_settings
from kilasifen.infrastructure.db.base import Base
from kilasifen.infrastructure.db.models import EmitterModel
from kilasifen.infrastructure.db.session import build_engine, session_scope
from kilasifen.testing.database import managed_test_database_url
from kilasifen.testing.fiscal_profiles import fictional_fiscal_profile_payload

API_KEY = "sandbox-test-key"


@pytest.fixture(autouse=True)
def clear_settings_cache() -> Iterator[None]:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:
    with managed_test_database_url(tmp_path=tmp_path, name="sandbox") as database_url:
        monkeypatch.setenv("KILA_SIFEN_ENVIRONMENT", "test")
        monkeypatch.setenv("KILA_SIFEN_API_KEYS", f'["{API_KEY}"]')
        monkeypatch.setenv("KILA_SIFEN_DATABASE_URL", database_url)
        monkeypatch.setenv(
            "KILA_SIFEN_ENCRYPTION_KEY",
            Fernet.generate_key().decode(),
        )

        engine = build_engine(database_url)
        Base.metadata.create_all(engine)
        with TestClient(create_app()) as test_client:
            yield test_client


@pytest.fixture
def emitter_id(client: TestClient) -> str:
    response = client.post(
        "/v1/emitters",
        headers={"X-API-Key": API_KEY},
        json={
            "external_id": "sandbox-emitter",
            "ruc": "44444401",
            "dv": "7",
            "legal_name": "KILASIFEN SANDBOX",
            "tax_environment": "test",
            "fiscal_profile": fictional_fiscal_profile_payload(),
        },
    )
    assert response.status_code == 201
    return response.json()["data"]["emitter"]["id"]


def test_factura_accepts_typed_test_outcome_header(
    client: TestClient,
    emitter_id: str,
) -> None:
    response = client.post(
        f"/v1/emitters/{emitter_id}/documents/facturas",
        headers={
            "X-API-Key": API_KEY,
            "X-Kila-Test-Outcome": "approved_with_observation",
        },
        json={
            "external_id": "sandbox-factura-1",
            "factura": {
                "cliente": {
                    "ruc": "80025298-5",
                    "razon_social": "CLIENTE FICTICIO SA",
                    "tipo_contribuyente": 2,
                },
                "items": [
                    {
                        "descripcion": "Servicio sandbox",
                        "cantidad": 1,
                        "precio_unitario": 1000,
                    }
                ],
            },
        },
    )

    assert response.status_code == 201
    snapshot = response.json()["data"]["document"]["payload_snapshot"]
    assert snapshot["sandbox"] == {
        "version": 1,
        "outcome": "approved_with_observation",
    }


def test_test_outcome_header_rejects_unknown_values(
    client: TestClient,
    emitter_id: str,
) -> None:
    response = client.post(
        f"/v1/emitters/{emitter_id}/documents/facturas",
        headers={
            "X-API-Key": API_KEY,
            "X-Kila-Test-Outcome": "whatever",
        },
        json={
            "factura": {
                "cliente": {
                    "ruc": "80025298-5",
                    "razon_social": "CLIENTE FICTICIO SA",
                    "tipo_contribuyente": 2,
                },
                "items": [
                    {
                        "descripcion": "Servicio sandbox",
                        "cantidad": 1,
                        "precio_unitario": 1000,
                    }
                ],
            }
        },
    )

    assert response.status_code == 422


def test_openapi_exposes_the_sandbox_header_as_a_closed_enum(
    client: TestClient,
) -> None:
    schema = client.get("/openapi.json").json()
    operation = schema["paths"][
        "/v1/emitters/{emitter_id}/documents/facturas"
    ]["post"]
    header = next(
        parameter
        for parameter in operation["parameters"]
        if parameter["name"] == "X-Kila-Test-Outcome"
    )

    assert header["in"] == "header"
    outcome_schema_name = header["schema"]["anyOf"][0]["$ref"].rsplit("/", 1)[-1]
    assert set(schema["components"]["schemas"][outcome_schema_name]["enum"]) == {
        "approved",
        "approved_with_observation",
        "rejected",
        "transport_timeout",
        "accepted_but_response_lost",
    }


def _factura(description: str) -> dict:
    return {
        "factura": {
            "cliente": {
                "ruc": "80025298-5",
                "razon_social": "CLIENTE FICTICIO SA",
                "tipo_contribuyente": 2,
            },
            "items": [
                {
                    "descripcion": description,
                    "cantidad": 1,
                    "precio_unitario": 1000,
                }
            ],
        }
    }


def test_a_test_emitter_gets_its_sandbox_outcome_in_any_installation(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    with managed_test_database_url(
        tmp_path=tmp_path,
        name="sandbox-development",
    ) as database_url:
        monkeypatch.setenv("KILA_SIFEN_ENVIRONMENT", "development")
        monkeypatch.setenv("KILA_SIFEN_API_KEYS", f'["{API_KEY}"]')
        monkeypatch.setenv("KILA_SIFEN_DATABASE_URL", database_url)
        monkeypatch.setenv(
            "KILA_SIFEN_ENCRYPTION_KEY",
            Fernet.generate_key().decode(),
        )
        get_settings.cache_clear()
        Base.metadata.create_all(build_engine(database_url))

        with TestClient(create_app()) as development_client:
            emitter = development_client.post(
                "/v1/emitters",
                headers={"X-API-Key": API_KEY},
                json={
                    "external_id": "development-emitter",
                    "ruc": "44444401",
                    "dv": "7",
                    "legal_name": "KILASIFEN SANDBOX",
                    "tax_environment": "test",
                    "fiscal_profile": fictional_fiscal_profile_payload(),
                },
            )
            assert emitter.status_code == 201

            response = development_client.post(
                f"/v1/emitters/{emitter.json()['data']['emitter']['id']}"
                "/documents/facturas",
                headers={"X-API-Key": API_KEY, "X-Kila-Test-Outcome": "approved"},
                json=_factura("Servicio sandbox"),
            )

    assert response.status_code == 201
    snapshot = response.json()["data"]["document"]["payload_snapshot"]
    assert snapshot["sandbox"] == {"version": 1, "outcome": "approved"}


def test_api_rejects_sandbox_header_for_a_production_emitter_before_creating_document(
    client: TestClient,
    emitter_id: str,
) -> None:
    # A production emitter: the test installation could not have created it.
    with session_scope(client.app.state.session_factory) as session:
        session.execute(
            update(EmitterModel)
            .where(EmitterModel.id == emitter_id)
            .values(tax_environment="production")
        )

    response = client.post(
        f"/v1/emitters/{emitter_id}/documents/facturas",
        headers={"X-API-Key": API_KEY, "X-Kila-Test-Outcome": "approved"},
        json=_factura("No debe persistirse"),
    )

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "sandbox.test_emitter_required"
    assert error["details"] == {"required_tax_environment": "test"}
    listed = client.get(
        f"/v1/emitters/{emitter_id}/documents",
        headers={"X-API-Key": API_KEY},
    )
    assert listed.json()["data"]["pagination"]["count"] == 0
