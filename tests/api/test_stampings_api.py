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

API_KEY = "secret-key"


@pytest.fixture(autouse=True)
def clear_settings_cache() -> Iterator[None]:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:
    with managed_test_database_url(tmp_path=tmp_path, name="stampings") as database_url:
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
            "external_id": "erp-emisor",
            "ruc": "44444401",
            "dv": "7",
            "legal_name": "EMISOR FICTICIO SA",
            "tax_environment": "test",
            "csc": None,
            "csc_id": None,
        },
    )
    assert response.status_code == 201
    return response.json()["data"]["emitter"]["id"]


@pytest.fixture
def second_emitter_id(client: TestClient) -> str:
    response = client.post(
        "/v1/emitters",
        headers={"X-API-Key": API_KEY},
        json={
            "external_id": "erp-otro",
            "ruc": "80111111",
            "dv": "0",
            "legal_name": "OTRO EMISOR SA",
            "tax_environment": "test",
            "csc": None,
            "csc_id": None,
        },
    )
    assert response.status_code == 201
    return response.json()["data"]["emitter"]["id"]


def test_create_activate_and_list_stampings(client: TestClient, emitter_id: str) -> None:
    create_response = client.post(
        f"/v1/emitters/{emitter_id}/stampings",
        headers={"X-API-Key": API_KEY},
        json={
            "number": "44444401",
            "start_date": "2024-03-11",
            "end_date": None,
        },
    )

    assert create_response.status_code == 201
    created = create_response.json()["data"]["stamping"]
    assert created["number"] == "44444401"
    assert created["is_active"] is False

    stamping_id = created["id"]

    activate_response = client.post(
        f"/v1/emitters/{emitter_id}/stampings/{stamping_id}/activate",
        headers={"X-API-Key": API_KEY},
    )

    assert activate_response.status_code == 200
    activated = activate_response.json()["data"]["stamping"]
    assert activated["is_active"] is True
    assert activated["status"] == "active"

    list_response = client.get(
        f"/v1/emitters/{emitter_id}/stampings",
        headers={"X-API-Key": API_KEY},
    )

    assert list_response.status_code == 200
    stampings = list_response.json()["data"]["stampings"]
    assert len(stampings) == 1
    assert stampings[0]["id"] == stamping_id


def test_activate_stamping_returns_not_found_for_other_emitter(
    client: TestClient,
    emitter_id: str,
    second_emitter_id: str,
) -> None:
    create_response = client.post(
        f"/v1/emitters/{second_emitter_id}/stampings",
        headers={"X-API-Key": API_KEY},
        json={
            "number": "90000001",
            "start_date": "2024-03-11",
            "end_date": None,
        },
    )
    stamping_id = create_response.json()["data"]["stamping"]["id"]

    response = client.post(
        f"/v1/emitters/{emitter_id}/stampings/{stamping_id}/activate",
        headers={"X-API-Key": API_KEY},
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "stampings.not_found"


def test_activate_stamping_requires_valid_api_key(
    client: TestClient,
    emitter_id: str,
) -> None:
    create_response = client.post(
        f"/v1/emitters/{emitter_id}/stampings",
        headers={"X-API-Key": API_KEY},
        json={
            "number": "44444401",
            "start_date": "2024-03-11",
            "end_date": None,
        },
    )
    stamping_id = create_response.json()["data"]["stamping"]["id"]

    response = client.post(
        f"/v1/emitters/{emitter_id}/stampings/{stamping_id}/activate",
        headers={"X-API-Key": "wrong-key"},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "auth.invalid_api_key"


def test_create_stamping_rejects_invalid_date_window(
    client: TestClient,
    emitter_id: str,
) -> None:
    response = client.post(
        f"/v1/emitters/{emitter_id}/stampings",
        headers={"X-API-Key": API_KEY},
        json={
            "number": "44444401",
            "start_date": "2024-03-11",
            "end_date": "2024-03-10",
        },
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "stampings.invalid_date_window"
