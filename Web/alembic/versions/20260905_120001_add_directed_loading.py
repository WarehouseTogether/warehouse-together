"""Add journeys and directed loading planning fields.

Revision ID: 20260905_120001
Revises: 20260903_120001
Create Date: 2026-09-05 12:00:01
"""

from alembic import op
import sqlalchemy as sa


revision = "20260905_120001"
down_revision = "20260903_120001"
branch_labels = None
depends_on = None


WMS_SCHEMA = "wms"


def upgrade():
    op.create_table(
        "journeys",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("reference", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False, server_default=sa.text("'PLANNED'")),
        sa.Column("planned_departure", sa.DateTime(timezone=True), nullable=True),
        sa.Column("carrier", sa.String(), nullable=True),
        sa.Column("vehicle_reference", sa.String(), nullable=True),
        sa.Column("trailer_reference", sa.String(), nullable=True),
        sa.Column("dock_location_id", sa.Text(), nullable=True),
        sa.Column(
            "dock_assignment_status",
            sa.String(),
            nullable=False,
            server_default=sa.text("'UNASSIGNED'"),
        ),
        sa.Column("dock_assignment_source", sa.String(length=100), nullable=True),
        sa.Column("dock_assigned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("loading_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("loaded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('PLANNED', 'RELEASED', 'LOADING', 'LOADED', 'DISPATCHED', 'CANCELLED')",
            name="ck_journeys_status",
        ),
        sa.CheckConstraint(
            "dock_assignment_status IN ('UNASSIGNED', 'PROVISIONAL', 'CONFIRMED')",
            name="ck_journeys_dock_assignment_status",
        ),
        sa.CheckConstraint("version > 0", name="ck_journeys_version_positive"),
        sa.ForeignKeyConstraint(
            ["dock_location_id"],
            ["wms.locations.id"],
            name="fk_journeys_dock_location_id",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("reference", name="uq_journeys_reference"),
        schema=WMS_SCHEMA,
    )
    op.create_index("ix_wms_journeys_status", "journeys", ["status"], schema=WMS_SCHEMA)
    op.create_index(
        "ix_wms_journeys_planned_departure",
        "journeys",
        ["planned_departure"],
        schema=WMS_SCHEMA,
    )
    op.create_index(
        "ix_wms_journeys_dock_location_id",
        "journeys",
        ["dock_location_id"],
        schema=WMS_SCHEMA,
    )

    op.add_column("outbound_shipments", sa.Column("journey_id", sa.String(), nullable=True), schema=WMS_SCHEMA)
    op.add_column(
        "outbound_shipments",
        sa.Column("consignment_reference", sa.String(), nullable=True),
        schema=WMS_SCHEMA,
    )
    op.add_column(
        "outbound_shipments",
        sa.Column("delivery_sequence", sa.Integer(), nullable=True),
        schema=WMS_SCHEMA,
    )
    op.add_column("outbound_shipments", sa.Column("consignee_name", sa.String(), nullable=True), schema=WMS_SCHEMA)
    op.add_column("outbound_shipments", sa.Column("delivery_address", sa.Text(), nullable=True), schema=WMS_SCHEMA)
    op.add_column(
        "outbound_shipments",
        sa.Column("delivery_window_start", sa.DateTime(timezone=True), nullable=True),
        schema=WMS_SCHEMA,
    )
    op.add_column(
        "outbound_shipments",
        sa.Column("delivery_window_end", sa.DateTime(timezone=True), nullable=True),
        schema=WMS_SCHEMA,
    )
    op.add_column(
        "outbound_shipments",
        sa.Column("planned_at", sa.DateTime(timezone=True), nullable=True),
        schema=WMS_SCHEMA,
    )
    op.add_column(
        "outbound_shipments",
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        schema=WMS_SCHEMA,
    )
    op.add_column(
        "outbound_shipments",
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        schema=WMS_SCHEMA,
    )
    op.create_foreign_key(
        "fk_outbound_shipments_journey_id",
        "outbound_shipments",
        "journeys",
        ["journey_id"],
        ["id"],
        source_schema=WMS_SCHEMA,
        referent_schema=WMS_SCHEMA,
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        "ck_outbound_shipments_delivery_sequence_positive",
        "outbound_shipments",
        "delivery_sequence IS NULL OR delivery_sequence > 0",
        schema=WMS_SCHEMA,
    )
    op.create_check_constraint(
        "ck_outbound_shipments_delivery_window_order",
        "outbound_shipments",
        "delivery_window_end IS NULL OR delivery_window_start IS NULL OR delivery_window_end >= delivery_window_start",
        schema=WMS_SCHEMA,
    )
    op.create_check_constraint(
        "ck_outbound_shipments_version_positive",
        "outbound_shipments",
        "version > 0",
        schema=WMS_SCHEMA,
    )
    op.create_index(
        "ix_wms_outbound_shipments_journey_id",
        "outbound_shipments",
        ["journey_id"],
        schema=WMS_SCHEMA,
    )
    op.create_index(
        "ix_wms_outbound_shipments_consignment_reference",
        "outbound_shipments",
        ["consignment_reference"],
        schema=WMS_SCHEMA,
    )

    op.add_column(
        "orders",
        sa.Column("planned_outbound_shipment_id", sa.String(), nullable=True),
        schema=WMS_SCHEMA,
    )
    op.add_column(
        "orders",
        sa.Column("shipment_assignment_source", sa.String(length=100), nullable=True),
        schema=WMS_SCHEMA,
    )
    op.add_column(
        "orders",
        sa.Column("shipment_assigned_at", sa.DateTime(timezone=True), nullable=True),
        schema=WMS_SCHEMA,
    )
    op.create_foreign_key(
        "fk_orders_planned_outbound_shipment_id",
        "orders",
        "outbound_shipments",
        ["planned_outbound_shipment_id"],
        ["id"],
        source_schema=WMS_SCHEMA,
        referent_schema=WMS_SCHEMA,
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_wms_orders_planned_outbound_shipment_id",
        "orders",
        ["planned_outbound_shipment_id"],
        schema=WMS_SCHEMA,
    )

    op.add_column(
        "containers",
        sa.Column("planned_outbound_shipment_id", sa.String(), nullable=True),
        schema=WMS_SCHEMA,
    )
    op.add_column(
        "containers",
        sa.Column("shipment_assignment_source", sa.String(length=100), nullable=True),
        schema=WMS_SCHEMA,
    )
    op.add_column(
        "containers",
        sa.Column("shipment_assigned_at", sa.DateTime(timezone=True), nullable=True),
        schema=WMS_SCHEMA,
    )
    op.add_column(
        "containers",
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        schema=WMS_SCHEMA,
    )
    op.create_foreign_key(
        "fk_containers_planned_outbound_shipment_id",
        "containers",
        "outbound_shipments",
        ["planned_outbound_shipment_id"],
        ["id"],
        source_schema=WMS_SCHEMA,
        referent_schema=WMS_SCHEMA,
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_wms_containers_planned_outbound_shipment_id",
        "containers",
        ["planned_outbound_shipment_id"],
        schema=WMS_SCHEMA,
    )


def downgrade():
    op.drop_index("ix_wms_containers_planned_outbound_shipment_id", table_name="containers", schema=WMS_SCHEMA)
    op.drop_constraint(
        "fk_containers_planned_outbound_shipment_id",
        "containers",
        schema=WMS_SCHEMA,
        type_="foreignkey",
    )
    op.drop_column("containers", "version", schema=WMS_SCHEMA)
    op.drop_column("containers", "shipment_assigned_at", schema=WMS_SCHEMA)
    op.drop_column("containers", "shipment_assignment_source", schema=WMS_SCHEMA)
    op.drop_column("containers", "planned_outbound_shipment_id", schema=WMS_SCHEMA)

    op.drop_index("ix_wms_orders_planned_outbound_shipment_id", table_name="orders", schema=WMS_SCHEMA)
    op.drop_constraint(
        "fk_orders_planned_outbound_shipment_id",
        "orders",
        schema=WMS_SCHEMA,
        type_="foreignkey",
    )
    op.drop_column("orders", "shipment_assigned_at", schema=WMS_SCHEMA)
    op.drop_column("orders", "shipment_assignment_source", schema=WMS_SCHEMA)
    op.drop_column("orders", "planned_outbound_shipment_id", schema=WMS_SCHEMA)

    op.drop_index("ix_wms_outbound_shipments_consignment_reference", table_name="outbound_shipments", schema=WMS_SCHEMA)
    op.drop_index("ix_wms_outbound_shipments_journey_id", table_name="outbound_shipments", schema=WMS_SCHEMA)
    op.drop_constraint(
        "ck_outbound_shipments_version_positive",
        "outbound_shipments",
        schema=WMS_SCHEMA,
        type_="check",
    )
    op.drop_constraint(
        "ck_outbound_shipments_delivery_window_order",
        "outbound_shipments",
        schema=WMS_SCHEMA,
        type_="check",
    )
    op.drop_constraint(
        "ck_outbound_shipments_delivery_sequence_positive",
        "outbound_shipments",
        schema=WMS_SCHEMA,
        type_="check",
    )
    op.drop_constraint(
        "fk_outbound_shipments_journey_id",
        "outbound_shipments",
        schema=WMS_SCHEMA,
        type_="foreignkey",
    )
    for column_name in (
        "version",
        "released_at",
        "planned_at",
        "delivery_window_end",
        "delivery_window_start",
        "delivery_address",
        "consignee_name",
        "delivery_sequence",
        "consignment_reference",
        "journey_id",
    ):
        op.drop_column("outbound_shipments", column_name, schema=WMS_SCHEMA)

    op.drop_index("ix_wms_journeys_dock_location_id", table_name="journeys", schema=WMS_SCHEMA)
    op.drop_index("ix_wms_journeys_planned_departure", table_name="journeys", schema=WMS_SCHEMA)
    op.drop_index("ix_wms_journeys_status", table_name="journeys", schema=WMS_SCHEMA)
    op.drop_table("journeys", schema=WMS_SCHEMA)
