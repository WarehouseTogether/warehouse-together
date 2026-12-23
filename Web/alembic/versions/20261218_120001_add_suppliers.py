"""Add per-client suppliers.

Creates ``wms.suppliers`` keyed by ``(client_id, id)``: each client keeps its
own supplier list. ``wms.inbound_orders.supplier`` keeps its column and now
holds a supplier id from the order's client. The API validates it; there is no
foreign key because an order reaches its client through its owner.

Data: every distinct non-blank supplier already on an inbound order becomes a
supplier of that order's client (id and name both set to the existing value),
so existing orders stay valid. The ``suppliers_for_owner`` lookup source used
by the purchase order forms ships in deployment/engine_setup/manifest.json.

Locks and duration: a new table plus one ``SELECT DISTINCT`` over
inbound_orders; quick. Interrupted run: one transaction; retry.
Recovery: ``downgrade()`` drops the table. Order rows are never changed.
"""

from alembic import op
import sqlalchemy as sa


revision = "20261218_120001"
down_revision = "20261128_120001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "suppliers",
        sa.Column("client_id", sa.Text(), sa.ForeignKey("wms.clients.id"), nullable=False),
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.PrimaryKeyConstraint("client_id", "id", name="pk_wms_suppliers"),
        schema="wms",
    )
    op.execute(
        """
        INSERT INTO wms.suppliers (client_id, id, name, active)
        SELECT DISTINCT o.client_id, io.supplier, io.supplier, TRUE
        FROM wms.inbound_orders io
        JOIN wms.owners o ON o.id = io.owner_id
        WHERE io.supplier IS NOT NULL AND btrim(io.supplier) <> ''
        """
    )


def downgrade() -> None:
    op.drop_table("suppliers", schema="wms")
