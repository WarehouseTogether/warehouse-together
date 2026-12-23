"""add ASN receipt fields

Revision ID: 20260718_120001
Revises: 20260716_120001
Create Date: 2026-07-18 12:00:01.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260718_120001"
down_revision = "20260716_120001"
branch_labels = None
depends_on = None

SCHEMA = "wms"


def upgrade() -> None:
    op.add_column(
        "inbound_shipment_lines",
        sa.Column("status", sa.String(), nullable=False, server_default="OPEN"),
        schema=SCHEMA,
    )
    op.add_column(
        "inbound_shipment_lines",
        sa.Column(
            "expected_attributes",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        schema=SCHEMA,
    )
    op.add_column(
        "inbound_receipts",
        sa.Column("receipt_type", sa.String(), nullable=False, server_default="BLIND"),
        schema=SCHEMA,
    )
    op.execute(
        """
        UPDATE wms.inbound_receipts
        SET receipt_type = CASE
            WHEN inbound_shipment_line_id IS NOT NULL THEN 'SHIPMENT'
            WHEN inbound_order_line_id IS NOT NULL THEN 'PO'
            ELSE 'BLIND'
        END
        """
    )
    op.execute(
        """
        WITH received AS (
            SELECT inbound_shipment_line_id, COALESCE(SUM(quantity), 0) AS quantity
            FROM wms.inbound_receipts
            WHERE inbound_shipment_line_id IS NOT NULL
            GROUP BY inbound_shipment_line_id
        )
        UPDATE wms.inbound_shipment_lines AS line
        SET status = CASE
            WHEN COALESCE(received.quantity, 0) = 0 THEN 'OPEN'
            WHEN received.quantity >= COALESCE(line.expected_quantity, 0) THEN 'CLOSED'
            ELSE 'PARTIALLY_RECEIVED'
        END
        FROM received
        WHERE received.inbound_shipment_line_id = line.id
        """
    )
    op.add_column(
        "inbound_receipts",
        sa.Column(
            "received_attributes",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        schema=SCHEMA,
    )
    op.create_check_constraint(
        "ck_inbound_shipment_lines_status",
        "inbound_shipment_lines",
        "status IN ('OPEN', 'PARTIALLY_RECEIVED', 'CLOSED', 'CANCELLED')",
        schema=SCHEMA,
    )
    op.create_check_constraint(
        "ck_inbound_receipts_receipt_type",
        "inbound_receipts",
        "receipt_type IN ('PO', 'SHIPMENT', 'ASN', 'BLIND')",
        schema=SCHEMA,
    )
    op.create_index(
        "ix_inbound_shipment_lines_container_status",
        "inbound_shipment_lines",
        ["container_number", "status"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_inbound_receipts_receipt_type",
        "inbound_receipts",
        ["receipt_type"],
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_index("ix_inbound_receipts_receipt_type", table_name="inbound_receipts", schema=SCHEMA)
    op.drop_index("ix_inbound_shipment_lines_container_status", table_name="inbound_shipment_lines", schema=SCHEMA)
    op.drop_constraint("ck_inbound_receipts_receipt_type", "inbound_receipts", schema=SCHEMA, type_="check")
    op.drop_constraint("ck_inbound_shipment_lines_status", "inbound_shipment_lines", schema=SCHEMA, type_="check")
    op.drop_column("inbound_receipts", "received_attributes", schema=SCHEMA)
    op.drop_column("inbound_receipts", "receipt_type", schema=SCHEMA)
    op.drop_column("inbound_shipment_lines", "expected_attributes", schema=SCHEMA)
    op.drop_column("inbound_shipment_lines", "status", schema=SCHEMA)
