"""One attempt to submit a fiscal event, split around the SIFEN call.

The worker commits the exact ``rEnviEventoDe`` (event status ``submitting``)
before :func:`run_event_attempt` talks to SIFEN, and records the result in a
second transaction. While SIFEN answers no transaction or row lock is held.

There is no service to query events: the events registered on a CDC come
back from siConsDE in ``rContDe/xContEv`` (MT v150 §8 p. 42, §9.4.3 pp.
51-52). So a cancellation whose earlier attempt may have been registered is
reconciled through the CDC before anything else (DECISIONES F70):

- an attempt that follows an uncertain one queries the CDC first and only
  sends the stored signed event again when no cancellation is registered;
- an answer 4002, 4003, 4009 or 4010 can hide an earlier registration
  (which one SIFEN returns is NO DETERMINADO, MT v150 §11.6.1 p. 134), so the
  CDC is queried before the rejection is believed;
- a rejection is only believed when the query shows the DTE without a
  cancellation. 4003 is never believed: SIFEN says the DTE "ya se encuentra
  con un evento que se esta requiriendo nuevamente (Duplicidad)" (GEC002b),
  so when ``xContEv`` does not show it, or ``xContenDE`` cannot be read (its
  form is NO DETERMINADO), the event is left for an operator
  (``reconciliation_required``) instead of a false ``rejected``.

A nominacion is reconciled the same way (DECISIONES F73): ``xContEv`` lists
it as ``rGEveNom``, and 4453 (GENFE002b, NT 14: the DTE already holds a
nominacion) plays the part of 4003.

No service tells whether an inutilization was registered (NO DETERMINADO):
an answer 4066 to an attempt that follows an uncertain one is left for an
operator instead of being read as a rejection.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Protocol

from kilasifen.application.sifen_submissions import (
    describe_submission_failure,
    request_never_left,
)
from kilasifen.domain.common.sifen_results import (
    CANCELLATION_DUPLICATE_CODE,
    CANCELLATION_SUSPECT_CODES,
    INUTILIZATION_OVERLAP_CODE,
    NOMINATION_DUPLICATE_CODE,
)
from kilasifen.domain.emitters.environments import TaxEnvironmentError
from kilasifen.domain.emitters.models import Emitter
from kilasifen.domain.events.models import Event
from kilasifen.domain.events.nomination import (
    NOMINATION_EVENT_TYPE as DOMAIN_NOMINATION_EVENT_TYPE,
)
from kilasifen.domain.jobs.models import Job
from kilasifen.engine.sdk.errors import SifenError
from kilasifen.infrastructure.sifen.event import (
    EventSubmissionGateway,
    EventSubmissionOutcome,
)
from kilasifen.infrastructure.sifen.query import (
    QUERY_FOUND,
    QUERY_NOT_FOUND_OR_NOT_APPROVED,
    DocumentQueryOutcome,
    SifenQueryGateway,
)
from kilasifen.infrastructure.sifen.responses import (
    CANCELLATION_EVENT_KIND,
    NOMINATION_EVENT_KIND,
)
from kilasifen.infrastructure.sifen.routing import sifen_route

logger = logging.getLogger(__name__)

#: The exact request is persisted and a worker is sending it to SIFEN.
EVENT_SUBMITTING_STATUS = "submitting"

#: SIFEN's answer on the event could not be established automatically; an
#: operator retry runs the reconciliation again.
EVENT_RECONCILIATION_REQUIRED_STATUS = "reconciliation_required"

#: Event states after which SIFEN may hold the event although no final
#: answer was recorded (``submitted``: an answer without result code): the
#: next attempt must not trust a plain resend.
EVENT_UNCERTAIN_STATUSES = frozenset(
    {
        EVENT_SUBMITTING_STATUS,
        "submitted",
        "retry_pending",
        EVENT_RECONCILIATION_REQUIRED_STATUS,
    }
)

CANCEL_EVENT_TYPE = "cancel_document"
INUTILIZATION_EVENT_TYPE = "inutilize_numbers"
# Defined with its rules in the domain; re-exported next to the others.
NOMINATION_EVENT_TYPE = DOMAIN_NOMINATION_EVENT_TYPE

_ENVIRONMENT_REFUSED_MESSAGE = (
    "the SIFEN environment of this event was refused before anything was sent "
    "(see code and details); correct the data before an operator retry"
)

#: How long an attempt may still be waiting on SIFEN after its request was
#: stored. Every SIFEN call runs inside an RQ job, which RQ stops after 180 s
#: by default; the rest is margin.
EVENT_IN_FLIGHT_WINDOW = timedelta(minutes=5)


@dataclass(frozen=True, slots=True)
class EventAttempt:
    """What the first transaction of an event attempt committed for SIFEN.

    ``after_uncertain_attempt`` tells that an earlier attempt may have
    reached SIFEN without a recorded answer; ``document_cdc`` is the CDC a
    cancellation is reconciled with, and ``document_signed_xml`` the signed
    DE of that document, whose QR must belong to the environment every call
    of the attempt reaches (ADR-0006).
    """

    job_id: str
    event_id: str
    attempt_number: int
    request_xml: str
    emitter: Emitter
    # Kept out of repr so a log line or error report never carries them.
    certificate_bytes: bytes = field(repr=False)
    certificate_password: str = field(repr=False)
    event_type: str | None = None
    document_cdc: str | None = None
    after_uncertain_attempt: bool = False
    document_signed_xml: str | None = field(default=None, repr=False)

    @property
    def is_cancellation(self) -> bool:
        return self.event_type == CANCEL_EVENT_TYPE and bool(self.document_cdc)

    @property
    def is_nomination(self) -> bool:
        return self.event_type == NOMINATION_EVENT_TYPE and bool(self.document_cdc)


@dataclass(frozen=True, slots=True)
class _ReconciledEvent:
    """An event read back from ``xContEv`` before it is sent again."""

    kind: str
    label: str
    suspect_codes: frozenset[str]
    duplicate_code: str
    duplicate_message: str
    not_found_message: str


_CANCELLATION = _ReconciledEvent(
    kind=CANCELLATION_EVENT_KIND,
    label="cancellation",
    suspect_codes=CANCELLATION_SUSPECT_CODES,
    duplicate_code=CANCELLATION_DUPLICATE_CODE,
    duplicate_message=(
        "SIFEN answered 4003 (the DTE already holds this event, MT v150 "
        "§11.6.1 GEC002b) but siConsDE shows no cancellation in xContEv: the "
        "cancellation is not read as rejected"
    ),
    not_found_message=(
        "SIFEN answered 0420 for the CDC of an approved document: it may "
        "already be cancelled (NO DETERMINADO); nothing was sent"
    ),
)

_NOMINATION = _ReconciledEvent(
    kind=NOMINATION_EVENT_KIND,
    label="nominacion",
    suspect_codes=frozenset({NOMINATION_DUPLICATE_CODE}),
    duplicate_code=NOMINATION_DUPLICATE_CODE,
    duplicate_message=(
        "SIFEN answered 4453 (the DTE already holds a nominacion, NT 14 "
        "GENFE002b) but siConsDE shows no nominacion in xContEv: the "
        "nominacion is not read as rejected"
    ),
    not_found_message=(
        "SIFEN answered 0420 for the CDC of an approved invoice: it may have "
        "been cancelled (NO DETERMINADO); nothing was sent"
    ),
)


def _reconciled_event(attempt: "EventAttempt") -> _ReconciledEvent | None:
    if attempt.is_cancellation:
        return _CANCELLATION
    if attempt.is_nomination:
        return _NOMINATION
    return None


@dataclass(frozen=True, slots=True)
class FinishedEventJob:
    """The event job ended without a SIFEN call (already final, or refused)."""

    payload: dict[str, str | bool | None]


@dataclass(frozen=True, slots=True)
class DeferredEventJob:
    """A previous attempt may still be at SIFEN, so nothing is sent now.

    ``job.scheduled_at`` is when no earlier attempt can still be in flight;
    the caller dispatches the job again at that moment.
    """

    job: Job
    payload: dict[str, str | bool | None]


def in_flight_until(event: Event) -> datetime | None:
    """When an earlier attempt of ``event`` can no longer be waiting on SIFEN.

    Only an event left ``submitting`` (request stored, no outcome recorded)
    may still be in flight, and only within :data:`EVENT_IN_FLIGHT_WINDOW`
    of storing its request; ``None`` means no attempt can be in flight.
    """

    if event.status != EVENT_SUBMITTING_STATUS:
        return None
    stored_at = event.updated_at
    if stored_at.tzinfo is None:
        stored_at = stored_at.replace(tzinfo=timezone.utc)
    until = stored_at + EVENT_IN_FLIGHT_WINDOW
    return until if until > _now() else None


class EventAttemptResult(Protocol):
    """Outcome of one attempt, applied to its event and job."""

    def apply(self, event: Event, job: Job) -> tuple[Event, Job, str | None]:
        """Return the event, the job and the SIFEN protocol, if any."""


@dataclass(frozen=True, slots=True)
class EventAnswered:
    """SIFEN answered the submission."""

    outcome: EventSubmissionOutcome

    def apply(self, event: Event, job: Job) -> tuple[Event, Job, str | None]:
        outcome = self.outcome
        updated_event = replace(
            event,
            sifen_response_raw=outcome.response_raw,
            status=outcome.status,
            sifen_result_code=outcome.result_code,
            sifen_result_message=outcome.result_message,
            updated_at=_now(),
        )
        if outcome.status == "rejected":
            updated_job = replace(
                job,
                status="failed",
                error_snapshot={
                    "category": "sifen_rejection",
                    "code": outcome.result_code,
                    "message": outcome.result_message or "event rejected by sifen",
                },
                updated_at=_now(),
            )
        elif outcome.status == "approved":
            updated_job = replace(
                job, status="succeeded", error_snapshot=None, updated_at=_now()
            )
        else:
            updated_job = replace(
                job,
                status="retry_scheduled",
                error_snapshot={
                    "category": "sifen_pending",
                    "code": outcome.result_code,
                    "message": outcome.result_message,
                },
                updated_at=_now(),
            )
        return updated_event, updated_job, outcome.protocol


@dataclass(frozen=True, slots=True)
class EventFoundRegistered:
    """siConsDE shows the cancellation registered on the CDC (xContEv)."""

    query: DocumentQueryOutcome
    protocol: str | None
    answer: EventSubmissionOutcome | None = None

    def apply(self, event: Event, job: Job) -> tuple[Event, Job, str | None]:
        updated_event = replace(
            event,
            status="approved",
            sifen_response_raw=(
                self.answer.response_raw if self.answer else event.sifen_response_raw
            ),
            sifen_result_code=self.query.result_code,
            sifen_result_message=(
                "cancellation registered at SIFEN (found in siConsDE xContEv)"
            ),
            updated_at=_now(),
        )
        updated_job = replace(
            job, status="succeeded", error_snapshot=None, updated_at=_now()
        )
        return updated_event, updated_job, self.protocol


@dataclass(frozen=True, slots=True)
class EventUnresolved:
    """SIFEN's answer on the event cannot be established automatically."""

    message: str
    query: DocumentQueryOutcome | None = None
    answer: EventSubmissionOutcome | None = None

    def apply(self, event: Event, job: Job) -> tuple[Event, Job, str | None]:
        code = self.answer.result_code if self.answer else None
        if code is None and self.query is not None:
            code = self.query.result_code
        updated_event = replace(
            event,
            status=EVENT_RECONCILIATION_REQUIRED_STATUS,
            sifen_response_raw=(
                self.answer.response_raw if self.answer else event.sifen_response_raw
            ),
            sifen_result_code=code,
            sifen_result_message=self.message,
            updated_at=_now(),
        )
        updated_job = replace(
            job,
            status="failed",
            error_snapshot={
                "category": "reconciliation_required",
                "code": code,
                "message": self.message,
            },
            updated_at=_now(),
        )
        return updated_event, updated_job, None


