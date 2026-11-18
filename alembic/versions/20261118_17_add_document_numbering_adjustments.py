"""Audit the last numbers set by hand when an emitter migrates from another system.

An emitter that already issued electronic documents with another system keeps
its numbering: the integrator declares the last number of each series before
KilaSifen issues the first one. Every declaration (and every correction made
before that first document) leaves one row here; the rows are never updated.

Revision ID: 20261118_17
Revises: 20261008_16
Create Date: 2026-11-18 12:00:00
"""

import sqlalchemy as sa
from alembic import op

revision = "20261118_17"
down_revision = "20261008_16"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "document_numbering_adjustments",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "emitter_id",
            sa.String(length=36),
            sa.ForeignKey("emitters.id"),
            nullable=False,
        ),
        sa.Column("establishment", sa.String(length=3), nullable=False),
        sa.Column("point", sa.String(length=3), nullable=False),
        sa.Column("document_type", sa.String(length=64), nullable=False),
        sa.Column("previous_last_number", sa.Integer(), nullable=False),
        sa.Column("new_last_number", sa.Integer(), nullable=False),
        sa.Column("consumer_id", sa.String(length=36), nullable=True),
        sa.Column("credential_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_document_numbering_adjustments_emitter",
        "document_numbering_adjustments",
        ["emitter_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_document_numbering_adjustments_emitter",
        table_name="document_numbering_adjustments",
    )
    op.drop_table("document_numbering_adjustments")
