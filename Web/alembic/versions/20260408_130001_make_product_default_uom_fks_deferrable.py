"""make product default uom foreign keys deferrable

Revision ID: 20260408_130001
Revises: 20260408_120001
Create Date: 2026-04-08 13:00:01.000000

"""

from alembic import op


# revision identifiers, used by Alembic.
revision = "20260408_130001"
down_revision = "20260408_120001"
branch_labels = None
depends_on = None

SCHEMA = "wms"


def _recreate_constraint(name: str, local_cols: list[str], remote_cols: list[str]) -> None:
    op.drop_constraint(name, "products", schema=SCHEMA, type_="foreignkey")
    op.create_foreign_key(
        name,
        "products",
        "product_uoms",
        local_cols,
        remote_cols,
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
        deferrable=True,
        initially="DEFERRED",
    )


def upgrade() -> None:
    _recreate_constraint(
        "fk_wms_products_default_uom",
        ["id", "default_uom"],
        ["product_id", "uom_code"],
    )
    _recreate_constraint(
        "fk_wms_products_default_inbound_uom",
        ["id", "default_inbound_uom"],
        ["product_id", "uom_code"],
    )
    _recreate_constraint(
        "fk_wms_products_default_pick_uom",
        ["id", "default_pick_uom"],
        ["product_id", "uom_code"],
    )


def downgrade() -> None:
    op.drop_constraint("fk_wms_products_default_pick_uom", "products", schema=SCHEMA, type_="foreignkey")
    op.create_foreign_key(
        "fk_wms_products_default_pick_uom",
        "products",
        "product_uoms",
        ["id", "default_pick_uom"],
        ["product_id", "uom_code"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
    )

    op.drop_constraint("fk_wms_products_default_inbound_uom", "products", schema=SCHEMA, type_="foreignkey")
    op.create_foreign_key(
        "fk_wms_products_default_inbound_uom",
        "products",
        "product_uoms",
        ["id", "default_inbound_uom"],
        ["product_id", "uom_code"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
    )

    op.drop_constraint("fk_wms_products_default_uom", "products", schema=SCHEMA, type_="foreignkey")
    op.create_foreign_key(
        "fk_wms_products_default_uom",
        "products",
        "product_uoms",
        ["id", "default_uom"],
        ["product_id", "uom_code"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
    )