@dataclass(frozen=True, slots=True)
class EventReconciliationUnavailable:
    """The CDC could not be queried; nothing more was sent, it is tried later.

    ``answer`` is a suspicious rejection still waiting for that query.
    """

    message: str
    query: DocumentQueryOutcome | None = None
    answer: EventSubmissionOutcome | None = None

    def apply(self, event: Event, job: Job) -> tuple[Event, Job, str | None]:
        updated = replace(
            event,
            status="retry_pending",
            sifen_result_message=self.message,
            updated_at=_now(),
        )
        if self.answer is not None:
            updated = replace(
                updated,
                sifen_response_raw=self.answer.response_raw,
                sifen_result_code=self.answer.result_code,
            )
        return (
            updated,
            _retry(job, category="reconciliation_unavailable", message=self.message),
            None,
        )


@dataclass(frozen=True, slots=True)
class EventRequestNotSent:
    """The request provably never reached SIFEN.

    It settles nothing about an earlier attempt: after an uncertain one the
    event stays ``retry_pending``, so the next attempt is still reconciled
    (a 4066 is not believed, a cancellation or nominacion is read back from
    ``xContEv`` first) and running out of attempts leaves it for an operator.
    """

    message: str
    after_uncertain_attempt: bool = False

    def apply(self, event: Event, job: Job) -> tuple[Event, Job, str | None]:
        return (
            replace(
                event,
                status="retry_pending" if self.after_uncertain_attempt else "queued",
                sifen_result_message=self.message,
                updated_at=_now(),
            ),
            _retry(job, category="transport_not_sent", message=self.message),
            None,
        )


