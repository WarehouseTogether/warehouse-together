"""align schema names

Revision ID: 7f88b1a03295
Revises: eed86a9cacaa
Create Date: 2026-02-01 10:24:51.997259

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7f88b1a03295'
down_revision: Union[str, None] = 'eed86a9cacaa'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Make alignment idempotent so it can be re-run safely.
    op.execute("DROP INDEX IF EXISTS engine.ux_automation_triggers_trigger_name")
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_constraint
                WHERE conname = 'ux_automation_triggers_trigger_name'
            ) THEN
                ALTER TABLE engine.automation_triggers
                    ADD CONSTRAINT ux_automation_triggers_trigger_name UNIQUE (trigger_name);
            END IF;
        END $$;
        """
    )

    op.execute("ALTER TABLE engine.handset_processes DROP CONSTRAINT IF EXISTS handset_processes_process_key_key")
    op.execute("DROP INDEX IF EXISTS engine.ix_handset_processes_process_key")
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_engine_handset_processes_process_key "
        "ON engine.handset_processes (process_key)"
    )

    op.execute("DROP INDEX IF EXISTS wms.ix_allocation_queue_status")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_wms_allocation_queue_status "
        "ON wms.allocation_queue (status)"
    )

    op.execute("DROP INDEX IF EXISTS wms.ix_containers_location_id")
    op.execute("DROP INDEX IF EXISTS wms.ix_containers_parent_container_id")
    op.execute("DROP INDEX IF EXISTS wms.ix_containers_type_id")
    op.execute("DROP INDEX IF EXISTS wms.ix_containers_type_location")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_wms_containers_parent_container_id "
        "ON wms.containers (parent_container_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_wms_containers_type_id "
        "ON wms.containers (type_id)"
    )
    op.execute("ALTER TABLE wms.containers DROP CONSTRAINT IF EXISTS containers_location_id_fkey")
    op.execute("ALTER TABLE wms.containers DROP COLUMN IF EXISTS location_id")

    op.execute("DROP INDEX IF EXISTS wms.ix_inventory_container_id")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_wms_inventory_container_id "
        "ON wms.inventory (container_id)"
    )

    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_task_header_container_id "
        "ON wms.task_header (container_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_task_header_equipment_id "
        "ON wms.task_header (equipment_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_task_header_status_priority "
        "ON wms.task_header (status, priority)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_task_header_user_id "
        "ON wms.task_header (user_id)"
    )

    op.execute("DROP INDEX IF EXISTS wms.ix_waves_status")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_wms_waves_status "
        "ON wms.waves (status)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS wms.ix_wms_waves_status")
    op.execute("CREATE INDEX IF NOT EXISTS ix_waves_status ON wms.waves (status)")

    op.execute("DROP INDEX IF EXISTS wms.ix_task_header_user_id")
    op.execute("DROP INDEX IF EXISTS wms.ix_task_header_status_priority")
    op.execute("DROP INDEX IF EXISTS wms.ix_task_header_equipment_id")
    op.execute("DROP INDEX IF EXISTS wms.ix_task_header_container_id")

    op.execute("DROP INDEX IF EXISTS wms.ix_wms_inventory_container_id")
    op.execute("CREATE INDEX IF NOT EXISTS ix_inventory_container_id ON wms.inventory (container_id)")

    op.execute("ALTER TABLE wms.containers ADD COLUMN IF NOT EXISTS location_id TEXT")
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_constraint
                WHERE conname = 'containers_location_id_fkey'
            ) THEN
                ALTER TABLE wms.containers
                    ADD CONSTRAINT containers_location_id_fkey
                    FOREIGN KEY (location_id) REFERENCES wms.locations (id);
            END IF;
        END $$;
        """
    )
    op.execute("DROP INDEX IF EXISTS wms.ix_wms_containers_type_id")
    op.execute("DROP INDEX IF EXISTS wms.ix_wms_containers_parent_container_id")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_containers_type_location "
        "ON wms.containers (type_id, location_id)"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_containers_type_id ON wms.containers (type_id)")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_containers_parent_container_id "
        "ON wms.containers (parent_container_id)"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_containers_location_id ON wms.containers (location_id)")

    op.execute("DROP INDEX IF EXISTS wms.ix_wms_allocation_queue_status")
    op.execute("CREATE INDEX IF NOT EXISTS ix_allocation_queue_status ON wms.allocation_queue (status)")

    op.execute("DROP INDEX IF EXISTS engine.ix_engine_handset_processes_process_key")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_handset_processes_process_key "
        "ON engine.handset_processes (process_key)"
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_constraint
                WHERE conname = 'handset_processes_process_key_key'
            ) THEN
                ALTER TABLE engine.handset_processes
                    ADD CONSTRAINT handset_processes_process_key_key UNIQUE (process_key);
            END IF;
        END $$;
        """
    )

    op.execute("ALTER TABLE engine.automation_triggers DROP CONSTRAINT IF EXISTS ux_automation_triggers_trigger_name")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ux_automation_triggers_trigger_name "
        "ON engine.automation_triggers (trigger_name)"
    )
