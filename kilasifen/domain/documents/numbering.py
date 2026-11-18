"""Document numbering domain models."""

from dataclasses import dataclass
from datetime import datetime

#: dNumDoc has seven digits (MT v150): 9 999 999 is the last valid number.
MAX_DOCUMENT_NUMBER = 9_999_999

#: The highest last number that still leaves a valid next number.
MAX_DECLARABLE_LAST_NUMBER = MAX_DOCUMENT_NUMBER - 1

#: Document types whose number KilaSifen assigns (the typed API).
NUMBERED_DOCUMENT_TYPES = ("factura", "nota_credito", "nota_debito")


@dataclass(slots=True)
class DocumentNumberingSequence:
    """Persistent sequence state for one numbering tuple."""

    id: str
    emitter_id: str
    establishment: str
    point: str
    document_type: str
    last_number: int
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class NumberingSeries:
    """What a caller sees of one series: where it stands and what comes next.

    ``in_use`` is true once KilaSifen holds a numbered document of the series
    (any status): from then on its last number can no longer be set by hand.
    """

    document_type: str
    establishment: str
    point: str
    last_number: int
    next_number: int
    in_use: bool
    updated_at: datetime | None


@dataclass(frozen=True, slots=True)
class NumberingAdjustment:
    """Audit record of a last number set by hand (migration from another system)."""

    id: str
    emitter_id: str
    establishment: str
    point: str
    document_type: str
    previous_last_number: int
    new_last_number: int
    consumer_id: str | None
    credential_id: str | None
    created_at: datetime
