"""Expose canonical outbound demand to SQL-backed pages.

Revision ID: 20261010_120001
Revises: 20261004_130001
"""
from alembic import op

revision = "20261010_120001"
down_revision = "20261004_130001"
branch_labels = None
depends_on = None


def upgrade():
    from Web.engine.orders.demand import install_demand_view
    install_demand_view(op.get_bind())


def downgrade():
    op.execute("DROP VIEW IF EXISTS wms.orderline_demand")
