"""Receiver of the nominacion event of an electronic invoice (rGEveNom).

An invoice issued to an innominado receiver (D208=5) can name its receiver
afterwards with this event (NT 14, GENFE001-027): a credit or debit note
cannot be innominado (1331, NT 23) and has to name the receiver of its
invoice (2441, NT 10), which for a nominated invoice is the nominated one
(2442, NT 15).

The event carries the same receiver fields as ``gDatRec``, in the same order
and under the same rules (GENFE004-026 against D201-D217), so it is resolved
with :func:`kilasifen.domain.documents.receiver.resolve_receiver`. On top of
them:

- NT 27 (09/03/2026): ``iTipIDRec`` no longer accepts 5 = innominado
  (1, 2, 3, 4, 6 or 9).
- XSD ``tiTiOpeEv`` and GENFE027: the operation is B2B, B2C or B2F, never
  B2G.
- 4475: a taxpayer receiver goes with B2B; B2C and B2F with a non-taxpayer.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from kilasifen.domain.documents.receiver import (
    INNOMINADO,
    Receiver,
    ReceiverIdentity,
    ReceiverRuleError,
    resolve_receiver,
)
from kilasifen.domain.events.models import Event

#: ``Event.event_type`` of a nominacion.
NOMINATION_EVENT_TYPE = "nominate_document"

#: GENFE027 (NT 14) and XSD ``tiTiOpeEv``: B2B, B2C and B2F.
NOMINATION_OPERATION_TYPES = frozenset({1, 2, 4})
#: C002 of the only document that can be nominated (4454): a factura.
NOMINABLE_DOCUMENT_TYPE = 1


def resolve_nomination_receiver(
    receptor: dict,
    *,
    country_description: Callable[[str], str | None],
    department_description: Callable[[int], str | None],
    mod11_dv: Callable[[str], int],
) -> Receiver:
    """Validate the nominated receiver and return it as ``gDatRec`` data."""

    if _requested_id_type(receptor) == INNOMINADO:
        raise ReceiverRuleError("events.nominate.receptor.innominado_not_allowed")
    receiver = resolve_receiver(
        receptor,
        document_type=NOMINABLE_DOCUMENT_TYPE,
        country_description=country_description,
        department_description=department_description,
        mod11_dv=mod11_dv,
    )
    if receiver.operation_type not in NOMINATION_OPERATION_TYPES:
        raise ReceiverRuleError("events.nominate.receptor.tipo_operacion_not_allowed")
    if receiver.nature == 1 and receiver.operation_type != 1:
        raise ReceiverRuleError("events.nominate.receptor.tipo_operacion_not_allowed")
    if receiver.is_innominado:
        raise ReceiverRuleError("events.nominate.receptor.innominado_not_allowed")
    return receiver


def current_nomination(events: Sequence[Event]) -> Event | None:
    """The approved nominacion of an invoice, else its newest one.

    ``events`` are the nominacion events of one invoice, newest first.
    """

    for event in events:
        if event.status == "approved":
            return event
    return events[0] if events else None


def identity_payload(identity: ReceiverIdentity) -> dict:
    """``identity`` as stored with the event, for later notes (2442)."""

    return {
        "nature": identity.nature,
        "ruc": identity.ruc,
        "dv": identity.dv,
        "id_type": identity.id_type,
        "id_number": identity.id_number,
    }


def nominated_identity(event: Event) -> ReceiverIdentity | None:
    """Receiver named by a nominacion event, as stored at its creation."""

    typed_contract = (event.input_payload or {}).get("typed_contract") or {}
    stored = (typed_contract.get("payload") or {}).get("receptor_identity")
    if not isinstance(stored, dict):
        return None
    return ReceiverIdentity(
        nature=stored.get("nature"),
        ruc=stored.get("ruc"),
        dv=stored.get("dv"),
        id_type=stored.get("id_type"),
        id_number=stored.get("id_number"),
    )


def _requested_id_type(receptor: dict) -> int | None:
    value = receptor.get("tipo_documento_identidad")
    if value is None:
        value = receptor.get("iTipIDRec")
    try:
        return int(str(value).strip()) if value is not None else None
    except ValueError:
        return None
