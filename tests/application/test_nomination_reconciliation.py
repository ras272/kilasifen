"""An uncertain nominacion is read back from xContEv before a resend (F73)."""

from __future__ import annotations

from dataclasses import dataclass, field

from kilasifen.application.events.attempts import (
    NOMINATION_EVENT_TYPE,
    EventAnswered,
    EventAttempt,
    EventFoundRegistered,
    EventUnresolved,
    run_event_attempt,
)
from kilasifen.infrastructure.sifen.event import EventSubmissionOutcome
from kilasifen.infrastructure.sifen.query import QUERY_FOUND, DocumentQueryOutcome
from kilasifen.infrastructure.sifen.responses import DocumentContainer, RegisteredEvent
from kilasifen.testing.typed_documents import fictional_emitter
from tests._fake_sifen import TEST_QR_FIELD

_CDC = "01444444017001001000010222026100611589812124"
_APPROVED = EventSubmissionOutcome(
    response_raw="<rRetEnviEventoDe/>",
    status="approved",
    result_code="0600",
    result_message="Evento registrado correctamente",
    protocol="5501",
)


def _rejection(code: str) -> EventSubmissionOutcome:
    return EventSubmissionOutcome(
        response_raw="<rRetEnviEventoDe/>",
        status="rejected",
        result_code=code,
        result_message=f"rechazo {code}",
        protocol=None,
    )


@dataclass
class _Gateway:
    outcome: EventSubmissionOutcome = field(default_factory=lambda: _APPROVED)
    submitted: list[str] = field(default_factory=list)

    def submit_prepared(self, *, request_xml: str, **kwargs) -> EventSubmissionOutcome:
        del kwargs
        self.submitted.append(request_xml)
        return self.outcome


@dataclass
class _Query:
    registered: tuple[str, ...] = ()
    calls: int = 0

    def query_document(self, *, cdc: str, **kwargs) -> DocumentQueryOutcome:
        del kwargs
        self.calls += 1
        events = tuple(
            RegisteredEvent(kind=kind, cdc=cdc, protocol="9900", state_text="Aprobado")
            for kind in self.registered
        )
        return DocumentQueryOutcome(
            cdc=cdc,
            request_xml="<rEnviConsDeRequest/>",
            response_raw="<rEnviConsDeResponse/>",
            result_code="0422",
            result_message="CDC encontrado",
            status=QUERY_FOUND,
            content_xml="<rContDe/>",
            processed_at=None,
            container=DocumentContainer(
                document_xml="<rDE/>", protocol="1", events=events
            ),
        )


def _attempt(*, after_uncertain: bool) -> EventAttempt:
    return EventAttempt(
        job_id="job-1",
        event_id="event-1",
        attempt_number=2,
        request_xml="<rEnviEventoDe/>",
        emitter=fictional_emitter(),
        certificate_bytes=b"certificate",
        certificate_password="password",
        event_type=NOMINATION_EVENT_TYPE,
        document_cdc=_CDC,
        after_uncertain_attempt=after_uncertain,
        document_signed_xml=f"<rDE><Signature/>{TEST_QR_FIELD}</rDE>",
    )


def test_a_registered_nomination_is_settled_without_resending() -> None:
    gateway = _Gateway()

    result = run_event_attempt(
        gateway, _Query(registered=("nominacion",)), _attempt(after_uncertain=True)
    )

    assert isinstance(result, EventFoundRegistered)
    assert result.protocol == "9900"
    assert gateway.submitted == []


def test_without_a_registered_nomination_the_same_event_is_sent() -> None:
    gateway = _Gateway()
    query = _Query(registered=("cancelacion",))

    result = run_event_attempt(gateway, query, _attempt(after_uncertain=True))

    assert isinstance(result, EventAnswered)
    assert result.outcome.status == "approved"
    assert (query.calls, len(gateway.submitted)) == (1, 1)


def test_4453_is_not_believed_when_xcontev_shows_no_nomination() -> None:
    result = run_event_attempt(
        _Gateway(outcome=_rejection("4453")), _Query(), _attempt(after_uncertain=False)
    )

    assert isinstance(result, EventUnresolved)
    assert "4453" in result.message


def test_4453_settles_the_nomination_xcontev_shows() -> None:
    result = run_event_attempt(
        _Gateway(outcome=_rejection("4453")),
        _Query(registered=("nominacion",)),
        _attempt(after_uncertain=False),
    )

    assert isinstance(result, EventFoundRegistered)


def test_other_rejections_are_believed_without_a_query() -> None:
    # 4469: the invoice receiver is not innominado; nothing to reconcile.
    query = _Query()

    result = run_event_attempt(
        _Gateway(outcome=_rejection("4469")), query, _attempt(after_uncertain=False)
    )

    assert isinstance(result, EventAnswered)
    assert result.outcome.result_code == "4469"
    assert query.calls == 0
