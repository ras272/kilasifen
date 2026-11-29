"""The emitter API keeps each emitter inside what the installation allows."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from kilasifen.api.app import create_app
from kilasifen.config import get_settings
from kilasifen.infrastructure.db.base import Base
from kilasifen.infrastructure.db.session import build_engine
from kilasifen.testing.database import managed_test_database_url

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

