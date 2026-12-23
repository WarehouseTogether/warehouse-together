"""Effective-dated employee rotations on existing shift templates."""

from pathlib import Path

from alembic import op

revision = "20261222_130001"
down_revision = "20261222_120001"
branch_labels = None
depends_on = None


def upgrade():
    sql = Path(__file__).resolve().parents[1] / "sql" / "planning_rotations.sql"
    op.get_bind().exec_driver_sql(sql.read_text(), execution_options={"no_parameters": True})


def downgrade():
    op.execute("""
        DROP TRIGGER IF EXISTS planning_manual_shift ON wms.labour_shifts;
        DROP TRIGGER planning_shift ON wms.labour_shifts;
        CREATE TRIGGER planning_shift BEFORE INSERT OR UPDATE ON wms.labour_shifts
            FOR EACH ROW EXECUTE FUNCTION wms.check_planning_block();
        DROP FUNCTION wms.planning_generate_shifts(date,date,integer,text),
                      wms.planning_pattern_slots(date,date,integer,text);
        ALTER TABLE wms.labour_shifts DROP COLUMN pattern_assignment_id, DROP COLUMN pattern_work_date;
        DROP TABLE wms.user_shift_patterns;
        DROP FUNCTION IF EXISTS wms.planning_check_rotation_assignment();
        ALTER TABLE wms.labour_shift_patterns DROP COLUMN cycle_days, DROP COLUMN anchor_date, DROP COLUMN working_days;
    """)
