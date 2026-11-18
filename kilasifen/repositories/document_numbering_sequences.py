"""Document numbering sequence repository interface."""

from abc import ABC, abstractmethod

from kilasifen.domain.documents.numbering import (
    DocumentNumberingSequence,
    NumberingAdjustment,
)


class DocumentNumberingSequenceRepository(ABC):
    """Persistence contract for document numbering sequences."""

    @abstractmethod
    def get_current(
        self,
        *,
        emitter_id: str,
        establishment: str,
        point: str,
        document_type: str,
    ) -> DocumentNumberingSequence | None:
        """Load current sequence state for one numbering tuple."""

    @abstractmethod
    def reserve_next_number(
        self,
        *,
        emitter_id: str,
        establishment: str,
        point: str,
        document_type: str,
    ) -> int:
        """Atomically reserve and return the next sequence number."""

    @abstractmethod
    def list_for_emitter(self, emitter_id: str) -> list[DocumentNumberingSequence]:
        """Return every sequence of one emitter."""

    @abstractmethod
    def lock_for_adjustment(
        self,
        *,
        emitter_id: str,
        establishment: str,
        point: str,
        document_type: str,
    ) -> DocumentNumberingSequence:
        """Create the sequence if missing and lock it until the transaction ends.

        The lock is the one ``reserve_next_number`` takes, so setting a last
        number and numbering a document never interleave.
        """

    @abstractmethod
    def series_in_use(
        self,
        *,
        emitter_id: str,
        establishment: str,
        point: str,
        document_type: str,
    ) -> bool:
        """Whether KilaSifen holds a numbered document of the series (any status)."""

    @abstractmethod
    def next_number_after(
        self,
        *,
        emitter_id: str,
        establishment: str,
        point: str,
        document_type: str,
        last_number: int,
    ) -> int:
        """The number the next reservation would return, without reserving it."""

    @abstractmethod
    def set_last_number(
        self, sequence_id: str, last_number: int
    ) -> DocumentNumberingSequence:
        """Overwrite the last number of a locked sequence."""

    @abstractmethod
    def record_adjustment(self, adjustment: NumberingAdjustment) -> None:
        """Append one audit record of a last number set by hand."""
