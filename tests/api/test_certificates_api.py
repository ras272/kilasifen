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
CERT_PASSWORD = "test1234"


@pytest.fixture(autouse=True)
def clear_settings_cache() -> Iterator[None]:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:
    with managed_test_database_url(
        tmp_path=tmp_path, name="certificates"
    ) as database_url:
        monkeypatch.setenv("KILA_SIFEN_API_KEYS", f'["{API_KEY}"]')
        monkeypatch.setenv("KILA_SIFEN_DATABASE_URL", database_url)
        monkeypatch.setenv(
            "KILA_SIFEN_ENCRYPTION_KEY",
            Fernet.generate_key().decode(),
        )
        monkeypatch.setenv("KILA_SIFEN_MAX_PFX_UPLOAD_BYTES", "4096")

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


def test_upload_list_and_activate_certificate(
    client: TestClient,
    emitter_id: str,
) -> None:
    cert_path = Path(__file__).resolve().parents[1] / "test_cert.pfx"
    with cert_path.open("rb") as certificate_file:
        upload_response = client.post(
            f"/v1/emitters/{emitter_id}/certificates",
            headers={"X-API-Key": API_KEY},
            data={
                "logical_name": "principal",
                "password": CERT_PASSWORD,
            },
            files={"file": ("test_cert.pfx", certificate_file, "application/x-pkcs12")},
        )

    assert upload_response.status_code == 201
    certificate = upload_response.json()["data"]["certificate"]
    assert certificate["logical_name"] == "principal"
    assert certificate["status"] == "uploaded"
    assert certificate["is_active"] is False
    assert certificate["fingerprint"]
    assert "encrypted_p12" not in certificate
    assert "encrypted_password" not in certificate

    certificate_id = certificate["id"]

    list_response = client.get(
        f"/v1/emitters/{emitter_id}/certificates",
        headers={"X-API-Key": API_KEY},
    )

    assert list_response.status_code == 200
    listed = list_response.json()["data"]["certificates"]
    assert len(listed) == 1
    assert listed[0]["id"] == certificate_id
    assert "encrypted_p12" not in listed[0]
    assert "encrypted_password" not in listed[0]

    activate_response = client.post(
        f"/v1/emitters/{emitter_id}/certificates/{certificate_id}/activate",
        headers={"X-API-Key": API_KEY},
    )

    assert activate_response.status_code == 200
    activated = activate_response.json()["data"]["certificate"]
    assert activated["id"] == certificate_id
    assert activated["is_active"] is True


def test_activate_certificate_returns_not_found_for_other_emitter(
    client: TestClient,
    emitter_id: str,
    second_emitter_id: str,
) -> None:
    cert_path = Path(__file__).resolve().parents[1] / "test_cert.pfx"
    with cert_path.open("rb") as certificate_file:
        upload_response = client.post(
            f"/v1/emitters/{second_emitter_id}/certificates",
            headers={"X-API-Key": API_KEY},
            data={
                "logical_name": "secondary",
                "password": CERT_PASSWORD,
            },
            files={"file": ("test_cert.pfx", certificate_file, "application/x-pkcs12")},
        )

    certificate_id = upload_response.json()["data"]["certificate"]["id"]
    response = client.post(
        f"/v1/emitters/{emitter_id}/certificates/{certificate_id}/activate",
        headers={"X-API-Key": API_KEY},
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "certificates.not_found"


def test_activate_certificate_requires_valid_api_key(
    client: TestClient,
    emitter_id: str,
) -> None:
    cert_path = Path(__file__).resolve().parents[1] / "test_cert.pfx"
    with cert_path.open("rb") as certificate_file:
        upload_response = client.post(
            f"/v1/emitters/{emitter_id}/certificates",
            headers={"X-API-Key": API_KEY},
            data={
                "logical_name": "auth-test",
                "password": CERT_PASSWORD,
            },
            files={"file": ("test_cert.pfx", certificate_file, "application/x-pkcs12")},
        )

    certificate_id = upload_response.json()["data"]["certificate"]["id"]
    response = client.post(
        f"/v1/emitters/{emitter_id}/certificates/{certificate_id}/activate",
        headers={"X-API-Key": "wrong-key"},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "auth.invalid_api_key"


def test_upload_rejects_oversized_certificate(
    client: TestClient,
    emitter_id: str,
) -> None:
    response = client.post(
        f"/v1/emitters/{emitter_id}/certificates",
        headers={"X-API-Key": API_KEY},
        data={"logical_name": "too-large", "password": CERT_PASSWORD},
        files={"file": ("too-large.pfx", b"x" * 4097, "application/x-pkcs12")},
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "certificates.upload_too_large"


def test_certificate_ruc_must_match_before_activation(
    client: TestClient,
    second_emitter_id: str,
) -> None:
    cert_path = Path(__file__).resolve().parents[1] / "test_cert.pfx"
    with cert_path.open("rb") as certificate_file:
        uploaded = client.post(
            f"/v1/emitters/{second_emitter_id}/certificates",
            headers={"X-API-Key": API_KEY},
            data={"logical_name": "wrong-ruc", "password": CERT_PASSWORD},
            files={"file": ("test_cert.pfx", certificate_file, "application/x-pkcs12")},
        )
    certificate_id = uploaded.json()["data"]["certificate"]["id"]

    response = client.post(
        f"/v1/emitters/{second_emitter_id}/certificates/{certificate_id}/activate",
        headers={"X-API-Key": API_KEY},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "certificates.ruc_mismatch"
