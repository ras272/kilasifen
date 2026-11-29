"""SIFEN double at the HTTP session: real gateways, real transport, no network.

Only the ``requests`` session is replaced. Every gateway, the engine's
``RequestsTransport`` and the readers run as in production, so a test sees the
exact URL each request was addressed to. Nothing ever leaves the process.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from kilasifen.engine.transmision.base import RequestsTransport, TransmisionBase

NS = "http://ekuatia.set.gov.py/sifen/xsd"
TEST_HOST = "sifen-test.set.gov.py"
PRODUCTION_HOST = "sifen.set.gov.py"

#: Service of each path, as the engine addresses them (MT v150 §7.10).
_SERVICE_BY_PATH = {
    "/de/ws/sync/recibe.wsdl": "recep_de",
    "/de/ws/consultas/consulta.wsdl": "cons_de",
    "/de/ws/consultas/consulta-ruc.wsdl": "cons_ruc",
    "/de/ws/eventos/evento.wsdl": "evento",
}


#: ``gCamFuFD`` of a DE signed for the test environment. The worker refuses a
#: signed DE whose QR link is not its route's (ADR-0006), so doubles of the
#: emission engine sign with it too.
TEST_QR_LINK = "https://ekuatia.set.gov.py/consultas-test/qr?nVersion=150"
TEST_QR_FIELD = f"<gCamFuFD><dCarQR>{TEST_QR_LINK}</dCarQR></gCamFuFD>"
#: The same field for a DE signed for production.
PRODUCTION_QR_FIELD = (
    "<gCamFuFD><dCarQR>"
    "https://ekuatia.set.gov.py/consultas/qr?nVersion=150"
    "</dCarQR></gCamFuFD>"
)


def soap12(body: str) -> str:
    return (
        '<env:Envelope xmlns:env="http://www.w3.org/2003/05/soap-envelope">'
        f"<env:Header/><env:Body>{body}</env:Body></env:Envelope>"
    )


APPROVED_RECEPTION = (
    f'<rRetEnviDe xmlns="{NS}"><rProtDe>'
    "<Id>01444444017001001000000012026042711234567895</Id>"
    "<dFecProc>2026-11-29T10:15:00-03:00</dFecProc>"
    "<dEstRes>Aprobado</dEstRes><dProtAut>1234567890</dProtAut>"
    "<gResProc><dCodRes>0260</dCodRes>"
    "<dMsgRes>Autorizacion del DE satisfactoria</dMsgRes></gResProc>"
    "</rProtDe></rRetEnviDe>"
)
CDC_NOT_FOUND = (
    f'<rEnviConsDeResponse xmlns="{NS}">'
    "<dFecProc>2026-11-29T10:00:00-03:00</dFecProc>"
    "<dCodRes>0420</dCodRes>"
    "<dMsgRes>Documento No Existe en SIFEN o ha sido Rechazado</dMsgRes>"
    "</rEnviConsDeResponse>"
)
RUC_NOT_FOUND = (
    f'<rResEnviConsRUC xmlns="{NS}"><dCodRes>0500</dCodRes>'
    "<dMsgRes>RUC inexistente</dMsgRes></rResEnviConsRUC>"
)
EVENT_REGISTERED = (
    f'<rRetEnviEventoDe xmlns="{NS}">'
    "<dFecProc>2026-11-29T10:00:00-03:00</dFecProc>"
    "<gResProcEVe><dEstRes>Aprobado</dEstRes><dProtAut>77</dProtAut>"
    "<gResProc><dCodRes>0600</dCodRes>"
    "<dMsgRes>Evento registrado correctamente</dMsgRes></gResProc>"
    "</gResProcEVe></rRetEnviEventoDe>"
)

DEFAULT_ANSWERS = {
    "recep_de": APPROVED_RECEPTION,
    "cons_de": CDC_NOT_FOUND,
    "cons_ruc": RUC_NOT_FOUND,
    "evento": EVENT_REGISTERED,
}


@dataclass(frozen=True, slots=True)
class Call:
    """One request the fake SIFEN received."""

    host: str
    service: str
    body: str


class _Response:
    def __init__(self, body: str) -> None:
        self.status_code = 200
        self.content = body.encode("utf-8")

    def raise_for_status(self) -> None:
        return None


@dataclass
class FakeSifenSession:
    """``requests`` session double: answers by service, records every call."""

    answers: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_ANSWERS))
    calls: list[Call] = field(default_factory=list)

    def post(self, url: str, data: bytes, headers: dict, timeout: float):
        del headers, timeout
        parts = urlsplit(url)
        service = _SERVICE_BY_PATH[parts.path]
        self.calls.append(
            Call(host=parts.hostname or "", service=service, body=data.decode())
        )
        return _Response(soap12(self.answers[service]))

    def close(self) -> None:
        return None

    @property
    def hosts(self) -> list[str]:
        return [call.host for call in self.calls]


@contextmanager
def fake_sifen(monkeypatch) -> Iterator[FakeSifenSession]:
    """Route every engine transport of this test to a :class:`FakeSifenSession`."""

    session = FakeSifenSession()

    def transport(self: TransmisionBase) -> RequestsTransport:
        return RequestsTransport(
            session,
            timeout=self.timeout,
            max_retries=self.max_retries,
            backoff_factor=self.retry_backoff,
            reintentar_ambiguos=self._REINTENTA_ERRORES_AMBIGUOS,
        )

    monkeypatch.setattr(TransmisionBase, "_get_transport", transport)
    yield session
