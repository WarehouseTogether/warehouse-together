"""Change allocation-template PK from bigint to varchar

Revision ID: 5caee05d43bf
Revises:      c2786b8ffadf
Create Date:  2025-05-11 08:42:14.481139
"""

from alembic import op
import sqlalchemy as sa

# ─────────────────────────────────────────────────────────────────────────────
revision      = "5caee05d43bf"
down_revision = "c2786b8ffadf"
branch_labels = None
depends_on    = None
# ─────────────────────────────────────────────────────────────────────────────


# ════════════════════════════════════════════════════════════════════════════
# UPGRADE
# ════════════════════════════════════════════════════════════════════════════
def upgrade():

    # 0 ── drop obsolete UNIQUE + column, if they exist ──────────────────────
    op.execute(
        "ALTER TABLE allocation_templates "
        "DROP CONSTRAINT IF EXISTS allocation_templates_name_key"
    )
    op.execute(
        "ALTER TABLE allocation_templates "
        "DROP COLUMN     IF EXISTS name"
    )

    # 1 ── add shadow varchar columns (temp nullable) ------------------------
    op.add_column("allocation_templates",
                  sa.Column("id_new", sa.String(), nullable=True))

    op.add_column("allocation_template_rules",
                  sa.Column("template_id_new", sa.String(), nullable=True))

    op.add_column("allocation_queue",
                  sa.Column("allocation_template_id_new", sa.String(), nullable=True))

    op.add_column("orders",
                  sa.Column("allocation_template_id_new", sa.String(), nullable=True))

    # 2 ── copy data ----------------------------------------------------------
    op.execute("UPDATE allocation_templates SET id_new = id::text")

    op.execute("""
        UPDATE allocation_template_rules r
           SET template_id_new = t.id::text
          FROM allocation_templates t
         WHERE r.template_id = t.id
    """)

    op.execute("""
        UPDATE allocation_queue q
           SET allocation_template_id_new = t.id::text
          FROM allocation_templates t
         WHERE q.allocation_template_id = t.id
    """)

    op.execute("""
        UPDATE orders o
           SET allocation_template_id_new = t.id::text
          FROM allocation_templates t
         WHERE o.allocation_template_id = t.id
    """)

    # 3 ── drop old primary key with CASCADE (kills all old FKs) -------------
    op.execute(
        "ALTER TABLE allocation_templates "
        "DROP CONSTRAINT allocation_templates_pkey CASCADE"
    )

    # 4 ── swap columns ------------------------------------------------------
    with op.batch_alter_table("allocation_templates") as bat:
        bat.drop_column("id")
        bat.alter_column("id_new", new_column_name="id",
                         existing_type=sa.String(), nullable=False)

    with op.batch_alter_table("allocation_template_rules") as bat:
        bat.drop_column("template_id")
        bat.alter_column("template_id_new", new_column_name="template_id",
                         existing_type=sa.String(), nullable=False)

    with op.batch_alter_table("allocation_queue") as bat:
        bat.drop_column("allocation_template_id")
        bat.alter_column("allocation_template_id_new",
                         new_column_name="allocation_template_id",
                         existing_type=sa.String())

    with op.batch_alter_table("orders") as bat:
        bat.drop_column("allocation_template_id")
        bat.alter_column("allocation_template_id_new",
                         new_column_name="allocation_template_id",
                         existing_type=sa.String())

    # 5 ── recreate primary key on the new varchar column --------------------
    op.create_primary_key(
        "allocation_templates_pkey",
        "allocation_templates",
        ["id"]
    )

    # 6 ── add fresh foreign keys -------------------------------------------
    op.create_foreign_key(
        "fk_allocation_template_rules_template_id",
        "allocation_template_rules", "allocation_templates",
        ["template_id"], ["id"], ondelete="CASCADE"
    )
    op.create_foreign_key(
        "fk_allocation_queue_template_id",
        "allocation_queue", "allocation_templates",
        ["allocation_template_id"], ["id"]
    )
    op.create_foreign_key(
        "fk_orders_template_id",
        "orders", "allocation_templates",
        ["allocation_template_id"], ["id"]
    )

    # 7 ── drop obsolete sequence (if it ever existed) -----------------------
    op.execute("DROP SEQUENCE IF EXISTS allocation_templates_id_seq CASCADE")


# ════════════════════════════════════════════════════════════════════════════
def downgrade():
    raise RuntimeError("Downgrade not supported for this migration.")
