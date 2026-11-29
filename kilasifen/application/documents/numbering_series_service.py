"""Numbering series: read them and declare the last number another system used.

An emitter that migrates from another electronic invoicing system keeps its
series: before KilaSifen numbers the first document of a series, the
integrator declares the last number the other system issued, and the next
document continues from it. Once KilaSifen holds a numbered document of the
series the declaration is closed for good, so nobody can move a numbering
that SIFEN already saw. Until then a mistyped value can be corrected (up or
down): nothing was issued with it yet, and every change is audited.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import uuid4

from kilasifen.application.emitters.guards import require_active_emitter
from kilasifen.domain.common.errors import (
    ConflictError,
    NotFoundError,
    UnprocessableEntityError,
)
from kilasifen.domain.documents.numbering import (
    MAX_DECLARABLE_LAST_NUMBER,
    NUMBERED_DOCUMENT_TYPES,
    DocumentNumberingSequence,
    NumberingAdjustment,
    NumberingSeries,
)
from kilasifen.domain.emitters.environments import (
    allowed_tax_environments,
    require_allowed_tax_environment,
)
from kilasifen.repositories.document_numbering_sequences import (
    DocumentNumberingSequenceRepository,
)
from kilasifen.repositories.emitters import EmitterRepository

logger = logging.getLogger(__name__)


class NumberingSeriesService:
    """Use cases for reading and declaring numbering series."""

    def __init__(
        self,
        sequence_repository: DocumentNumberingSequenceRepository,
        emitter_repository: EmitterRepository,
        deployment_tax_environment: str = "test",
    ):
        """``deployment_tax_environment`` is ``KILA_SIFEN_SIFEN_ENVIRONMENT``.

        A numbering declaration is refused for an emitter whose environment
        the installation does not reach (ADR-0006).
        """

        self.sequence_repository = sequence_repository
        self.emitter_repository = emitter_repository
        self.allowed_tax_environments = allowed_tax_environments(
            deployment_tax_environment
        )

    def list_series(self, emitter_id: str) -> list[NumberingSeries]:
        """Every series the emitter has, in a stable order."""

        self._require_emitter(emitter_id)
        return [
            self._describe(sequence)
            for sequence in self.sequence_repository.list_for_emitter(emitter_id)
        ]

    def get_series(
        self,
        *,
        emitter_id: str,
        document_type: str,
        establishment: str,
        point: str,
    ) -> NumberingSeries:
        """One series, also before it exists (it then starts at the first number)."""

        _validate_series(document_type, establishment, point)
        self._require_emitter(emitter_id)
        sequence = self.sequence_repository.get_current(
            emitter_id=emitter_id,
            establishment=establishment,
            point=point,
            document_type=document_type,
        )
        if sequence is not None:
            return self._describe(sequence)
        key = {
            "emitter_id": emitter_id,
            "establishment": establishment,
            "point": point,
            "document_type": document_type,
        }
        return NumberingSeries(
            document_type=document_type,
            establishment=establishment,
            point=point,
            last_number=0,
            next_number=self.sequence_repository.next_number_after(
                **key, last_number=0
            ),
            in_use=self.sequence_repository.series_in_use(**key),
            updated_at=None,
        )

    def set_last_number(
        self,
        *,
        emitter_id: str,
        document_type: str,
        establishment: str,
        point: str,
        last_number: int,
        consumer_id: str | None,
        credential_id: str | None,
    ) -> NumberingSeries:
        """Declare the last number issued by the previous system for one series."""

        _validate_series(document_type, establishment, point)
        _validate_last_number(last_number)
        # Locks the emitter row: document creation takes the same lock first.
        require_active_emitter(self.emitter_repository, emitter_id)
        self._require_allowed_environment(emitter_id)
        key = {
            "emitter_id": emitter_id,
            "establishment": establishment,
            "point": point,
            "document_type": document_type,
        }
        sequence = self.sequence_repository.lock_for_adjustment(**key)
        if self.sequence_repository.series_in_use(**key):
            raise ConflictError(
                "numbering.series_in_use",
                details={"last_number": sequence.last_number},
            )

        if sequence.last_number == last_number:
            return self._describe(sequence, in_use=False)

        previous = sequence.last_number
        sequence = self.sequence_repository.set_last_number(sequence.id, last_number)
        self.sequence_repository.record_adjustment(
            NumberingAdjustment(
                id=str(uuid4()),
                emitter_id=emitter_id,
                establishment=establishment,
                point=point,
                document_type=document_type,
                previous_last_number=previous,
                new_last_number=last_number,
                consumer_id=consumer_id,
                credential_id=credential_id,
                created_at=datetime.now(timezone.utc),
            )
        )
        logger.info(
            "numbering.last_number_set",
            extra={
                "emitter_id": emitter_id,
                "document_type": document_type,
                "establishment": establishment,
                "point": point,
                "previous_last_number": previous,
                "new_last_number": last_number,
                "consumer_id": consumer_id,
            },
        )
        return self._describe(sequence, in_use=False)

    def _require_allowed_environment(self, emitter_id: str) -> None:
        emitter = self.emitter_repository.get_summary(emitter_id)
        if emitter is None:
            raise NotFoundError("emitters.not_found")
        require_allowed_tax_environment(
            emitter.tax_environment, self.allowed_tax_environments
        )

    def _require_emitter(self, emitter_id: str) -> None:
        if self.emitter_repository.get(emitter_id) is None:
            raise NotFoundError("emitters.not_found")

    def _describe(
        self, sequence: DocumentNumberingSequence, *, in_use: bool | None = None
    ) -> NumberingSeries:
        key = {
            "emitter_id": sequence.emitter_id,
            "establishment": sequence.establishment,
            "point": sequence.point,
            "document_type": sequence.document_type,
        }
        if in_use is None:
            in_use = self.sequence_repository.series_in_use(**key)
        return NumberingSeries(
            document_type=sequence.document_type,
            establishment=sequence.establishment,
            point=sequence.point,
            last_number=sequence.last_number,
            next_number=self.sequence_repository.next_number_after(
                **key, last_number=sequence.last_number
            ),
            in_use=in_use,
            updated_at=sequence.updated_at,
        )


def _validate_series(document_type: str, establishment: str, point: str) -> None:
    """Repeat the API checks here: the service may be called from elsewhere."""

    if document_type not in NUMBERED_DOCUMENT_TYPES:
        raise UnprocessableEntityError("numbering.unsupported_document_type")
    for field, value in (("establishment", establishment), ("point", point)):
        # 000 is not an establishment or a point of issue: SIFEN numbers from 001.
        # isascii(): str.isdigit() also accepts digits like "١٢٣".
        three_digits = len(value) == 3 and value.isascii() and value.isdigit()
        if not three_digits or value == "000":
            raise UnprocessableEntityError(f"numbering.invalid_{field}")


def _validate_last_number(last_number: int) -> None:
    # bool is an int in Python: True must not mean "last number 1".
    if (
        isinstance(last_number, bool)
        or not isinstance(last_number, int)
        or not 0 <= last_number <= MAX_DECLARABLE_LAST_NUMBER
    ):
        raise UnprocessableEntityError("numbering.invalid_last_number")
