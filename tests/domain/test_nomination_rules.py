"""Receiver of the nominacion event (NT 14, NT 27) and the stored nomination."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from kilasifen.domain.documents.receiver import ReceiverIdentity, ReceiverRuleError
from kilasifen.domain.events.models import Event
from kilasifen.domain.events.nomination import (
    NOMINATION_EVENT_TYPE,
    current_nomination,
    identity_payload,
    nominated_identity,
    resolve_nomination_receiver,
)
from kilasifen.engine.sdk.catalogos import descripcion_departamento, descripcion_pais
from kilasifen.engine.sdk.fiscal import calculate_mod11_dv
from kilasifen.testing.typed_documents import (
    FICTIONAL_EMITTER_DV,
    FICTIONAL_EMITTER_RUC,
)

TAXPAYER = {
    "naturaleza": 1,
    "tipo_operacion": 1,
    "tipo_contribuyente": 2,
    "ruc": f"{FICTIONAL_EMITTER_RUC}-{FICTIONAL_EMITTER_DV}",
    "razon_social": "CLIENTE FICTICIO SA",
}
PERSON = {
    "naturaleza": 2,
    "tipo_operacion": 2,
    "tipo_documento_identidad": 1,
    "numero_documento_identidad": "1234567",
    "razon_social": "PERSONA FICTICIA",
}


def _resolve(receptor: dict):
    return resolve_nomination_receiver(
        receptor,
        country_description=descripcion_pais,
        department_description=descripcion_departamento,
        mod11_dv=calculate_mod11_dv,
    )


def test_a_taxpayer_is_nominated_as_b2b() -> None:
    receiver = _resolve(TAXPAYER)

    assert (receiver.nature, receiver.operation_type) == (1, 1)
    assert (receiver.ruc, receiver.dv) == (FICTIONAL_EMITTER_RUC, FICTIONAL_EMITTER_DV)


@pytest.mark.parametrize(
    "document",
    [
        {"tipo_documento_identidad": 1, "numero_documento_identidad": "1234567"},
        {"tipo_documento_identidad": 6, "numero_documento_identidad": "TD-998877"},
        {
            "tipo_documento_identidad": 9,
            "descripcion_tipo_documento": "Constancia de residencia",
            "numero_documento_identidad": "CR-55",
        },
    ],
    ids=["cedula", "tarjeta-diplomatica", "otro"],
)
def test_a_person_is_nominated_with_an_identity_document(document: dict) -> None:
    receiver = _resolve({**PERSON, **document})

    assert receiver.nature == 2
    assert receiver.id_type == document["tipo_documento_identidad"]


def test_an_innominado_cannot_be_nominated() -> None:
    # NT 27: GENFE010 no longer accepts 5.
    receptor = {"naturaleza": 2, "tipo_operacion": 2, "tipo_documento_identidad": 5}

    with pytest.raises(ReceiverRuleError) as error:
        _resolve(receptor)

    assert error.value.code == "events.nominate.receptor.innominado_not_allowed"


@pytest.mark.parametrize(
    "receptor",
    [
        {**TAXPAYER, "tipo_operacion": 3},  # B2G: not in tiTiOpeEv
        {**TAXPAYER, "tipo_operacion": 2},  # 4475: a taxpayer goes with B2B
    ],
    ids=["b2g", "taxpayer-b2c"],
)
def test_the_operation_follows_the_nature_of_the_receiver(receptor: dict) -> None:
    with pytest.raises(ReceiverRuleError) as error:
        _resolve(receptor)

    assert error.value.code == "events.nominate.receptor.tipo_operacion_not_allowed"


def test_a_non_taxpayer_cannot_be_b2b() -> None:
    with pytest.raises(ReceiverRuleError) as error:
        _resolve({**PERSON, "tipo_operacion": 1})

    assert error.value.code == "documents.cliente.tipo_operacion_not_allowed"


def _event(status: str, *, minutes: int, identity: ReceiverIdentity | None = None):
    created = datetime(2026, 10, 14, 10, 0, tzinfo=timezone.utc) + timedelta(
        minutes=minutes
    )
    payload = {"receptor_identity": identity_payload(identity)} if identity else {}
    return Event(
        id=f"event-{status}-{minutes}",
        emitter_id="emitter-1",
        document_id="doc-1",
        event_type=NOMINATION_EVENT_TYPE,
        input_payload={"typed_contract": {"payload": payload}},
        generated_xml=None,
        signed_xml=None,
        sifen_request_xml=None,
        sifen_response_raw=None,
        status=status,
        sifen_result_code=None,
        sifen_result_message=None,
        created_at=created,
        updated_at=created,
    )


def test_the_approved_nomination_wins_over_newer_ones() -> None:
    rejected_newer = _event("rejected", minutes=10)
    approved = _event("approved", minutes=5)

    assert current_nomination([rejected_newer, approved]) is approved
    assert current_nomination([rejected_newer]) is rejected_newer
    assert current_nomination([]) is None


def test_the_nominated_identity_is_read_back_from_the_event() -> None:
    identity = _resolve(TAXPAYER).identity()

    stored = nominated_identity(_event("approved", minutes=0, identity=identity))

    assert stored == identity
    assert nominated_identity(_event("approved", minutes=0)) is None


def test_identities_match_by_ruc_or_by_document() -> None:
    taxpayer = ReceiverIdentity(nature=1, ruc="44444401", dv="7")
    person = ReceiverIdentity(nature=2, id_type=1, id_number="1234567")

    assert taxpayer.same_as(ReceiverIdentity(nature=1, ruc=" 44444401", dv="7"))
    assert not taxpayer.same_as(ReceiverIdentity(nature=1, ruc="44444402", dv="5"))
    assert person.same_as(ReceiverIdentity(nature=2, id_type=1, id_number="1234567"))
    other_document = ReceiverIdentity(nature=2, id_type=2, id_number="1234567")
    assert not person.same_as(other_document)
    assert not taxpayer.same_as(person)
