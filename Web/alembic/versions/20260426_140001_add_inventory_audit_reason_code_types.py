"""add inventory audit reason code types (no-op)

Revision ID: 20260426_140001
Revises: 20260426_130001
Create Date: 2026-04-26 14:00:01.000000

Originally added MERGE / SUSPENSE_MOVE / RECONCILIATION_ADJUSTMENT types for
inventory audit change_type values. Reason codes are not validated on those
flows today, so those types are not seeded. This revision is retained as a
no-op for databases that already recorded it in alembic_version.

"""


revision = "20260426_140001"
down_revision = "20260426_130001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
