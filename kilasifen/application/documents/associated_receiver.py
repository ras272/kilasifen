"""Receiver of a credit or debit note on an innominado invoice (DECISIONES F73).

A note cannot be innominado (1331, NT 23) and has to name the receiver of the
invoice it adjusts (2441, NT 10), or the receiver named by the invoice's
nominacion event (2442, NT 15). So a note on an invoice issued to an
innominado can only exist once that invoice was nominated, and it names the
nominated receiver.

Only an invoice of the same emitter, found by its CDC and issued through the
typed API, is checked here: anything else is left to SIFEN. Whether the note
names the receiver of a nominal invoice (2441) is not checked locally.
"""

from __future__ import annotations

from kilasifen.application.events.nominations import NominationLookup
from kilasifen.domain.common.errors import ConflictError, UnprocessableEntityError
from kilasifen.domain.documents.models import Document
from kilasifen.domain.documents.receiver import (
    ReceiverIdentity,
    ReceiverRuleError,
    resolve_receiver,
)
from kilasifen.domain.events.nomination import identity_payload, nominated_identity
from kilasifen.engine.sdk.catalogos import descripcion_departamento, descripcion_pais
from kilasifen.engine.sdk.fiscal import calculate_mod11_dv

#: C002 of the notes whose receiver must match their invoice's.
_NOTE_TYPES = {"nota_credito": 5, "nota_debito": 6}
_ELECTRONIC_TYPES = {"1", "electronico"}


def require_note_receiver(
    *,
    document_type: str,
    typed_payload: dict,
    invoice: Document | None,
    nominations: NominationLookup,
) -> None:
    """Refuse a note that SIFEN would reject for its invoice's receiver."""

    note_type = _NOTE_TYPES.get(document_type)
    if note_type is None or invoice is None or invoice.document_type != "factura":
        return
    invoice_receiver = _identity(_cliente(invoice.payload_snapshot), document_type=1)
    if invoice_receiver is None or not invoice_receiver.is_innominado:
        return
    nomination = nominations.for_document(invoice.id)
    if nomination is None or nomination.status != "approved":
        raise ConflictError(
            "documents.documento_asociado.nomination_required",
            details={
                "document_id": invoice.id,
                "cdc": invoice.cdc,
                "nomination_event_id": nomination.id if nomination else None,
                "nomination_status": nomination.status if nomination else None,
            },
        )
    expected = nominated_identity(nomination)
    note_receiver = _identity(typed_payload.get("cliente"), document_type=note_type)
    if expected is None or note_receiver is None:
        return
    if not note_receiver.same_as(expected):
        raise UnprocessableEntityError(
            "documents.documento_asociado.receptor_not_nominated",
            details={
                "nomination_event_id": nomination.id,
                "expected": identity_payload(expected),
            },
        )


def associated_invoice_cdc(typed_payload: dict) -> str | None:
    """CDC of the electronic invoice a note is associated with, if any."""

    associated = typed_payload.get("documento_asociado")
    if not isinstance(associated, dict):
        return None
    if str(associated.get("tipo", 1)).strip().lower() not in _ELECTRONIC_TYPES:
        return None
    cdc = associated.get("cdc")
    return str(cdc) if cdc else None


def _cliente(payload_snapshot: dict | None) -> dict | None:
    typed_contract = (payload_snapshot or {}).get("typed_contract") or {}
    cliente = (typed_contract.get("payload") or {}).get("cliente")
    return cliente if isinstance(cliente, dict) else None


def _identity(cliente: dict | None, *, document_type: int) -> ReceiverIdentity | None:
    if not isinstance(cliente, dict):
        return None
    try:
        return resolve_receiver(
            cliente,
            document_type=document_type,
            country_description=descripcion_pais,
            department_description=descripcion_departamento,
            mod11_dv=calculate_mod11_dv,
        ).identity()
    except ReceiverRuleError:
        return None
