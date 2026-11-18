"""Pydantic schemas for numbering series APIs."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from kilasifen.api.schemas.common import SuccessEnvelope
from kilasifen.domain.documents.numbering import MAX_DECLARABLE_LAST_NUMBER

NumberedDocumentType = Literal["factura", "nota_credito", "nota_debito"]


class LastNumberRequest(BaseModel):
    """Número más alto que usó el sistema anterior en esta serie."""

    model_config = ConfigDict(extra="forbid")

    last_number: StrictInt = Field(
        ge=0,
        le=MAX_DECLARABLE_LAST_NUMBER,
        description=(
            "Número más alto que **usó** el sistema anterior en esta serie, "
            "aprobado o no (sin establecimiento ni punto: `1542`, no "
            "`001-001-0001542`); los que no quedaron aprobados se inutilizan. "
            "El próximo documento sale con el siguiente. "
            "`0` vuelve la serie a empezar en 1. Hasta 9999998: con 9999999 la "
            "serie ya no tiene un número siguiente."
        ),
    )


class NumberingSeriesResponse(BaseModel):
    """Estado de una serie de numeración (tipo, establecimiento y punto)."""

    model_config = ConfigDict(from_attributes=True)

    document_type: NumberedDocumentType
    establishment: str
    point: str
    last_number: int = Field(
        description="Último número asignado o declarado; `0` si la serie no empezó."
    )
    next_number: int = Field(
        description=(
            "Número que va a recibir el próximo documento de la serie (saltea los "
            "rangos inutilizados aprobados)."
        )
    )
    in_use: bool = Field(
        description=(
            "`true` cuando KilaSifen ya numeró un documento de la serie, en "
            "cualquier estado: desde entonces el último número no se puede fijar."
        )
    )
    updated_at: datetime | None


class NumberingSeriesData(BaseModel):
    """Una serie de numeración."""

    series: NumberingSeriesResponse


class NumberingSeriesListData(BaseModel):
    """Series de numeración del emisor."""

    series: list[NumberingSeriesResponse]


class NumberingSeriesEnvelope(SuccessEnvelope[NumberingSeriesData]):
    """Respuesta con una serie de numeración."""


class NumberingSeriesListEnvelope(SuccessEnvelope[NumberingSeriesListData]):
    """Respuesta con las series de numeración del emisor."""
