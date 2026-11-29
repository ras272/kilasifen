"""The KuDE prints the environment the document recorded (ADR-0006)."""

from dataclasses import replace

import pytest

from kilasifen.domain.emitters.environments import TaxEnvironmentError
from kilasifen.infrastructure.kude.data_extractor import extract_kude_data
from tests.infrastructure.test_kude_pdf import _document_for_scenario, _emitter


def _document(sifen_environment: str | None):
    return replace(
        _document_for_scenario("factura_b2b_iva10", "factura"),
        sifen_environment=sifen_environment,
    )


@pytest.mark.parametrize(
    ("environment", "label", "portal"),
    [
        ("test", "test", "https://ekuatia.set.gov.py/consultas-test/"),
        ("production", "produccion", "https://ekuatia.set.gov.py/consultas/"),
    ],
)
def test_the_kude_follows_the_documents_record(
    environment: str, label: str, portal: str
) -> None:
    data = extract_kude_data(
        document=_document(environment), emitter=_emitter(ambiente=environment)
    )

    assert data["kude"]["ambiente"] == label
    assert data["kude"]["consulta_publica"]["portal_url"] == portal
    assert bool(data["kude"]["ambiente_warning"]) is (environment == "test")


@pytest.mark.parametrize("environment", ["staging", "", "PRODUCTION"])
def test_an_unknown_environment_is_never_printed_as_production(
    environment: str,
) -> None:
    with pytest.raises(TaxEnvironmentError) as refused:
        extract_kude_data(
            document=_document(environment), emitter=_emitter(ambiente="production")
        )

    assert refused.value.code == "sifen.environment_unknown"
