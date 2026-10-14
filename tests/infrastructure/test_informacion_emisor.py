"""dInfoEmi (B005) in the DE and the KuDE."""

from __future__ import annotations

from dataclasses import replace
from xml.etree import ElementTree as ET

from kilasifen.infrastructure.kude.data_extractor import extract_kude_data
from kilasifen.infrastructure.kude.pdf_renderer import render_kude_pdf
from kilasifen.infrastructure.sifen.typed_xml_builder import build_typed_document_xml
from kilasifen.testing.typed_documents import (
    factura_payload,
    fictional_emitter,
    fictional_stamping,
    typed_document,
)

_NS = {"s": "http://ekuatia.set.gov.py/sifen/xsd"}
_INFO = "Pedido 4471 - entregar en deposito"


def _document(**changes):
    document = typed_document(factura_payload(**changes))
    xml = build_typed_document_xml(
        document=document, emitter=fictional_emitter(), stamping=fictional_stamping()
    ).generated_xml
    root = ET.fromstring(xml.encode("utf-8"))
    cdc = root.find("s:DE", _NS).attrib["Id"]
    return replace(document, signed_xml=xml, cdc=cdc), root


def test_dinfoemi_follows_dcodseg_in_gopede() -> None:
    _, root = _document(informacion_emisor=_INFO)

    gope = root.find("s:DE/s:gOpeDE", _NS)
    assert [child.tag.split("}")[1] for child in gope] == [
        "iTipEmi",
        "dDesTipEmi",
        "dCodSeg",
        "dInfoEmi",
    ]
    assert gope.find("s:dInfoEmi", _NS).text == _INFO


def test_without_informacion_emisor_there_is_no_dinfoemi() -> None:
    _, root = _document()

    assert root.find("s:DE/s:gOpeDE/s:dInfoEmi", _NS) is None


def test_the_kude_prints_dinfoemi_from_the_xml() -> None:
    document, _ = _document(informacion_emisor=_INFO)
    emitter = fictional_emitter()

    data = extract_kude_data(document=document, emitter=emitter)["kude"]
    pdf = render_kude_pdf(document=document, emitter=emitter)

    assert data["informacion_emisor"] == _INFO
    assert data["informacion_adicional"] is None
    assert pdf.startswith(b"%PDF")
