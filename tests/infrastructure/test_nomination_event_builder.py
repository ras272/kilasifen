"""Signed rGEveNom as the builder writes it (NT 14, XSD Evento_v150)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from kilasifen.domain.events.nomination import resolve_nomination_receiver
from kilasifen.engine.sdk.catalogos import descripcion_departamento, descripcion_pais
from kilasifen.engine.sdk.errors import SifenValidationError
from kilasifen.engine.sdk.fiscal import calculate_mod11_dv
from kilasifen.infrastructure.sifen.typed_event_builder import (
    build_signed_nomination_event_group_xml,
)
from kilasifen.testing.typed_documents import (
    FICTIONAL_EMITTER_DV,
    FICTIONAL_EMITTER_RUC,
)

_NS = "http://ekuatia.set.gov.py/sifen/xsd"
_DS = "http://www.w3.org/2000/09/xmldsig#"
_CDC = "01444444017001001000010222026100611589812124"
_CERTIFICATE = Path(__file__).resolve().parents[1] / "test_cert.pfx"


def _build(receptor: dict, *, motivo: str = "Nominacion de la factura") -> ET.Element:
    receiver = resolve_nomination_receiver(
        receptor,
        country_description=descripcion_pais,
        department_description=descripcion_departamento,
        mod11_dv=calculate_mod11_dv,
    )
    signed = build_signed_nomination_event_group_xml(
        cdc=_CDC,
        motivo=motivo,
        receiver=receiver,
        signed_at=datetime(2026, 10, 14, 10, 0, 0),
        event_id="1234567890",
        certificate_bytes=_CERTIFICATE.read_bytes(),
        certificate_password="test1234",
    )
    return ET.fromstring(signed.encode("utf-8"))


def _children(root: ET.Element) -> list[str]:
    nomination = root.find(f".//{{{_NS}}}rGEveNom")
    assert nomination is not None
    return [child.tag.split("}")[1] for child in nomination]


def test_a_taxpayer_nomination_follows_the_xsd_order_and_is_signed() -> None:
    root = _build(
        {
            "naturaleza": 1,
            "tipo_operacion": 1,
            "tipo_contribuyente": 2,
            "ruc": f"{FICTIONAL_EMITTER_RUC}-{FICTIONAL_EMITTER_DV}",
            "razon_social": "CLIENTE FICTICIO SA",
            "email": "cliente@example.com",
        }
    )

    assert _children(root) == [
        "Id",
        "mOtEve",
        "iNatRec",
        "iTiOpe",
        "cPaisRec",
        "dDesPaisRe",
        "iTiContRec",
        "dRucRec",
        "dDVRec",
        "dNomRec",
        "dEmailRec",
    ]
    assert root.find(f".//{{{_NS}}}rGEveNom/{{{_NS}}}Id").text == _CDC
    assert root.find(f".//{{{_DS}}}Signature") is not None


def test_identity_documents_the_old_binding_refused_are_valid() -> None:
    # The v141 binding stops iTipIDRec at 5; the v150 XSD allows 6 and 9.
    root = _build(
        {
            "naturaleza": 2,
            "tipo_operacion": 2,
            "tipo_documento_identidad": 9,
            "descripcion_tipo_documento": "Constancia de residencia",
            "numero_documento_identidad": "CR-55",
            "razon_social": "PERSONA FICTICIA",
        }
    )

    assert "dDTipIDRec" in _children(root)


def test_a_foreign_receiver_with_a_long_country_name_is_valid() -> None:
    # B2F with dDesPaisRe of 33 characters (the binding stopped at 30).
    root = _build(
        {
            "naturaleza": 2,
            "tipo_operacion": 4,
            "pais_codigo": "BOL",
            "tipo_documento_identidad": 2,
            "numero_documento_identidad": "BO12345",
            "razon_social": "CLIENTE EXTRANJERO",
            "direccion": "Calle Ficticia",
            "numero_casa": "100",
        }
    )

    country = root.find(f".//{{{_NS}}}rGEveNom/{{{_NS}}}dDesPaisRe").text
    assert len(country) > 30


def test_a_motive_with_line_breaks_is_refused() -> None:
    with pytest.raises(SifenValidationError, match="events.invalid_motivo_whitespace"):
        _build(
            {
                "naturaleza": 2,
                "tipo_operacion": 2,
                "tipo_documento_identidad": 1,
                "numero_documento_identidad": "1234567",
                "razon_social": "PERSONA FICTICIA",
            },
            motivo="Nominacion\nde la factura",
        )
