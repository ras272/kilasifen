from dataclasses import replace
from datetime import date, datetime, timezone
from xml.etree import ElementTree as ET

import pytest

from kilasifen.domain.documents.models import Document
from kilasifen.domain.emitters.models import Emitter
from kilasifen.domain.stampings.models import Stamping
from kilasifen.engine.sdk.errors import SifenValidationError
from kilasifen.infrastructure.sifen.mapper import KilaSifenPayloadMapper
from kilasifen.infrastructure.sifen.typed_xml_builder import (
    DCARQR_PENDING_SIGNATURE,
    SIFEN_NS,
    _has_ds_namespace_prefix,
)
from kilasifen.testing.fiscal_profiles import fictional_fiscal_profile


def test_mapper_builds_factura_xml_from_typed_payload() -> None:
    mapper = KilaSifenPayloadMapper()
    document = _build_document(
        payload_snapshot={
            "typed_contract": {
                "contract": "factura_v1",
                "payload": {
                    "numero": 1001,
                    "fecha": "2026-04-25T10:00:00",
                    "cliente": {
                        "ruc": "80025298-5",
                        "razonSocial": "CLIENTE FICTICIO SA",
                        "tipo_contribuyente": 2,
                    },
                    "items": [
                        {
                            "codigo": "A-001",
                            "descripcion": "Producto",
                            "cantidad": 1,
                            "precioUnitario": 100000,
                            "iva": 10,
                        }
                    ],
                },
            }
        }
    )

    emission_input = mapper.map_document(
        document,
        emitter=_build_emitter(),
        stamping=_build_stamping(),
    )

    assert emission_input.generated_xml is not None
    assert "<iTiDE>1</iTiDE>" in emission_input.generated_xml
    assert "<dNumDoc>0001001</dNumDoc>" in emission_input.generated_xml
    assert "<dTotOpeGs>" not in emission_input.generated_xml
    assert "<dTotalGs>" not in emission_input.generated_xml
    assert emission_input.doc_id is not None
    assert f'Id="{emission_input.doc_id}"' in emission_input.generated_xml


def test_mapper_builds_nota_credito_xml_from_typed_payload() -> None:
    mapper = KilaSifenPayloadMapper()
    document = _build_document(
        payload_snapshot={
            "typed_contract": {
                "contract": "nota_credito_v1",
                "payload": {
                    "numero": 77,
                    "fecha": "2026-04-25T10:00:00",
                    "cliente": {
                        "ruc": "80025298-5",
                        "razonSocial": "CLIENTE FICTICIO SA",
                        "tipo_contribuyente": 2,
                    },
                    "documento_asociado": {
                        "cdc": "01800123450001001000000012026010112345678901"
                    },
                    "items": [
                        {
                            "codigo": "NC-001",
                            "descripcion": "Devolucion",
                            "cantidad": 1,
                            "precioUnitario": 50000,
                            "iva": 10,
                        }
                    ],
                },
            }
        }
    )

    emission_input = mapper.map_document(
        document,
        emitter=_build_emitter(),
        stamping=_build_stamping(),
    )

    assert emission_input.generated_xml is not None
    assert "<iTiDE>5</iTiDE>" in emission_input.generated_xml
    assert "<dNumDoc>0000077</dNumDoc>" in emission_input.generated_xml
    assert "<iTipTra>" not in emission_input.generated_xml
    assert "<dDesTipTra>" not in emission_input.generated_xml
    assert "<gCamDEAsoc>" in emission_input.generated_xml
    associated_cdc = "01800123450001001000000012026010112345678901"
    assert associated_cdc in emission_input.generated_xml
    assert emission_input.doc_id is not None


def test_mapper_rejects_typed_payload_without_required_fields() -> None:
    mapper = KilaSifenPayloadMapper()
    document = _build_document(
        payload_snapshot={
            "typed_contract": {
                "contract": "factura_v1",
                "payload": {"numero": 1001},
            }
        }
    )

    with pytest.raises(SifenValidationError):
        mapper.map_document(
            document,
            emitter=_build_emitter(),
            stamping=_build_stamping(),
        )