@dataclass(frozen=True, slots=True)
class EventOutcomeUnknown:
    """The request may have reached SIFEN, but no readable answer came back."""

    message: str

    def apply(self, event: Event, job: Job) -> tuple[Event, Job, str | None]:
        return (
            replace(
                event,
                status="retry_pending",
                sifen_result_message=self.message,
                updated_at=_now(),
            ),
            _retry(job, category="transport", message=self.message),
            None,
        )


@dataclass(frozen=True, slots=True)
class EventPreparationRefused:
    """The event could not be wrapped or verified; nothing was sent."""

    message: str

    def apply(self, event: Event, job: Job) -> tuple[Event, Job, str | None]:
        return (
            replace(
                event,
                status="failed",
                sifen_result_message=self.message,
                updated_at=_now(),
            ),
            replace(
                job,
                status="failed",
                error_snapshot={
                    "category": "fiscal_validation",
                    "message": self.message,
                },
                updated_at=_now(),
            ),
            None,
        )


@dataclass(frozen=True, slots=True)
class EventEnvironmentRefused:
    """The SIFEN environment of the attempt was refused; nothing was sent.

    The environment was unknown, outside what the installation allows, did
    not agree with the event's record or did not resolve to its official
    host (ADR-0006). The refusal is final and never leads to a resend: an
    event that SIFEN may already hold is left for an operator
    (``reconciliation_required``), any other fails.
    """

    code: str
    details: dict | None = None
    may_be_registered: bool = False
    answer: EventSubmissionOutcome | None = None

    @classmethod
    def from_error(
        cls,
        error: TaxEnvironmentError,
        *,
        may_be_registered: bool,
        answer: EventSubmissionOutcome | None = None,
    ) -> EventEnvironmentRefused:
        return cls(
            code=error.code,
            details=error.details,
            may_be_registered=may_be_registered,
            answer=answer,
        )

    def apply(self, event: Event, job: Job) -> tuple[Event, Job, str | None]:
        updated_event = replace(
            event,
            status=(
                EVENT_RECONCILIATION_REQUIRED_STATUS
                if self.may_be_registered
                else "failed"
            ),
            sifen_result_message=_ENVIRONMENT_REFUSED_MESSAGE,
            updated_at=_now(),
        )
        if self.answer is not None:
            updated_event = replace(
                updated_event,
                sifen_response_raw=self.answer.response_raw,
                sifen_result_code=self.answer.result_code,
            )
        updated_job = replace(
            job,
            status="failed",
            error_snapshot={
                "category": "environment_refused",
                "code": self.code,
                "message": _ENVIRONMENT_REFUSED_MESSAGE,
                "details": self.details,
            },
            updated_at=_now(),
        )
        return updated_event, updated_job, None


