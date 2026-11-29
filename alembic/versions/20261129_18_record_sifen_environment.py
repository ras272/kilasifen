"""Record the SIFEN environment each document and event belongs to (ADR-0006).

One installation may now serve test and production emitters at once. Every
document and every event keeps the environment it was created in, taken from
its emitter, so the worker can check that the record, the emitter and the
host about to be reached agree before anything is sent.

Rows written before this revision get the ``tax_environment`` of their
emitter: until now an installation served one environment and refused any
emitter of another, so that is the environment every existing row was made
for. The column is then made ``NOT NULL``.

Revision ID: 20261129_18
Revises: 20261118_17
Create Date: 2026-11-29 12:00:00
"""

import sqlalchemy as sa

from alembic import op

revision = "20261129_18"
down_revision = "20261118_17"
branch_labels = None
depends_on = None

_TABLES = ("documents", "events")


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(
            table,
            sa.Column("sifen_environment", sa.String(length=16), nullable=True),
        )
        _backfill_from_emitter(table)
        with op.batch_alter_table(table) as batch:
            batch.alter_column(
                "sifen_environment",
                existing_type=sa.String(length=16),
                nullable=False,
            )


def downgrade() -> None:
    for table in reversed(_TABLES):
        with op.batch_alter_table(table) as batch:
            batch.drop_column("sifen_environment")


def _backfill_from_emitter(table: str) -> None:
    rows = sa.table(
        table,
        sa.column("emitter_id", sa.String(length=36)),
        sa.column("sifen_environment", sa.String(length=16)),
    )
    emitters = sa.table(
        "emitters",
        sa.column("id", sa.String(length=36)),
        sa.column("tax_environment", sa.String(length=16)),
    )
    op.get_bind().execute(
        rows.update()
        .where(rows.c.sifen_environment.is_(None))
        .values(
            sifen_environment=sa.select(emitters.c.tax_environment)
            .where(emitters.c.id == rows.c.emitter_id)
            .scalar_subquery()
        )
    )
