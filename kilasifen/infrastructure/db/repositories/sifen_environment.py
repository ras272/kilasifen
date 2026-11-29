"""The SIFEN environment a new document or event records (ADR-0006)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from kilasifen.domain.common.errors import NotFoundError
from kilasifen.domain.emitters.environments import require_recorded_environment
from kilasifen.infrastructure.db.models import EmitterModel


def environment_at_creation(
    session: Session,
    *,
    record: str,
    emitter_id: str,
    declared: str | None,
) -> str:
    """Environment a new ``record`` of ``emitter_id`` belongs to: its emitter's.

    A caller that does not declare it gets the emitter's, read in the same
    transaction as the insert; one that declares another is refused. So a
    document or event never disagrees with its emitter when it is created,
    and the column is never written again afterwards.

    Raises:
        NotFoundError: if the emitter does not exist.
        TaxEnvironmentError: if the emitter's environment is unknown or the
            declared one is not the emitter's.
    """

    emitter_environment = session.scalar(
        select(EmitterModel.tax_environment).where(EmitterModel.id == emitter_id)
    )
    if emitter_environment is None:
        raise NotFoundError("emitters.not_found")
    return require_recorded_environment(
        record=record,
        recorded=declared or emitter_environment,
        emitter=emitter_environment,
    )