def run_event_attempt(
    gateway: EventSubmissionGateway,
    query_gateway: SifenQueryGateway | None,
    attempt: EventAttempt,
) -> EventAttemptResult:
    """Run the SIFEN step of one attempt; every failure becomes a result.

    A cancellation (DECISIONES F70) or a nominacion (F73) is reconciled
    through its CDC before a resend that follows an uncertain attempt and
    before a suspicious rejection is believed.
    """

    reconciled = _reconciled_event(attempt)
    if reconciled is not None and attempt.after_uncertain_attempt:
        settled = _registered_event(query_gateway, attempt, reconciled, answer=None)
        if settled is not None:
            return settled

    result = send_event_attempt(gateway, attempt)
    if not isinstance(result, EventAnswered) or result.outcome.status != "rejected":
        return result
    code = result.outcome.result_code
    if reconciled is not None and code in reconciled.suspect_codes:
        settled = _registered_event(
            query_gateway, attempt, reconciled, answer=result.outcome
        )
        return settled if settled is not None else result
    if (
        attempt.event_type == INUTILIZATION_EVENT_TYPE
        and attempt.after_uncertain_attempt
        and code == INUTILIZATION_OVERLAP_CODE
    ):
        return EventUnresolved(
            message=(
                "SIFEN answered 4066 after an uncertain attempt: the range may "
                "be inutilized by that attempt or overlap another one; no "
                "service tells which (NO DETERMINADO)"
            ),
            answer=result.outcome,
        )
    return result


