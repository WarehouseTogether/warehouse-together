"""Order delivery details, order holds, and the Shift Manager permission group."""

from alembic import op
import sqlalchemy as sa

revision = "20261223_120001"
down_revision = "20261222_140001"
branch_labels = None
depends_on = None

DELIVERY = (
    "customer_reference", "delivery_name", "delivery_address_1", "delivery_address_2", "delivery_city",
    "delivery_region", "delivery_postcode", "delivery_country", "delivery_phone", "delivery_email",
    "delivery_instructions",
)


def upgrade():
    for name in DELIVERY:
        op.add_column("orders", sa.Column(name, sa.Text()), schema="wms")
    op.add_column("orders", sa.Column("held_at", sa.DateTime(timezone=True)), schema="wms")
    op.add_column("orders", sa.Column("held_by", sa.Text()), schema="wms")
    op.add_column("orders", sa.Column("hold_reason", sa.Text()), schema="wms")
    op.add_column("orders", sa.Column("cancel_reason", sa.Text()), schema="wms")
    op.create_check_constraint("ck_orders_delivery_country", "orders", "delivery_country ~ '^[A-Z]{2}$'", schema="wms")
    op.execute("COMMENT ON CONSTRAINT ck_orders_delivery_country ON wms.orders IS "
               "'Enter the country as its two-letter code, such as GB'")
    op.create_index("ix_wms_orders_held", "orders", ["id"], schema="wms", postgresql_where=sa.text("held_at IS NOT NULL"))
    op.execute("""
        INSERT INTO public.role (name, description)
        SELECT 'shift_manager', 'Run the shift: orders, waves, staff planning, stock control and daily warehouse work.'
        WHERE NOT EXISTS (SELECT 1 FROM public.role WHERE name = 'shift_manager')
    """)
    # Shift managers get the handset processes superusers have. Pages come from the catalogue.
    op.execute("""
        INSERT INTO engine.roles_handset_process_installs (role_id, install_id)
        SELECT m.id, x.install_id
        FROM engine.roles_handset_process_installs x
        JOIN public.role s ON s.id = x.role_id AND s.name = 'superuser'
        CROSS JOIN public.role m
        WHERE m.name = 'shift_manager'
          AND NOT EXISTS (SELECT 1 FROM engine.roles_handset_process_installs y
                          WHERE y.role_id = m.id AND y.install_id = x.install_id)
    """)


def downgrade():
    op.execute("""
        DELETE FROM engine.roles_handset_process_installs WHERE role_id IN
            (SELECT id FROM public.role WHERE name = 'shift_manager');
        DELETE FROM engine.page_permissions WHERE role_id IN (SELECT id FROM public.role WHERE name = 'shift_manager');
        DELETE FROM public.roles_users WHERE role_id IN (SELECT id FROM public.role WHERE name = 'shift_manager');
        DELETE FROM public.role WHERE name = 'shift_manager';
    """)
    op.drop_index("ix_wms_orders_held", "orders", schema="wms")
    op.drop_constraint("ck_orders_delivery_country", "orders", schema="wms", type_="check")
    for name in ("cancel_reason", "hold_reason", "held_by", "held_at", *reversed(DELIVERY)):
        op.drop_column("orders", name, schema="wms")
