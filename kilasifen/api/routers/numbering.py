"""Numbering series API routes."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request

from kilasifen.api.deps import (
    get_numbering_series_service,
    require_emitter_read,
    require_fiscal_write,
)
from kilasifen.api.schemas.numbering import (
    LastNumberRequest,
    NumberedDocumentType,
    NumberingSeriesData,
    NumberingSeriesEnvelope,
    NumberingSeriesListData,
    NumberingSeriesListEnvelope,
    NumberingSeriesResponse,
)
from kilasifen.application.documents.numbering_series_service import (
    NumberingSeriesService,
)
from kilasifen.domain.documents.numbering import NumberingSeries
from kilasifen.security import ApiKeyPrincipal

router = APIRouter(tags=["numbering"])

# [0-9], not \d: the API regex engine also accepts other scripts' digits.
ThreeDigits = Annotated[str, Path(pattern=r"^[0-9]{3}$", examples=["001"])]

_SERIES_PATH = (
    "/emitters/{emitter_id}/numbering/{document_type}/{establishment}/{point}"
)


@router.get(
    "/emitters/{emitter_id}/numbering",
    response_model=NumberingSeriesListEnvelope,
)
def list_numbering_series(
    emitter_id: str,
    request: Request,
    _principal=Depends(require_emitter_read),
    service: NumberingSeriesService = Depends(get_numbering_series_service),
) -> NumberingSeriesListEnvelope:
    """Series que el emisor ya usó o declaró, con su próximo número."""

    series = service.list_series(emitter_id)
    return NumberingSeriesListEnvelope(
        data=NumberingSeriesListData(series=[_response(item) for item in series]),
        correlation_id=request.state.correlation_id,
    )


@router.get(_SERIES_PATH, response_model=NumberingSeriesEnvelope)
def get_numbering_series(
    emitter_id: str,
    document_type: NumberedDocumentType,
    establishment: ThreeDigits,
    point: ThreeDigits,
    request: Request,
    _principal=Depends(require_emitter_read),
    service: NumberingSeriesService = Depends(get_numbering_series_service),
) -> NumberingSeriesEnvelope:
    """Una serie; si todavía no existe, empieza en 1 (o después de lo inutilizado)."""

    series = service.get_series(
        emitter_id=emitter_id,
        document_type=document_type,
        establishment=establishment,
        point=point,
    )
    return _envelope(request, series)


@router.put(_SERIES_PATH, response_model=NumberingSeriesEnvelope)
def set_last_used_number(
    emitter_id: str,
    document_type: NumberedDocumentType,
    establishment: ThreeDigits,
    point: ThreeDigits,
    payload: LastNumberRequest,
    request: Request,
    principal: ApiKeyPrincipal = Depends(require_fiscal_write),
    service: NumberingSeriesService = Depends(get_numbering_series_service),
) -> NumberingSeriesEnvelope:
    """Declara el último número que emitió otro sistema en la serie.

    Para un emisor que migra de otro sistema y sigue con la misma serie: el
    próximo documento sale con `last_number + 1`. Se puede corregir (en
    cualquier sentido) mientras KilaSifen no haya numerado ningún documento de
    la serie; después responde `409 numbering.series_in_use`. Repetir el mismo
    valor no cambia nada. Cada cambio queda auditado con la credencial que lo
    hizo. Los documentos del endpoint raw (sólo plataforma) no cierran la
    serie: traen su número dentro del XML y KilaSifen no lo registra.
    """

    series = service.set_last_number(
        emitter_id=emitter_id,
        document_type=document_type,
        establishment=establishment,
        point=point,
        last_number=payload.last_number,
        consumer_id=principal.consumer_id,
        credential_id=principal.key_id,
    )
    return _envelope(request, series)


def _response(series: NumberingSeries) -> NumberingSeriesResponse:
    return NumberingSeriesResponse.model_validate(series)


def _envelope(request: Request, series: NumberingSeries) -> NumberingSeriesEnvelope:
    return NumberingSeriesEnvelope(
        data=NumberingSeriesData(series=_response(series)),
        correlation_id=request.state.correlation_id,
    )