def send_event_attempt(
    gateway: EventSubmissionGateway,
    attempt: EventAttempt,
) -> EventAttemptResult:
    """Send the stored request; every failure becomes a result, none escapes."""

    try:
        _require_signed_document(attempt)
        outcome = gateway.submit_prepared(
            request_xml=attempt.request_xml,
            emitter=attempt.emitter,
            certificate_bytes=attempt.certificate_bytes,
            certificate_password=attempt.certificate_password,
        )
    except TaxEnvironmentError as exc:
        # Raised before the request left: final, never a resend (ADR-0006).
        _log_environment_refused(attempt, exc)
        return EventEnvironmentRefused.from_error(
            exc, may_be_registered=attempt.after_uncertain_attempt
        )
    except Exception as exc:  # every failure is recorded by the second transaction
        message = describe_submission_failure(exc)
        never_left = request_never_left(exc)
        logger.warning(
            "events.request_not_sent" if never_left else "events.outcome_unknown",
            extra={
                "job_id": attempt.job_id,
                "event_id": attempt.event_id,
                "attempt": attempt.attempt_number,
                "error_type": type(exc).__name__,
            },
            exc_info=not isinstance(exc, SifenError),
        )
        if never_left:
            return EventRequestNotSent(message, attempt.after_uncertain_attempt)
        return EventOutcomeUnknown(message)
    return EventAnswered(outcome)


