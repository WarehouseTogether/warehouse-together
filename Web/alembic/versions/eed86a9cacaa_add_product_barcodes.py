"""add product barcodes

Revision ID: eed86a9cacaa
Revises: 0840dfe93795
Create Date: 2026-02-01 09:31:17.327816

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'eed86a9cacaa'
down_revision: Union[str, None] = '0840dfe93795'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Use IF NOT EXISTS to keep this migration safe if the table was
    # created earlier by a bad autogenerate run.
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS wms.product_barcodes (
            id BIGSERIAL PRIMARY KEY,
            product_id TEXT NOT NULL REFERENCES wms.products (id) ON DELETE CASCADE,
            barcode TEXT NOT NULL,
            is_primary BOOLEAN NOT NULL,
            active BOOLEAN NOT NULL,
            created_at TIMESTAMP WITHOUT TIME ZONE
        )
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_constraint
                WHERE conname = 'uq_product_barcodes_barcode'
            ) THEN
                ALTER TABLE wms.product_barcodes
                    ADD CONSTRAINT uq_product_barcodes_barcode UNIQUE (barcode);
            END IF;
        END $$;
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_wms_product_barcodes_barcode ON wms.product_barcodes (barcode)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_wms_product_barcodes_product_id ON wms.product_barcodes (product_id)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS wms.ix_wms_product_barcodes_product_id")
    op.execute("DROP INDEX IF EXISTS wms.ix_wms_product_barcodes_barcode")
    op.execute("ALTER TABLE IF EXISTS wms.product_barcodes DROP CONSTRAINT IF EXISTS uq_product_barcodes_barcode")
    op.execute("DROP TABLE IF EXISTS wms.product_barcodes")
