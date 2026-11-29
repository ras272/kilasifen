from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from kilasifen.domain.sandbox import SandboxOutcome
from kilasifen.engine.sdk.errors import SifenTimeoutError
from kilasifen.infrastructure.sandbox.transport import DeterministicSandboxTransport
from kilasifen.infrastructure.sifen.engine import KilaSifenEmissionEngine


@pytest.mark.parametrize(
    ("forced_outcome", "expected_status", "expected_code"),
    [
        (SandboxOutcome.APPROVED, "approved", "0260"),
        (
            SandboxOutcome.APPROVED_WITH_OBSERVATION,
            "approved_with_observation",
            "0260",
        ),
        (SandboxOutcome.REJECTED, "rejected", "1330"),
    ],
)
def test_sandbox_transport_forces_outcome_without_live_sifen(
    forced_outcome: SandboxOutcome,
    expected_status: str,
    expected_code: str,
) -> None:
    mapper = Mock()
    mapper.map_document.return_value = SimpleNamespace(
        generated_xml='<rDE><DE Id="0180012345"/></rDE>',
        signed_xml='<rDE><DE Id="0180012345"/><Signature/></rDE>',
        doc_id="0180012345",
    )
    engine = KilaSifenEmissionEngine(
        mapper=mapper,
        deployment_environment="test",
        transport=DeterministicSandboxTransport(
            tax_environment="test",
            outcome=forced_outcome,
        ),
    )

    emitter = SimpleNamespace(tax_environment="test")
    prepared = engine.prepare_document(
        document=Mock(),
        emitter=emitter,
        certificate_bytes=b"not-used-by-sandbox",
        certificate_password="not-used-by-sandbox",
        stamping=Mock(),
    )
    result = engine.submit_prepared(
        request_xml=prepared.request_xml,
        emitter=emitter,
        certificate_bytes=b"not-used-by-sandbox",
        certificate_password="not-used-by-sandbox",
    )

    assert prepared.cdc == "0180012345"
    assert result.sifen_status == expected_status
    assert result.result_code == expected_code
    assert f"<outcome>{forced_outcome.value}</outcome>" in result.response_raw


@pytest.mark.parametrize(
    ("forced_outcome", "expected_message"),
    [
        (SandboxOutcome.TRANSPORT_TIMEOUT, "timeout de transporte"),
        (
            SandboxOutcome.ACCEPTED_BUT_RESPONSE_LOST,
            "acepto el DE pero se perdio la respuesta",
        ),
    ],
)
def test_sandbox_transport_simulates_ambiguous_transport_failures(
    forced_outcome: SandboxOutcome,
    expected_message: str,
) -> None:
    transport = DeterministicSandboxTransport(
        tax_environment="test",
        outcome=forced_outcome,
    )

    with pytest.raises(SifenTimeoutError, match=expected_message):
        transport.submit(
            request_xml="<rEnviDe/>",
            tax_environment="test",
            certificate_bytes=b"unused",
            certificate_password="unused",
        )


@pytest.mark.parametrize("tax_environment", ["production", "staging", ""])
def test_sandbox_transport_cannot_be_built_for_an_emitter_outside_test(
    tax_environment: str,
) -> None:
    # ADR-0006: the emitter decides, not the installation's runtime.
    with pytest.raises(ValueError, match="test emitter"):
        DeterministicSandboxTransport(
            tax_environment=tax_environment,
            outcome=SandboxOutcome.APPROVED,
        )


def test_sandbox_transport_refuses_production_emitter() -> None:
    transport = DeterministicSandboxTransport(
        tax_environment="test",
        outcome=SandboxOutcome.APPROVED,
    )

    with pytest.raises(ValueError, match="test emitter"):
        transport.submit(
            request_xml="<rEnviDe/>",
            tax_environment="production",
            certificate_bytes=b"unused",
            certificate_password="unused",
        )