def _registered_event(
    query_gateway: SifenQueryGateway | None,
    attempt: EventAttempt,
    reconciled: _ReconciledEvent,
    *,
    answer: EventSubmissionOutcome | None,
) -> EventAttemptResult | None:
    """Query the CDC and settle the event, if its answer allows.

    Returns ``None`` when the stored event may be sent (``answer is None``)
    or the rejection ``answer`` believed: SIFEN holds the DTE and
    ``xContEv`` shows no such event. A rejection is never believed when that
    cannot be read, nor when it is the duplicate answer (4003 for a
    cancellation, 4453 for a nominacion; DECISIONES F00, F70, F73).
    """

    label = reconciled.label
    if query_gateway is None:
        return EventUnresolved(
            message=f"no CDC query available to confirm the {label}",
            answer=answer,
        )
    cdc = attempt.document_cdc or ""
    try:
        _require_signed_document(attempt)
        query = query_gateway.query_document(
            emitter=attempt.emitter,
            certificate_bytes=attempt.certificate_bytes,
            certificate_password=attempt.certificate_password,
            cdc=cdc,
        )
    except TaxEnvironmentError as exc:
        _log_environment_refused(attempt, exc)
        return EventEnvironmentRefused.from_error(
            exc, may_be_registered=True, answer=answer
        )
    except Exception as exc:  # recorded by the second transaction
        logger.warning(
            "events.reconciliation_unavailable",
            extra={
                "job_id": attempt.job_id,
                "event_id": attempt.event_id,
                "attempt": attempt.attempt_number,
                "error_type": type(exc).__name__,
            },
            exc_info=not isinstance(exc, SifenError),
        )
        return EventReconciliationUnavailable(
            describe_submission_failure(exc), answer=answer
        )

    if query.status == QUERY_FOUND:
        if query.container is None:
            if answer is None:
                # xContenDE could not be read (its form is NO DETERMINADO).
                # The same signed event travels again: 0600 settles it, and
                # the answer a registered one gets (the duplicate code, or
                # another of its group) comes back here and is never believed.
                return None
            return EventUnresolved(
                message=(
                    f"SIFEN answered {answer.result_code} and the CDC is a DTE, "
                    "but xContenDE could not be read (its form is NO "
                    f"DETERMINADO): the {label} may already be registered"
                ),
                query=query,
                answer=answer,
            )
        registered = query.container.event_for(reconciled.kind, cdc)
        if registered is not None:
            return EventFoundRegistered(
                query=query,
                protocol=registered.protocol,
                answer=answer,
            )
        if answer is not None and answer.result_code == reconciled.duplicate_code:
            # SIFEN says the DTE already holds this event although xContEv
            # does not show it.
            return EventUnresolved(
                message=reconciled.duplicate_message,
                query=query,
                answer=answer,
            )
        return None
    if query.status == QUERY_NOT_FOUND_OR_NOT_APPROVED:
        # Whether a cancelled DTE answers 0420 or 0422 is NO DETERMINADO.
        return EventUnresolved(
            message=reconciled.not_found_message,
            query=query,
            answer=answer,
        )
    return EventReconciliationUnavailable(
        message=f"the CDC query answered {query.result_code}; it is tried again",
        query=query,
        answer=answer,
    )


def _require_signed_document(attempt: EventAttempt) -> None:
    """Refuse an event on a document signed for another environment.

    A cancellation or nomination acts on the CDC of a signed DE: before any
    call made for it, the QR of that DE must belong to the environment the
    call reaches, the emitter's. A document without signed XML is refused
    too (ADR-0006).

    Raises:
        TaxEnvironmentError: ``sifen.environment_qr_mismatch`` or
            ``sifen.environment_unknown``.
    """

    if not attempt.document_cdc:
        return
    sifen_route(attempt.emitter.tax_environment).require_signed_for_this_environment(
        attempt.document_signed_xml
    )


def _log_environment_refused(
    attempt: EventAttempt, error: TaxEnvironmentError
) -> None:
    logger.error(
        "events.environment_refused",
        extra={
            "job_id": attempt.job_id,
            "event_id": attempt.event_id,
            "attempt": attempt.attempt_number,
            "code": error.code,
            "details": error.details,
        },
    )


def _retry(job: Job, *, category: str, message: str) -> Job:
    return replace(
        job,
        status="retry_scheduled",
        error_snapshot={"category": category, "message": message},
        updated_at=_now(),
    )


def _now() -> datetime:
    return datetime.now(timezone.utc)
