"""Read the nominacion of an invoice (NT 14) without the event machinery."""

from __future__ import annotations

from kilasifen.domain.events.models import Event
from kilasifen.domain.events.nomination import (
    NOMINATION_EVENT_TYPE,
    current_nomination,
)
from kilasifen.repositories.events import EventRepository


class NominationLookup:
    """The nominacion of a document: the approved one, else the newest."""

    def __init__(self, event_repository: EventRepository):
        self.event_repository = event_repository

    def for_document(self, document_id: str) -> Event | None:
        return current_nomination(
            self.event_repository.list_for_document(
                document_id=document_id, event_type=NOMINATION_EVENT_TYPE
            )
        )
