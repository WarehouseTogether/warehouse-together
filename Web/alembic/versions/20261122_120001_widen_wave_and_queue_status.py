"""Widen wave and allocation-queue status columns to unbounded VARCHAR.

Migrated databases carry ``VARCHAR(11)`` on ``wms.waves.status`` and
``wms.allocation_queue.status``, left by old non-native Enum migrations
(``dbaef0ded764``, ``a6a011bf5c96``). The short-fulfilment wave statuses
(``PICKED_WITH_SHORTS``, ``SHIPPED_WITH_SHORTS``, ``COMPLETE_WITH_SHORTS``)
do not fit, so the last short pick of a wave fails. The models declare an
unbounded ``String``; this brings migrated databases in line.

Forward behaviour: ALTER COLUMN TYPE varchar on both columns; no data changes.
Locks and duration: widening a varchar is a catalog-only change in Postgres
(no table rewrite), but takes a brief ACCESS EXCLUSIVE lock on each table.
Interrupted run: one transaction; retry. Recovery: ``downgrade()`` is a no-op,
since narrowing could truncate statuses already written.
"""

from alembic import op
import sqlalchemy as sa


revision = "20261122_120001"
down_revision = "20261121_130001"
branch_labels = None
depends_on = None

SCHEMA = "wms"
COLUMNS = (("waves", "status"), ("allocation_queue", "status"))


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    for table, column in COLUMNS:
        if not inspector.has_table(table, schema=SCHEMA):
            continue
        existing = {col["name"]: col for col in inspector.get_columns(table, schema=SCHEMA)}.get(column)
        if existing is None or getattr(existing["type"], "length", None) is None:
            continue
        op.alter_column(
            table,
            column,
            existing_type=existing["type"],
            type_=sa.String(),
            existing_nullable=existing.get("nullable", True),
            schema=SCHEMA,
        )


def downgrade() -> None:
    pass
