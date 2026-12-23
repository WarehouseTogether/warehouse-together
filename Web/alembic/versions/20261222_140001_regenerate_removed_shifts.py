"""Let shifts taken off with Remove shifts be generated again from the pattern."""

from pathlib import Path
import re

from alembic import op

revision = "20261222_140001"
down_revision = "20261222_130001"
branch_labels = None
depends_on = None


def previous():
    sql = (Path(__file__).resolve().parents[1] / "sql" / "planning_20261222.sql").read_text()
    return re.search(r"CREATE FUNCTION wms\.planning_cancel_shifts\(.*?END \$\$;", sql, re.S).group(0)


def replace(sql):
    op.get_bind().exec_driver_sql(
        sql.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1), execution_options={"no_parameters": True}
    )


def upgrade():
    # Cancelling one shift on its own still stops the pattern adding it back.
    old = "SET status='CANCELLED'"
    sql = previous()
    assert sql.count(old) == 1
    replace(sql.replace(old, old + ",pattern_assignment_id=NULL,pattern_work_date=NULL"))
    # Names the boxes as the form does.
    op.execute("""COMMENT ON CONSTRAINT planning_complete_cycle ON wms.labour_shift_patterns IS
        'Enter the cycle start date, days in cycle and working days together. Each working day must be within the cycle.'""")


def downgrade():
    replace(previous())
    op.execute("""COMMENT ON CONSTRAINT planning_complete_cycle ON wms.labour_shift_patterns IS
        'Enter the anchor date, cycle length and working days together. Each working day must be within the cycle.'""")