def test_mapper_rejects_receiver_address_without_house_number() -> None:
    mapper = KilaSifenPayloadMapper()
    document = _build_document(
        payload_snapshot={
            "typed_contract": {
                "contract": "factura_v1",
                "payload": {
                    "numero": 1001,
                    "fecha": "2026-04-25T10:00:00",
                    "cliente": {
                        "naturaleza": 1,
                        "tipo_operacion": 1,
                        "tipo_contribuyente": 2,
                        "ruc": "80025298-5",
                        "razon_social": "CLIENTE FICTICIO SA",
                        "direccion": "ASUNCION",
                    },
                    "items": [
                        {
                            "codigo": "A-001",
                            "descripcion": "Producto",
                            "cantidad": 1,
                            "precioUnitario": 100000,
                            "iva": 10,
                        }
                    ],
                },
            }
        }
    )

    with pytest.raises(
        SifenValidationError,
        match="documents.cliente.numero_casa_required",
    ):
        mapper.map_document(
            document,
            emitter=_build_emitter(),
            stamping=_build_stamping(),
        )


def test_mapper_accepts_ds_colon_inside_text_content() -> None:
    mapper = KilaSifenPayloadMapper()
    document = _build_document(
        payload_snapshot={
            "typed_contract": {
                "contract": "factura_v1",
                "payload": {
                    "numero": 1001,
                    "fecha": "2026-04-25T10:00:00",
                    "cliente": {
                        "ruc": "80025298-5",
                        "razonSocial": "CLIENTE FICTICIO SA",
                        "tipo_contribuyente": 2,
                    },
                    "items": [
                        {
                            "codigo": "A-001",
                            "descripcion": "Brands: zapatillas y cards: regalo",
                            "cantidad": 1,
                            "precioUnitario": 100000,
                            "iva": 10,
                        }
                    ],
                },
            }
        }
    )

    emission_input = mapper.map_document(
        document,
        emitter=_build_emitter(),
        stamping=_build_stamping(),
    )

    assert emission_input.generated_xml is not None
    assert "Brands: zapatillas y cards: regalo" in emission_input.generated_xml


@pytest.mark.parametrize(
    "xml_text",
    [
        '<rDE><ds:Signature xmlns:ds="http://www.w3.org/2000/09/xmldsig#"/></rDE>',
        "<rDE></ds:Signature></rDE>",
        '<rDE xmlns:ds="http://www.w3.org/2000/09/xmldsig#"/>',
    ],
)
def test_ds_prefix_detection_flags_real_markup(xml_text: str) -> None:
    assert _has_ds_namespace_prefix(xml_text)


def test_ds_prefix_detection_ignores_escaped_text() -> None:
    xml_text = "<rDE><dDesProSer>Brands: &lt;ds:x&gt; cards: 1</dDesProSer></rDE>"

    assert not _has_ds_namespace_prefix(xml_text)


def test_persisted_security_code_feeds_dcodseg_and_the_cdc() -> None:
    mapper = KilaSifenPayloadMapper()
    document = replace(
        _build_document(payload_snapshot=_minimal_factura_snapshot()),
        security_code="731640258",
    )

    emission_input = mapper.map_document(
        document, emitter=_build_emitter(), stamping=_build_stamping()
    )

    assert "<dCodSeg>731640258</dCodSeg>" in emission_input.generated_xml
    # MT v150 §10.1: dCodSeg occupies positions 35-43 of the CDC.
    assert emission_input.doc_id[34:43] == "731640258"


def test_rebuilding_the_same_document_yields_the_same_cdc() -> None:
    mapper = KilaSifenPayloadMapper()
    document = _build_document(payload_snapshot=_minimal_factura_snapshot())

    first = mapper.map_document(
        document, emitter=_build_emitter(), stamping=_build_stamping()
    )
    second = mapper.map_document(
        document, emitter=_build_emitter(), stamping=_build_stamping()
    )

    assert first.doc_id == second.doc_id


def test_document_without_security_code_is_refused_instead_of_a_constant() -> None:
    mapper = KilaSifenPayloadMapper()
    document = replace(
        _build_document(payload_snapshot=_minimal_factura_snapshot()),
        security_code=None,
    )

    with pytest.raises(SifenValidationError, match="codigo_seguridad.missing"):
        mapper.map_document(
            document, emitter=_build_emitter(), stamping=_build_stamping()
        )


