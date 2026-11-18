"""SQLAlchemy implementation of document numbering sequence repository."""

from uuid import uuid4

from sqlalchemy import exists, func, select, text
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from kilasifen.domain.common.errors import ServiceUnavailableError
from kilasifen.domain.documents.numbering import (
    DocumentNumberingSequence,
    NumberingAdjustment,
)
from kilasifen.infrastructure.db.locks import backend_name, is_lock_timeout
from kilasifen.infrastructure.db.models import (
    DocumentModel,
    DocumentNumberingAdjustmentModel,
    DocumentNumberingSequenceModel,
    EventModel,
    InutilizedNumberRangeModel,
)
from kilasifen.repositories.document_numbering_sequences import (
    DocumentNumberingSequenceRepository,
)


class SqlAlchemyDocumentNumberingSequenceRepository(DocumentNumberingSequenceRepository):
    """Persist document numbering sequences with SQLAlchemy."""

    def __init__(self, session: Session):
        self.session = session

    def get_current(
        self,
        *,
        emitter_id: str,
        establishment: str,
        point: str,
        document_type: str,
    ) -> DocumentNumberingSequence | None:
        statement = select(DocumentNumberingSequenceModel).where(
            DocumentNumberingSequenceModel.emitter_id == emitter_id,
            DocumentNumberingSequenceModel.establishment == establishment,
            DocumentNumberingSequenceModel.point == point,
            DocumentNumberingSequenceModel.document_type == document_type,
        )
        model = self.session.scalar(statement)
        if model is None:
            return None
        return _to_domain(model)

    def reserve_next_number(
        self,
        *,
        emitter_id: str,
        establishment: str,
        point: str,
        document_type: str,
    ) -> int:
        model = self._lock_sequence(
            emitter_id=emitter_id,
            establishment=establishment,
            point=point,
            document_type=document_type,
        )
        model.last_number = self._first_free_number(
            emitter_id=emitter_id,
            establishment=establishment,
            point=point,
            document_type=document_type,
            candidate=int(model.last_number) + 1,
        )
        self.session.flush()
        return int(model.last_number)

    def list_for_emitter(self, emitter_id: str) -> list[DocumentNumberingSequence]:
        statement = (
            select(DocumentNumberingSequenceModel)
            .where(DocumentNumberingSequenceModel.emitter_id == emitter_id)
            .order_by(
                DocumentNumberingSequenceModel.document_type,
                DocumentNumberingSequenceModel.establishment,
                DocumentNumberingSequenceModel.point,
            )
        )
        return [_to_domain(model) for model in self.session.scalars(statement)]

    def lock_for_adjustment(
        self,
        *,
        emitter_id: str,
        establishment: str,
        point: str,
        document_type: str,
    ) -> DocumentNumberingSequence:
        model = self._lock_sequence(
            emitter_id=emitter_id,
            establishment=establishment,
            point=point,
            document_type=document_type,
        )
        return _to_domain(model)

    def series_in_use(
        self,
        *,
        emitter_id: str,
        establishment: str,
        point: str,
        document_type: str,
    ) -> bool:
        statement = select(
            exists().where(
                DocumentModel.emitter_id == emitter_id,
                DocumentModel.document_type == document_type,
                DocumentModel.establishment == establishment,
                DocumentModel.point == point,
                DocumentModel.document_number.is_not(None),
            )
        )
        return bool(self.session.scalar(statement))

    def next_number_after(
        self,
        *,
        emitter_id: str,
        establishment: str,
        point: str,
        document_type: str,
        last_number: int,
    ) -> int:
        return self._first_free_number(
            emitter_id=emitter_id,
            establishment=establishment,
            point=point,
            document_type=document_type,
            candidate=last_number + 1,
        )

    def set_last_number(
        self, sequence_id: str, last_number: int
    ) -> DocumentNumberingSequence:
        model = self.session.get(DocumentNumberingSequenceModel, sequence_id)
        if model is None:
            raise RuntimeError("Failed to load document numbering sequence.")
        model.last_number = last_number
        self.session.flush()
        self.session.refresh(model)
        return _to_domain(model)

    def record_adjustment(self, adjustment: NumberingAdjustment) -> None:
        self.session.add(
            DocumentNumberingAdjustmentModel(
                id=adjustment.id,
                emitter_id=adjustment.emitter_id,
                establishment=adjustment.establishment,
                point=adjustment.point,
                document_type=adjustment.document_type,
                previous_last_number=adjustment.previous_last_number,
                new_last_number=adjustment.new_last_number,
                consumer_id=adjustment.consumer_id,
                credential_id=adjustment.credential_id,
                created_at=adjustment.created_at,
            )
        )
        self.session.flush()

    def _lock_sequence(
        self,
        *,
        emitter_id: str,
        establishment: str,
        point: str,
        document_type: str,
    ) -> DocumentNumberingSequenceModel:
        """Create the sequence if missing and hold its row lock (PostgreSQL)."""

        backend = backend_name(self.session)
        try:
            self._ensure_row_exists(
                backend=backend,
                emitter_id=emitter_id,
                establishment=establishment,
                point=point,
                document_type=document_type,
            )

            statement = select(DocumentNumberingSequenceModel).where(
                DocumentNumberingSequenceModel.emitter_id == emitter_id,
                DocumentNumberingSequenceModel.establishment == establishment,
                DocumentNumberingSequenceModel.point == point,
                DocumentNumberingSequenceModel.document_type == document_type,
            )
            if backend == "postgresql":
                self.session.execute(text("SET LOCAL lock_timeout = '5s'"))
                statement = statement.with_for_update()

            model = self.session.scalar(statement)
        except OperationalError as exc:
            if is_lock_timeout(exc):
                raise ServiceUnavailableError("numbering.lock_timeout") from exc
            raise
        if model is None:
            raise RuntimeError("Failed to load document numbering sequence.")
        return model

    def _first_free_number(
        self,
        *,
        emitter_id: str,
        establishment: str,
        point: str,
        document_type: str,
        candidate: int,
    ) -> int:
        """Skip every approved inutilized range that covers ``candidate``."""

        while True:
            max_end = self._get_max_approved_inutilized_end_covering_number(
                emitter_id=emitter_id,
                document_type=document_type,
                establishment=establishment,
                point=point,
                number=candidate,
            )
            if max_end is None:
                return candidate
            candidate = max_end + 1

    def _ensure_row_exists(
        self,
        *,
        backend: str,
        emitter_id: str,
        establishment: str,
        point: str,
        document_type: str,
    ) -> None:
        values = {
            "id": str(uuid4()),
            "emitter_id": emitter_id,
            "establishment": establishment,
            "point": point,
            "document_type": document_type,
            "last_number": 0,
        }
        if backend == "postgresql":
            statement = postgresql_insert(DocumentNumberingSequenceModel).values(**values)
            statement = statement.on_conflict_do_nothing(
                index_elements=[
                    "emitter_id",
                    "establishment",
                    "point",
                    "document_type",
                ]
            )
            self.session.execute(statement)
            self.session.flush()
            return

        if backend == "sqlite":
            statement = sqlite_insert(DocumentNumberingSequenceModel).values(**values)
            statement = statement.on_conflict_do_nothing(
                index_elements=[
                    "emitter_id",
                    "establishment",
                    "point",
                    "document_type",
                ]
            )
            self.session.execute(statement)
            self.session.flush()
            return

        # Fallback path for any other SQLAlchemy backend.
        existing = self.session.scalar(
            select(DocumentNumberingSequenceModel.id).where(
                DocumentNumberingSequenceModel.emitter_id == emitter_id,
                DocumentNumberingSequenceModel.establishment == establishment,
                DocumentNumberingSequenceModel.point == point,
                DocumentNumberingSequenceModel.document_type == document_type,
            )
        )
        if existing is None:
            self.session.add(DocumentNumberingSequenceModel(**values))
            self.session.flush()

    def _get_max_approved_inutilized_end_covering_number(
        self,
        *,
        emitter_id: str,
        document_type: str,
        establishment: str,
        point: str,
        number: int,
    ) -> int | None:
        statement = (
            select(func.max(InutilizedNumberRangeModel.numero_hasta))
            .select_from(InutilizedNumberRangeModel)
            .join(EventModel, EventModel.id == InutilizedNumberRangeModel.event_id)
            .where(
                InutilizedNumberRangeModel.emitter_id == emitter_id,
                InutilizedNumberRangeModel.document_type == document_type,
                InutilizedNumberRangeModel.establishment == establishment,
                InutilizedNumberRangeModel.point == point,
                InutilizedNumberRangeModel.numero_desde <= number,
                InutilizedNumberRangeModel.numero_hasta >= number,
                EventModel.status == "approved",
            )
        )
        value = self.session.scalar(statement)
        if value is None:
            return None
        return int(value)


def _to_domain(model: DocumentNumberingSequenceModel) -> DocumentNumberingSequence:
    return DocumentNumberingSequence(
        id=model.id,
        emitter_id=model.emitter_id,
        establishment=model.establishment,
        point=model.point,
        document_type=model.document_type,
        last_number=model.last_number,
        updated_at=model.updated_at,
    )
