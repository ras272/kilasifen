"""SQLAlchemy models for Kila SIFEN persistence."""

from __future__ import annotations

from datetime import date, datetime
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from kilasifen.infrastructure.db.base import Base


def _uuid() -> str:
    return str(uuid4())


class TimestampMixin:
    """Reusable timestamp columns."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class ConsumerModel(TimestampMixin, Base):
    __tablename__ = "consumers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")

    api_keys: Mapped[list["ApiKeyModel"]] = relationship(back_populates="consumer")
    emitter_grants: Mapped[list["ConsumerEmitterModel"]] = relationship(
        back_populates="consumer"
    )


class EmitterModel(TimestampMixin, Base):
    __tablename__ = "emitters"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    external_id: Mapped[str | None] = mapped_column(String(128), unique=True)
    ruc: Mapped[str] = mapped_column(String(16), nullable=False)
    dv: Mapped[str] = mapped_column(String(4), nullable=False)
    legal_name: Mapped[str] = mapped_column(String(255), nullable=False)
    tax_environment: Mapped[str] = mapped_column(
        String(16), nullable=False, default="test"
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    csc: Mapped[str | None] = mapped_column(Text)
    csc_id: Mapped[str | None] = mapped_column(String(16))
    # Data declared in the RUC (gEmis); NULL until the emitter registers it.
    fiscal_profile: Mapped[dict | None] = mapped_column(JSON)

    certificates: Mapped[list["CertificateModel"]] = relationship(
        back_populates="emitter"
    )
    stampings: Mapped[list["StampingModel"]] = relationship(back_populates="emitter")
    documents: Mapped[list["DocumentModel"]] = relationship(back_populates="emitter")
    numbering_sequences: Mapped[list["DocumentNumberingSequenceModel"]] = relationship(
        back_populates="emitter"
    )
    jobs: Mapped[list["JobModel"]] = relationship(back_populates="emitter")
    events: Mapped[list["EventModel"]] = relationship(back_populates="emitter")
    inutilized_number_ranges: Mapped[list["InutilizedNumberRangeModel"]] = relationship(
        back_populates="emitter"
    )
    webhook_endpoints: Mapped[list["WebhookEndpointModel"]] = relationship(
        back_populates="emitter"
    )
    consumer_grant: Mapped["ConsumerEmitterModel | None"] = relationship(
        back_populates="emitter"
    )

    __table_args__ = (UniqueConstraint("ruc", "dv", name="uq_emitters_ruc_dv"),)


class ApiKeyModel(TimestampMixin, Base):
    __tablename__ = "api_keys"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    consumer_id: Mapped[str] = mapped_column(ForeignKey("consumers.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    key_prefix: Mapped[str] = mapped_column(String(32), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")

    consumer: Mapped[ConsumerModel] = relationship(back_populates="api_keys")

    #: Every authenticated request looks its credential up by prefix.
    __table_args__ = (Index("ix_api_keys_key_prefix", "key_prefix"),)


class ConsumerEmitterModel(TimestampMixin, Base):
    __tablename__ = "consumer_emitters"

    consumer_id: Mapped[str] = mapped_column(
        ForeignKey("consumers.id"), primary_key=True
    )
    emitter_id: Mapped[str] = mapped_column(
        ForeignKey("emitters.id"), primary_key=True, unique=True
    )

    consumer: Mapped[ConsumerModel] = relationship(back_populates="emitter_grants")
    emitter: Mapped[EmitterModel] = relationship(back_populates="consumer_grant")


class CertificateModel(TimestampMixin, Base):
    __tablename__ = "certificates"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    emitter_id: Mapped[str] = mapped_column(ForeignKey("emitters.id"), nullable=False)
    logical_name: Mapped[str] = mapped_column(String(255), nullable=False)
    encrypted_p12: Mapped[str] = mapped_column(Text, nullable=False)
    encrypted_password: Mapped[str] = mapped_column(Text, nullable=False)
    fingerprint: Mapped[str | None] = mapped_column(String(255))
    serial_number: Mapped[str | None] = mapped_column(String(255))
    subject_summary: Mapped[str | None] = mapped_column(String(255))
    detected_ruc: Mapped[str | None] = mapped_column(String(32))
    valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="uploaded")

    emitter: Mapped[EmitterModel] = relationship(back_populates="certificates")


class StampingModel(TimestampMixin, Base):
    __tablename__ = "stampings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    emitter_id: Mapped[str] = mapped_column(ForeignKey("emitters.id"), nullable=False)
    number: Mapped[str] = mapped_column(String(32), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date | None] = mapped_column(Date)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")

    emitter: Mapped[EmitterModel] = relationship(back_populates="stampings")


class DocumentModel(TimestampMixin, Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    emitter_id: Mapped[str] = mapped_column(ForeignKey("emitters.id"), nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(128))
    idempotency_key: Mapped[str | None] = mapped_column(String(128))
    document_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_snapshot: Mapped[dict | None] = mapped_column(JSON)
    generated_xml: Mapped[str | None] = mapped_column(Text)
    signed_xml: Mapped[str | None] = mapped_column(Text)
    sifen_request_xml: Mapped[str | None] = mapped_column(Text)
    sifen_response_raw: Mapped[str | None] = mapped_column(Text)
    last_query_request_xml: Mapped[str | None] = mapped_column(Text)
    last_query_response_raw: Mapped[str | None] = mapped_column(Text)
    last_query_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cdc: Mapped[str | None] = mapped_column(String(64))
    internal_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="draft"
    )
    sifen_status: Mapped[str | None] = mapped_column(String(32))
    sifen_result_code: Mapped[str | None] = mapped_column(String(16))
    sifen_result_message: Mapped[str | None] = mapped_column(Text)
    establishment: Mapped[str | None] = mapped_column(String(3))
    point: Mapped[str | None] = mapped_column(String(3))
    document_number: Mapped[int | None] = mapped_column(Integer)
    sifen_approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sifen_protocol: Mapped[str | None] = mapped_column(String(32))
    sifen_messages: Mapped[list | None] = mapped_column(JSON)
    retryable_server_error: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    timbrado: Mapped[str | None] = mapped_column(String(8))
    security_code: Mapped[str | None] = mapped_column(String(9))
    fiscal_warnings: Mapped[list[str] | None] = mapped_column(JSON)
    # The emitter's tax_environment when the row was created (ADR-0006).
    sifen_environment: Mapped[str] = mapped_column(String(16), nullable=False)

    emitter: Mapped[EmitterModel] = relationship(back_populates="documents")
    events: Mapped[list["EventModel"]] = relationship(back_populates="document")

    __table_args__ = (
        UniqueConstraint(
            "emitter_id", "external_id", name="uq_documents_emitter_external_id"
        ),
        UniqueConstraint(
            "emitter_id", "idempotency_key", name="uq_documents_emitter_idempotency_key"
        ),
        UniqueConstraint(
            "emitter_id",
            "document_type",
            "establishment",
            "point",
            "document_number",
            name="uq_documents_emitter_document_number",
        ),
        # Listing an emitter's documents, newest first, and finding one by CDC.
        Index("ix_documents_emitter_created", "emitter_id", "created_at"),
        Index("ix_documents_emitter_cdc", "emitter_id", "cdc"),
    )


class DocumentNumberingSequenceModel(Base):
    __tablename__ = "document_numbering_sequences"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    emitter_id: Mapped[str] = mapped_column(ForeignKey("emitters.id"), nullable=False)
    establishment: Mapped[str] = mapped_column(String(3), nullable=False)
    point: Mapped[str] = mapped_column(String(3), nullable=False)
    document_type: Mapped[str] = mapped_column(String(64), nullable=False)
    last_number: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    emitter: Mapped[EmitterModel] = relationship(back_populates="numbering_sequences")

    __table_args__ = (
        UniqueConstraint(
            "emitter_id",
            "establishment",
            "point",
            "document_type",
            name="uq_document_numbering_sequences_tuple",
        ),
    )


class DocumentNumberingAdjustmentModel(Base):
    """Append-only audit of last numbers set by hand when migrating an emitter."""

    __tablename__ = "document_numbering_adjustments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    emitter_id: Mapped[str] = mapped_column(ForeignKey("emitters.id"), nullable=False)
    establishment: Mapped[str] = mapped_column(String(3), nullable=False)
    point: Mapped[str] = mapped_column(String(3), nullable=False)
    document_type: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_last_number: Mapped[int] = mapped_column(Integer, nullable=False)
    new_last_number: Mapped[int] = mapped_column(Integer, nullable=False)
    consumer_id: Mapped[str | None] = mapped_column(String(36))
    credential_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    __table_args__ = (
        Index("ix_document_numbering_adjustments_emitter", "emitter_id", "created_at"),
    )


class JobModel(TimestampMixin, Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    emitter_id: Mapped[str | None] = mapped_column(ForeignKey("emitters.id"))
    related_entity_type: Mapped[str | None] = mapped_column(String(64))
    related_entity_id: Mapped[str | None] = mapped_column(String(36))
    job_type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_snapshot: Mapped[dict | None] = mapped_column(JSON)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    worker_correlation_id: Mapped[str | None] = mapped_column(String(64))

    emitter: Mapped[EmitterModel | None] = relationship(back_populates="jobs")

    __table_args__ = (
        # The job of a document, event or delivery: read with every document.
        Index(
            "ix_jobs_related_entity",
            "related_entity_type",
            "related_entity_id",
            "created_at",
        ),
        # An emitter's recent jobs (listing and health counters).
        Index("ix_jobs_emitter_created", "emitter_id", "created_at"),
    )


class JobOutboxModel(TimestampMixin, Base):
    __tablename__ = "job_outbox"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    queue_name: Mapped[str] = mapped_column(String(32), nullable=False)
    correlation_id: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    locked_by: Mapped[str | None] = mapped_column(String(64))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        Index(
            "ix_job_outbox_dispatchable",
            "status",
            "available_at",
            "locked_until",
        ),
    )


class EventModel(TimestampMixin, Base):
    __tablename__ = "events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    emitter_id: Mapped[str] = mapped_column(ForeignKey("emitters.id"), nullable=False)
    document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id"))
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    input_payload: Mapped[dict | None] = mapped_column(JSON)
    generated_xml: Mapped[str | None] = mapped_column(Text)
    signed_xml: Mapped[str | None] = mapped_column(Text)
    sifen_request_xml: Mapped[str | None] = mapped_column(Text)
    sifen_response_raw: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    sifen_result_code: Mapped[str | None] = mapped_column(String(16))
    sifen_result_message: Mapped[str | None] = mapped_column(Text)
    # The emitter's tax_environment when the row was created (ADR-0006).
    sifen_environment: Mapped[str] = mapped_column(String(16), nullable=False)

    emitter: Mapped[EmitterModel] = relationship(back_populates="events")
    document: Mapped[DocumentModel | None] = relationship(back_populates="events")
    inutilized_ranges: Mapped[list["InutilizedNumberRangeModel"]] = relationship(
        back_populates="event"
    )

    #: The events of a document (cancellation checks, listings).
    __table_args__ = (Index("ix_events_document_created", "document_id", "created_at"),)


class InutilizedNumberRangeModel(TimestampMixin, Base):
    __tablename__ = "inutilized_number_ranges"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    emitter_id: Mapped[str] = mapped_column(ForeignKey("emitters.id"), nullable=False)
    document_type: Mapped[str] = mapped_column(String(64), nullable=False)
    establishment: Mapped[str] = mapped_column(String(3), nullable=False)
    point: Mapped[str] = mapped_column(String(3), nullable=False)
    numero_desde: Mapped[int] = mapped_column(Integer, nullable=False)
    numero_hasta: Mapped[int] = mapped_column(Integer, nullable=False)
    timbrado: Mapped[str] = mapped_column(String(8), nullable=False)
    event_id: Mapped[str] = mapped_column(ForeignKey("events.id"), nullable=False)
    sifen_protocol: Mapped[str | None] = mapped_column(String(64))

    emitter: Mapped[EmitterModel] = relationship(
        back_populates="inutilized_number_ranges"
    )
    event: Mapped[EventModel] = relationship(back_populates="inutilized_ranges")

    __table_args__ = (
        Index(
            "ix_inutilized_ranges_emitter_tuple",
            "emitter_id",
            "document_type",
            "establishment",
            "point",
        ),
    )


class WebhookEndpointModel(TimestampMixin, Base):
    __tablename__ = "webhook_endpoints"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    emitter_id: Mapped[str | None] = mapped_column(ForeignKey("emitters.id"))
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    secret_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    event_subscriptions: Mapped[list[str] | None] = mapped_column(JSON)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    retry_policy: Mapped[dict | None] = mapped_column(JSON)

    emitter: Mapped[EmitterModel | None] = relationship(
        back_populates="webhook_endpoints"
    )
    deliveries: Mapped[list["WebhookDeliveryModel"]] = relationship(
        back_populates="webhook_endpoint"
    )


class WebhookDeliveryModel(TimestampMixin, Base):
    __tablename__ = "webhook_deliveries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    webhook_endpoint_id: Mapped[str] = mapped_column(
        ForeignKey("webhook_endpoints.id"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_snapshot: Mapped[dict | None] = mapped_column(JSON)
    request_body: Mapped[str | None] = mapped_column(Text)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    request_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    response_code: Mapped[int | None] = mapped_column(Integer)
    response_body_snapshot: Mapped[str | None] = mapped_column(Text)
    final_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )

    webhook_endpoint: Mapped[WebhookEndpointModel] = relationship(
        back_populates="deliveries"
    )
