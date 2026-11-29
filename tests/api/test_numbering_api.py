"""Numbering series: declare where another system left a series, and its edges."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from kilasifen.api.app import create_app
from kilasifen.config import get_settings
from kilasifen.infrastructure.db.base import Base
from kilasifen.infrastructure.db.models import (
    DocumentModel,
    DocumentNumberingAdjustmentModel,
    EventModel,
    InutilizedNumberRangeModel,
)
from kilasifen.infrastructure.db.session import build_engine
from kilasifen.testing.database import managed_test_database_url
from kilasifen.testing.fiscal_profiles import fictional_fiscal_profile_payload
from kilasifen.testing.typed_documents import (
    FICTIONAL_EMITTER_DV,
    FICTIONAL_EMITTER_NAME,
    FICTIONAL_EMITTER_RUC,
)

API_KEY = "secret-key"
ADMIN = {"X-API-Key": API_KEY}


@pytest.fixture(autouse=True)
def clear_settings_cache() -> Iterator[None]:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def database_url(tmp_path: Path) -> Iterator[str]:
    with managed_test_database_url(tmp_path=tmp_path, name="numbering") as url:
        yield url


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, database_url: str) -> Iterator[TestClient]:
    monkeypatch.setenv("KILA_SIFEN_API_KEYS", f'["{API_KEY}"]')
    monkeypatch.setenv("KILA_SIFEN_DATABASE_URL", database_url)
    monkeypatch.setenv("KILA_SIFEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    Base.metadata.create_all(build_engine(database_url))
    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture
def tenant(client: TestClient) -> dict:
    """An emitter owned by a consumer, with a fiscal and a read-only credential."""

    consumer = client.post(
        "/v1/admin/consumers", headers=ADMIN, json={"name": "ERP ficticio"}
    ).json()["data"]["consumer"]
    emitter = client.post(
        "/v1/emitters",
        headers=ADMIN,
        json={
            "owner_consumer_id": consumer["id"],
            "ruc": FICTIONAL_EMITTER_RUC,
            "dv": FICTIONAL_EMITTER_DV,
            "legal_name": FICTIONAL_EMITTER_NAME,
            "tax_environment": "test",
            "fiscal_profile": fictional_fiscal_profile_payload(),
        },
    )
    assert emitter.status_code == 201, emitter.text

    def credential(name: str, scopes: list[str]) -> dict:
        issued = client.post(
            f"/v1/admin/consumers/{consumer['id']}/credentials",
            headers=ADMIN,
            json={"name": name, "scopes": scopes},
        ).json()["data"]["credential"]
        return issued

    fiscal = credential("fiscal", ["tenant:read", "fiscal:write"])
    read_only = credential("lectura", ["tenant:read"])
    return {
        "emitter_id": emitter.json()["data"]["emitter"]["id"],
        "consumer_id": consumer["id"],
        "fiscal_credential_id": fiscal["id"],
        "fiscal": {"X-API-Key": fiscal["api_key"]},
        "read_only": {"X-API-Key": read_only["api_key"]},
    }


def _series_url(
    emitter_id: str,
    document_type: str = "factura",
    establishment: str = "001",
    point: str = "001",
) -> str:
    series = f"{document_type}/{establishment}/{point}"
    return f"/v1/emitters/{emitter_id}/numbering/{series}"


def _set(client: TestClient, url: str, last_number, headers=ADMIN):
    return client.put(url, headers=headers, json={"last_number": last_number})


def _create_factura(
    client: TestClient,
    emitter_id: str,
    key: str,
    *,
    headers=ADMIN,
    point: str = "001",
) -> dict:
    response = client.post(
        f"/v1/emitters/{emitter_id}/documents/facturas",
        headers=headers,
        json={
            "external_id": f"venta-{key}",
            "idempotency_key": f"venta-{key}-v1",
            "factura": {
                "establecimiento": "001",
                "punto": point,
                "cliente": {
                    "ruc": "80025298-5",
                    "razonSocial": "CLIENTE FICTICIO SA",
                    "tipo_contribuyente": 2,
                },
                "items": [
                    {"descripcion": "Producto", "cantidad": 1, "precioUnitario": 1000}
                ],
            },
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["document"]


def _adjustments(database_url: str) -> list[DocumentNumberingAdjustmentModel]:
    with Session(build_engine(database_url)) as session:
        statement = select(DocumentNumberingAdjustmentModel).order_by(
            DocumentNumberingAdjustmentModel.created_at
        )
        return list(session.scalars(statement))


# --- The happy path -------------------------------------------------------


def test_declared_last_number_continues_the_series(
    client: TestClient, tenant: dict
) -> None:
    emitter_id = tenant["emitter_id"]
    url = _series_url(emitter_id)

    declared = _set(client, url, 1542, headers=tenant["fiscal"])

    assert declared.status_code == 200, declared.text
    series = declared.json()["data"]["series"]
    assert series == {
        **series,
        "document_type": "factura",
        "establishment": "001",
        "point": "001",
        "last_number": 1542,
        "next_number": 1543,
        "in_use": False,
    }
    document = _create_factura(client, emitter_id, "1", headers=tenant["fiscal"])
    assert document["document_number"] == 1543

    after = client.get(url, headers=tenant["read_only"]).json()["data"]["series"]
    assert (after["last_number"], after["next_number"], after["in_use"]) == (
        1543,
        1544,
        True,
    )


def test_each_change_is_audited_with_the_credential(
    client: TestClient, tenant: dict, database_url: str
) -> None:
    url = _series_url(tenant["emitter_id"])

    assert _set(client, url, 1542, headers=tenant["fiscal"]).status_code == 200

    [adjustment] = _adjustments(database_url)
    assert adjustment.emitter_id == tenant["emitter_id"]
    assert (adjustment.document_type, adjustment.establishment, adjustment.point) == (
        "factura",
        "001",
        "001",
    )
    assert (adjustment.previous_last_number, adjustment.new_last_number) == (0, 1542)
    assert adjustment.consumer_id == tenant["consumer_id"]
    assert adjustment.credential_id == tenant["fiscal_credential_id"]


# --- Locking once KilaSifen numbered the series ---------------------------


def test_series_is_closed_once_kilasifen_numbered_a_document(
    client: TestClient, tenant: dict, database_url: str
) -> None:
    emitter_id = tenant["emitter_id"]
    _create_factura(client, emitter_id, "1")

    response = _set(client, _series_url(emitter_id), 1542)

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "numbering.series_in_use"
    assert error["details"] == {"last_number": 1}
    assert _adjustments(database_url) == []
    series = client.get(_series_url(emitter_id), headers=ADMIN).json()["data"]["series"]
    assert series["last_number"] == 1


@pytest.mark.parametrize("status", ["failed", "rejected", "cancelled", "inutilized"])
def test_a_document_in_any_status_closes_the_series(
    client: TestClient, tenant: dict, database_url: str, status: str
) -> None:
    emitter_id = tenant["emitter_id"]
    document = _create_factura(client, emitter_id, "1")
    with Session(build_engine(database_url)) as session:
        session.execute(
            update(DocumentModel)
            .where(DocumentModel.id == document["id"])
            .values(internal_status=status)
        )
        session.commit()

    response = _set(client, _series_url(emitter_id), 1542)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "numbering.series_in_use"


def test_closing_one_series_leaves_the_others_open(
    client: TestClient, tenant: dict
) -> None:
    emitter_id = tenant["emitter_id"]
    _create_factura(client, emitter_id, "1", point="001")

    other_point = _set(client, _series_url(emitter_id, point="002"), 500)
    other_type = _set(client, _series_url(emitter_id, "nota_credito"), 87)

    assert other_point.status_code == 200
    assert other_point.json()["data"]["series"]["next_number"] == 501
    assert other_type.status_code == 200
    assert other_type.json()["data"]["series"]["next_number"] == 88


# --- Corrections, repeats and resets --------------------------------------


def test_a_mistyped_value_can_be_corrected_down_before_the_first_document(
    client: TestClient, tenant: dict, database_url: str
) -> None:
    emitter_id = tenant["emitter_id"]
    url = _series_url(emitter_id)

    assert _set(client, url, 15420).status_code == 200
    corrected = _set(client, url, 1542)

    assert corrected.status_code == 200
    assert corrected.json()["data"]["series"]["next_number"] == 1543
    changes = [
        (adjustment.previous_last_number, adjustment.new_last_number)
        for adjustment in _adjustments(database_url)
    ]
    assert changes == [(0, 15420), (15420, 1542)]
    assert _create_factura(client, emitter_id, "1")["document_number"] == 1543


def test_repeating_the_same_value_changes_nothing(
    client: TestClient, tenant: dict, database_url: str
) -> None:
    url = _series_url(tenant["emitter_id"])

    first = _set(client, url, 1542)
    second = _set(client, url, 1542)

    assert first.status_code == second.status_code == 200
    assert second.json()["data"]["series"]["last_number"] == 1542
    assert len(_adjustments(database_url)) == 1


def test_zero_sends_the_series_back_to_the_first_number(
    client: TestClient, tenant: dict
) -> None:
    emitter_id = tenant["emitter_id"]
    url = _series_url(emitter_id)
    assert _set(client, url, 1542).status_code == 200

    reset = _set(client, url, 0)

    assert reset.status_code == 200
    assert reset.json()["data"]["series"]["next_number"] == 1
    assert _create_factura(client, emitter_id, "1")["document_number"] == 1


def test_the_last_number_that_still_has_a_successor_is_accepted(
    client: TestClient, tenant: dict
) -> None:
    response = _set(client, _series_url(tenant["emitter_id"]), 9_999_998)

    assert response.status_code == 200
    assert response.json()["data"]["series"]["next_number"] == 9_999_999


# --- Reading series ---------------------------------------------------------


def test_a_series_that_does_not_exist_yet_starts_at_one_and_is_not_created(
    client: TestClient, tenant: dict
) -> None:
    emitter_id = tenant["emitter_id"]

    response = client.get(_series_url(emitter_id, point="005"), headers=ADMIN)

    assert response.status_code == 200
    series = response.json()["data"]["series"]
    assert (series["last_number"], series["next_number"]) == (0, 1)
    assert series["in_use"] is False
    assert series["updated_at"] is None
    listing = client.get(f"/v1/emitters/{emitter_id}/numbering", headers=ADMIN)
    assert listing.json()["data"]["series"] == []


def test_listing_shows_every_series_in_a_stable_order(
    client: TestClient, tenant: dict
) -> None:
    emitter_id = tenant["emitter_id"]
    _set(client, _series_url(emitter_id, "nota_credito"), 87)
    _set(client, _series_url(emitter_id, point="002"), 10)
    _create_factura(client, emitter_id, "1")

    response = client.get(
        f"/v1/emitters/{emitter_id}/numbering", headers=tenant["read_only"]
    )

    assert response.status_code == 200
    fields = ("document_type", "point", "last_number", "next_number", "in_use")
    rows = [
        tuple(series[field] for field in fields)
        for series in response.json()["data"]["series"]
    ]
    assert rows == [
        ("factura", "001", 1, 2, True),
        ("factura", "002", 10, 11, False),
        ("nota_credito", "001", 87, 88, False),
    ]


def test_next_number_skips_approved_inutilized_ranges_like_emission(
    client: TestClient, tenant: dict, database_url: str
) -> None:
    emitter_id = tenant["emitter_id"]
    with Session(build_engine(database_url)) as session:
        ranges = (("approved", 1543, 1550), ("rejected", 1551, 1560))
        for status, desde, hasta in ranges:
            event = EventModel(
                emitter_id=emitter_id,
                event_type="inutilizacion",
                status=status,
                sifen_environment="test",
            )
            session.add(event)
            session.flush()
            session.add(
                InutilizedNumberRangeModel(
                    emitter_id=emitter_id,
                    document_type="factura",
                    establishment="001",
                    point="001",
                    numero_desde=desde,
                    numero_hasta=hasta,
                    timbrado="12345678",
                    event_id=event.id,
                )
            )
        session.commit()

    declared = _set(client, _series_url(emitter_id), 1542)

    # 1543-1550 are inutilized; the rejected range 1551-1560 is not.
    assert declared.json()["data"]["series"]["next_number"] == 1551
    assert _create_factura(client, emitter_id, "1")["document_number"] == 1551


# --- Nonsense input ------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        {"last_number": -1},
        {"last_number": 9_999_999},
        {"last_number": 10**20},
        {"last_number": "1542"},
        {"last_number": "001-001-0001542"},
        {"last_number": True},
        {"last_number": 1542.5},
        {"last_number": 1542.0},
        {"last_number": None},
        {},
        {"last_number": 1542, "next_number": 1543},
        [1542],
        "1542",
    ],
    ids=[
        "negative",
        "no-successor",
        "huge",
        "string",
        "full-number",
        "bool",
        "fraction",
        "float",
        "null",
        "missing",
        "extra-field",
        "array",
        "bare-string",
    ],
)
def test_nonsense_last_numbers_are_rejected(
    client: TestClient, tenant: dict, database_url: str, body
) -> None:
    response = client.put(_series_url(tenant["emitter_id"]), headers=ADMIN, json=body)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "request.validation_failed"
    assert _adjustments(database_url) == []


@pytest.mark.parametrize(
    ("document_type", "establishment", "point", "code"),
    [
        ("factura", "000", "001", "numbering.invalid_establishment"),
        ("factura", "001", "000", "numbering.invalid_point"),
        ("factura", "1", "001", "request.validation_failed"),
        ("factura", "001", "0001", "request.validation_failed"),
        ("factura", "1a2", "001", "request.validation_failed"),
        ("factura", "%D9%A1%D9%A2%D9%A3", "001", "request.validation_failed"),
        ("FACTURA", "001", "001", "request.validation_failed"),
        ("boleta", "001", "001", "request.validation_failed"),
        ("autofactura", "001", "001", "request.validation_failed"),
    ],
    ids=[
        "establishment-000",
        "point-000",
        "short",
        "long",
        "letters",
        "arabic-digits",
        "uppercase-type",
        "unknown-type",
        "unnumbered-type",
    ],
)
def test_nonsense_series_are_rejected(
    client: TestClient,
    tenant: dict,
    document_type: str,
    establishment: str,
    point: str,
    code: str,
) -> None:
    url = _series_url(tenant["emitter_id"], document_type, establishment, point)

    for response in (_set(client, url, 1542), client.get(url, headers=ADMIN)):
        assert response.status_code == 422
        assert response.json()["error"]["code"] == code


# --- Who can do it -------------------------------------------------------


def test_a_read_only_credential_reads_but_cannot_declare(
    client: TestClient, tenant: dict, database_url: str
) -> None:
    url = _series_url(tenant["emitter_id"])

    assert client.get(url, headers=tenant["read_only"]).status_code == 200
    response = _set(client, url, 1542, headers=tenant["read_only"])

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "auth.insufficient_scope"
    assert _adjustments(database_url) == []


def test_another_consumers_emitter_is_not_found(
    client: TestClient, tenant: dict
) -> None:
    other = client.post(
        "/v1/admin/consumers", headers=ADMIN, json={"name": "Otro ERP"}
    ).json()["data"]["consumer"]
    stranger = client.post(
        f"/v1/admin/consumers/{other['id']}/credentials",
        headers=ADMIN,
        json={"name": "fiscal", "scopes": ["tenant:read", "fiscal:write"]},
    ).json()["data"]["credential"]
    headers = {"X-API-Key": stranger["api_key"]}
    url = _series_url(tenant["emitter_id"])

    declared = _set(client, url, 1542, headers=headers)
    for response in (declared, client.get(url, headers=headers)):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "emitters.not_found"


def test_without_an_api_key_nothing_is_read_or_declared(
    client: TestClient, tenant: dict
) -> None:
    url = _series_url(tenant["emitter_id"])

    assert client.put(url, json={"last_number": 1542}).status_code == 401
    assert client.get(url).status_code == 401


def test_an_unknown_emitter_is_not_found(client: TestClient) -> None:
    url = _series_url("00000000-0000-0000-0000-000000000000")

    for response in (
        _set(client, url, 1542),
        client.get(url, headers=ADMIN),
        client.get(
            "/v1/emitters/00000000-0000-0000-0000-000000000000/numbering", headers=ADMIN
        ),
    ):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "emitters.not_found"


def test_an_inactive_emitter_can_be_read_but_not_declared(
    client: TestClient, tenant: dict, database_url: str
) -> None:
    emitter_id = tenant["emitter_id"]
    deactivated = client.post(f"/v1/emitters/{emitter_id}/deactivate", headers=ADMIN)
    assert deactivated.status_code == 200

    response = _set(client, _series_url(emitter_id), 1542)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "emitters.inactive"
    assert client.get(_series_url(emitter_id), headers=ADMIN).status_code == 200
    with Session(build_engine(database_url)) as session:
        count = session.scalar(select(func.count(DocumentNumberingAdjustmentModel.id)))
    assert count == 0