def test_security_code_equal_to_the_document_number_is_refused() -> None:
    mapper = KilaSifenPayloadMapper()
    document = replace(
        _build_document(payload_snapshot=_minimal_factura_snapshot()),
        security_code="000001001",
    )

    with pytest.raises(SifenValidationError, match="equals_numero"):
        mapper.map_document(
            document, emitter=_build_emitter(), stamping=_build_stamping()
        )


def test_unsigned_xml_carries_a_neutral_dcarqr_until_signing() -> None:
    mapper = KilaSifenPayloadMapper()
    emission_input = mapper.map_document(
        _build_document(payload_snapshot=_minimal_factura_snapshot()),
        emitter=_build_emitter(),
        stamping=_build_stamping(),
    )

    # The builder validated the XML against the XSD (dCarQR 100-600) before
    # returning it; the marker holds no URL, CDC, receptor or amount.
    dcarqr = ET.fromstring(emission_input.generated_xml).findtext(
        f"{{{SIFEN_NS}}}gCamFuFD/{{{SIFEN_NS}}}dCarQR"
    )
    assert dcarqr == DCARQR_PENDING_SIGNATURE
    assert 100 <= len(dcarqr) <= 600
    assert "http" not in dcarqr
    assert emission_input.doc_id not in dcarqr
    assert "80025298" not in dcarqr


@pytest.mark.parametrize("timbrado", ["01234567", "12345678"])
def test_printed_associated_document_keeps_its_stamping_number(timbrado: str) -> None:
    # H005 dNTimDI is XSD tdNumTim: 8 characters, leading zeros included.
    snapshot = _minimal_factura_snapshot()
    snapshot["typed_contract"]["payload"]["documento_asociado"] = {
        "tipo": "impreso",
        "timbrado": timbrado,
        "establecimiento": "001",
        "punto": "001",
        "numero": "123",
        "tipo_documento_impreso": 1,
        "fecha_emision": "2026-03-01",
    }

    emission_input = KilaSifenPayloadMapper().map_document(
        _build_document(payload_snapshot=snapshot),
        emitter=_build_emitter(),
        stamping=_build_stamping(),
    )

    associated = ET.fromstring(emission_input.generated_xml).find(
        f"{{{SIFEN_NS}}}DE/{{{SIFEN_NS}}}gCamDEAsoc"
    )
    assert associated.findtext(f"{{{SIFEN_NS}}}dNTimDI") == timbrado


def _minimal_factura_snapshot() -> dict:
    return {
        "typed_contract": {
            "contract": "factura_v1",
            "payload": {
                "numero": 1001,
                "fecha": "2026-04-25T10:00:00",
                "cliente": {
                    "ruc": "80025298-5",
                    "razonSocial": "CLIENTE FICTICIO SA",
                    "tipo_contribuyente": 2,
                },
                "items": [
                    {
                        "codigo": "A-001",
                        "descripcion": "Producto",
                        "cantidad": 1,
                        "precioUnitario": 100000,
                        "iva": 10,
                    }
                ],
            },
        }
    }


def _build_document(*, payload_snapshot: dict) -> Document:
    return Document(
        id="doc-1",
        emitter_id="emitter-1",
        external_id="erp-doc-1",
        idempotency_key="idem-doc-1",
        document_type="factura",
        payload_snapshot=payload_snapshot,
        generated_xml=None,
        signed_xml=None,
        sifen_request_xml=None,
        sifen_response_raw=None,
        last_query_request_xml=None,
        last_query_response_raw=None,
        last_query_at=None,
        cdc=None,
        internal_status="queued",
        sifen_status=None,
        sifen_result_code=None,
        sifen_result_message=None,
        created_at=_now(),
        updated_at=_now(),
        security_code="482019375",
    )


def _build_emitter() -> Emitter:
    return Emitter(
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
        fiscal_profile=fictional_fiscal_profile(),
    )


def _build_stamping() -> Stamping:
    return Stamping(
        id="stamp-1",
        emitter_id="emitter-1",
        number="44444401",
        start_date=date(2024, 3, 11),
        end_date=None,
        is_active=True,
        status="active",
        created_at=_now(),
        updated_at=_now(),
    )


def _now() -> datetime:
    return datetime.now(timezone.utc)
