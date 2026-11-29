"""Every SIFEN call reaches the host of its emitter's environment (ADR-0006).

The gateways, the engine transport and the readers are the real ones; only
the HTTP session is a double, so each test sees the URL a request was
addressed to and nothing leaves the process.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from kilasifen.domain.emitters.environments import TaxEnvironmentError
from kilasifen.engine import PRODUCCION, TEST
from kilasifen.engine.transmision import config as engine_config
from kilasifen.infrastructure.sifen.engine import (
    KilaSifenDocumentTransport,
    KilaSifenEmissionEngine,
)
from kilasifen.infrastructure.sifen.event import KilaSifenEventGateway
from kilasifen.infrastructure.sifen.query import KilaSifenQueryGateway
from kilasifen.infrastructure.sifen.routing import allowed_route, sifen_route
from tests._fake_sifen import PRODUCTION_HOST, TEST_HOST, fake_sifen

_CDC = "01444444017001001000000012026042711234567895"
_HOSTS = {"test": TEST_HOST, "production": PRODUCTION_HOST}
_BOTH = frozenset({"test", "production"})


def _emitter(tax_environment: str) -> SimpleNamespace:
    return SimpleNamespace(tax_environment=tax_environment)


def _send_document(engine: KilaSifenEmissionEngine, tax_environment: str):
    return engine.submit_prepared(
        request_xml="<rEnviDe/>",
        emitter=_emitter(tax_environment),
        certificate_bytes=b"",
        certificate_password="",
    )


def _query_document(gateway: KilaSifenQueryGateway, tax_environment: str):
    return gateway.query_document(
        emitter=_emitter(tax_environment),
        certificate_bytes=b"",
        certificate_password="",
        cdc=_CDC,
    )


def _query_ruc(gateway: KilaSifenQueryGateway, tax_environment: str):
    return gateway.query_ruc(
        emitter=_emitter(tax_environment),
        certificate_bytes=b"",
        certificate_password="",
        ruc="80025298-5",
    )


def _send_event(gateway: KilaSifenEventGateway, tax_environment: str):
    return gateway.submit_prepared(
        request_xml="<rEnviEventoDe/>",
        emitter=_emitter(tax_environment),
        certificate_bytes=b"",
        certificate_password="",
    )


@pytest.mark.parametrize("tax_environment", ["test", "production"])
def test_the_document_reception_goes_to_the_emitter_environment(
    monkeypatch, tax_environment: str
) -> None:
    engine = KilaSifenEmissionEngine(
        mapper=object(),
        deployment_environment="production",
        transport=KilaSifenDocumentTransport(),
    )

    with fake_sifen(monkeypatch) as sifen:
        outcome = _send_document(engine, tax_environment)

    assert outcome.sifen_status == "approved"
    assert [(call.host, call.service) for call in sifen.calls] == [
        (_HOSTS[tax_environment], "recep_de")
    ]


@pytest.mark.parametrize("tax_environment", ["test", "production"])
def test_both_queries_go_to_the_emitter_environment(
    monkeypatch, tax_environment: str
) -> None:
    gateway = KilaSifenQueryGateway("production", sleep=lambda _seconds: None)

    with fake_sifen(monkeypatch) as sifen:
        document = _query_document(gateway, tax_environment)
        ruc = _query_ruc(gateway, tax_environment)

    assert document.result_code == "0420"
    assert ruc.status == "not_found"
    assert [(call.host, call.service) for call in sifen.calls] == [
        (_HOSTS[tax_environment], "cons_de"),
        (_HOSTS[tax_environment], "cons_ruc"),
    ]


@pytest.mark.parametrize("tax_environment", ["test", "production"])
def test_the_event_goes_to_the_emitter_environment(
    monkeypatch, tax_environment: str
) -> None:
    gateway = KilaSifenEventGateway("production")

    with fake_sifen(monkeypatch) as sifen:
        outcome = _send_event(gateway, tax_environment)

    assert outcome.status == "approved"
    assert [(call.host, call.service) for call in sifen.calls] == [
        (_HOSTS[tax_environment], "evento")
    ]


def test_a_production_installation_routes_interleaved_emitters_each_to_its_host(
    monkeypatch,
) -> None:
    engine = KilaSifenEmissionEngine(
        mapper=object(),
        deployment_environment="production",
        transport=KilaSifenDocumentTransport(),
    )
    queries = KilaSifenQueryGateway("production", sleep=lambda _seconds: None)
    events = KilaSifenEventGateway("production")
    order = ["test", "production", "production", "test", "test", "production"]

    with fake_sifen(monkeypatch) as sifen:
        for tax_environment in order:
            _send_document(engine, tax_environment)
            _query_document(queries, tax_environment)
            _send_event(events, tax_environment)

    expected = [_HOSTS[environment] for environment in order for _ in range(3)]
    assert sifen.hosts == expected


def test_a_test_installation_never_addresses_a_production_emitter(
    monkeypatch,
) -> None:
    engine = KilaSifenEmissionEngine(
        mapper=object(), transport=KilaSifenDocumentTransport()
    )
    queries = KilaSifenQueryGateway("test", sleep=lambda _seconds: None)
    events = KilaSifenEventGateway("test")

    with fake_sifen(monkeypatch) as sifen:
        for call in (
            lambda: _send_document(engine, "production"),
            lambda: _query_document(queries, "production"),
            lambda: _query_ruc(queries, "production"),
            lambda: _send_event(events, "production"),
        ):
            with pytest.raises(TaxEnvironmentError) as refused:
                call()
            assert refused.value.code == "sifen.environment_not_allowed"
            assert refused.value.details == {
                "tax_environment": "production",
                "allowed": ["test"],
            }

    assert sifen.calls == []


@pytest.mark.parametrize("value", ["staging", "", "PRODUCTION", "prod", None])
def test_an_unknown_environment_is_refused_by_every_gateway(
    monkeypatch, value
) -> None:
    engine = KilaSifenEmissionEngine(
        mapper=object(),
        deployment_environment="production",
        transport=KilaSifenDocumentTransport(),
    )
    queries = KilaSifenQueryGateway("production", sleep=lambda _seconds: None)
    events = KilaSifenEventGateway("production")

    with fake_sifen(monkeypatch) as sifen:
        for call in (
            lambda: _send_document(engine, value),
            lambda: KilaSifenDocumentTransport().submit(
                request_xml="<rEnviDe/>",
                tax_environment=value,
                certificate_bytes=b"",
                certificate_password="",
            ),
            lambda: _query_document(queries, value),
            lambda: _query_ruc(queries, value),
            lambda: _send_event(events, value),
        ):
            with pytest.raises(TaxEnvironmentError) as refused:
                call()
            assert refused.value.code == "sifen.environment_unknown"

    assert sifen.calls == []


@pytest.mark.parametrize(
    "gateway",
    [KilaSifenEmissionEngine, KilaSifenEventGateway, KilaSifenQueryGateway],
)
def test_a_gateway_with_an_unknown_installation_reach_cannot_be_built(
    gateway,
) -> None:
    with pytest.raises(TaxEnvironmentError) as refused:
        gateway(deployment_environment="staging")

    assert refused.value.code == "sifen.environment_unknown"


def test_the_mapping_is_explicit_for_both_environments() -> None:
    assert sifen_route("test").ambiente == TEST
    assert sifen_route("production").ambiente == PRODUCCION
    assert allowed_route("test", allowed=_BOTH).endpoint("recep_de").startswith(
        f"https://{TEST_HOST}/"
    )
    assert allowed_route("production", allowed=_BOTH).endpoint("evento").startswith(
        f"https://{PRODUCTION_HOST}/"
    )


def test_an_endpoint_table_that_points_test_to_production_is_refused(
    monkeypatch,
) -> None:
    swapped = dict(engine_config.ENDPOINTS)
    swapped[TEST] = engine_config.ENDPOINTS[PRODUCCION]
    monkeypatch.setattr(engine_config, "ENDPOINTS", swapped)
    gateway = KilaSifenEventGateway("production")

    with fake_sifen(monkeypatch) as sifen:
        with pytest.raises(TaxEnvironmentError) as refused:
            _send_event(gateway, "test")

    assert refused.value.code == "sifen.environment_host_mismatch"
    assert refused.value.details["expected_host"] == TEST_HOST
    assert refused.value.details["resolved_host"] == PRODUCTION_HOST
    assert sifen.calls == []


def test_a_process_without_production_addresses_refuses_production(
    monkeypatch,
) -> None:
    # What scripts/sifen_test_smoke.py does before talking to sifen-test.
    test_only = {TEST: engine_config.ENDPOINTS[TEST]}
    monkeypatch.setattr(engine_config, "ENDPOINTS", test_only)

    with pytest.raises(TaxEnvironmentError) as refused:
        allowed_route("production", allowed=_BOTH).endpoint("recep_de")

    assert refused.value.code == "sifen.environment_host_mismatch"
    assert refused.value.details["resolved_host"] is None
