"""Allow the receipts that finishing a production order creates.

Finishing a work order receives its output with receipt type PRODUCTION, which
the 2026-07-18 rule refused. Locks and duration: one short lock on
``wms.inbound_receipts`` while existing rows are checked. Interrupted run: one
transaction; retry. Recovery: ``downgrade()`` refuses while production receipts
exist, because removing them would lose stock history.
"""

from alembic import op

revision = "20261223_140001"
down_revision = "20261223_130001"
branch_labels = None
depends_on = None


def _allow(types):
    op.drop_constraint("ck_inbound_receipts_receipt_type", "inbound_receipts", schema="wms", type_="check")
    op.create_check_constraint(
        "ck_inbound_receipts_receipt_type", "inbound_receipts", f"receipt_type IN ({types})", schema="wms"
    )


def upgrade():
    _allow("'PO', 'SHIPMENT', 'ASN', 'BLIND', 'PRODUCTION'")


def downgrade():
    _allow("'PO', 'SHIPMENT', 'ASN', 'BLIND'")
