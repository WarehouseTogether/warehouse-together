"""Planning for daily use: shift patterns, copied weeks, expected collections and time recording.

Replaces planning functions and views, adds one table, five nullable or
defaulted columns and seven indexes. Locks and duration: the index on
``wms.orders`` is partial and covers open orders only, but building it reads
the whole table once. Interrupted run: one transaction; retry. Recovery:
``downgrade()`` removes the additions and restores the previous functions.
"""

import re
from pathlib import Path

from alembic import op

revision = "20261222_120001"
down_revision = "20261221_120001"
branch_labels = None
depends_on = None

SQL = Path(__file__).resolve().parents[1] / "sql"


def _run(sql):
    op.get_bind().exec_driver_sql(sql, execution_options={"no_parameters": True})


def upgrade():
    _run((SQL / "planning_20261222.sql").read_text())


def downgrade():
    # Shift patterns, dispatch times and who recorded each entry are removed.
    # Shifts built from a pattern and all recorded time are kept.
    _run("""
        DROP TRIGGER planning_past_rota ON wms.labour_shifts;
        DROP TRIGGER planning_past_rota ON wms.labour_shift_blocks;
        DROP FUNCTION wms.planning_past_rota_changed();
        DROP TRIGGER planning_shift_moved ON wms.labour_shifts;
        DROP TRIGGER planning_shift ON wms.labour_shifts;
        CREATE TRIGGER planning_shift BEFORE UPDATE ON wms.labour_shifts FOR EACH ROW EXECUTE FUNCTION wms.check_planning_block();
        DROP FUNCTION wms.planning_shift_moved(), wms.planning_assign(integer,timestamptz,timestamptz,text,text);
        DROP FUNCTION wms.planning_build_rota(text,integer,text,date,date,integer[]), wms.planning_copy_week(date,date,integer,text);
        DROP FUNCTION wms.planning_shift_conflict(integer,timestamptz,timestamptz), wms.planning_notes(text[]);
        DROP FUNCTION wms.planning_rota_checks(date,date), wms.planning_cover(text,timestamptz,timestamptz);
        DROP FUNCTION wms.planning_generate(date,integer,numeric,boolean), wms.planning_staffing(date,integer,numeric);
        DROP FUNCTION wms.planning_deadlines(date), wms.planning_help_text(integer,integer,timestamptz),
            wms.planning_extra_people(timestamptz,integer[],numeric[],numeric[],numeric[],timestamptz[],timestamptz[],numeric[],numeric[]),
            wms.planning_change_shift(bigint,text,integer,timestamptz,timestamptz,text), wms.planning_interval_capacity(timestamptz,timestamptz);
        DROP FUNCTION wms.planning_expected(date,date), wms.planning_order_minutes(text,date);
        DROP VIEW wms.planning_backlog;
        DROP FUNCTION wms.planning_dispatch(timestamptz,time,time,boolean);
        DROP FUNCTION wms.planning_closed(date), wms.planning_refuse(text), wms.planning_time_of(text,time), wms.planning_cancel_shifts(integer,text,date,date);
        DROP INDEX wms.order_forecast_date;
        DROP FUNCTION wms.planning_productivity(date,date), wms.planning_reverse_credit(bigint,integer);
        DROP FUNCTION wms.planning_clock(integer,text,text,timestamptz,integer), wms.planning_void_session(text,integer);
        DROP FUNCTION wms.planning_add_time(integer,text,timestamptz,timestamptz,integer);
        ALTER TABLE wms.labour_shifts DROP CONSTRAINT labour_shifts_length;
        DROP VIEW wms.planning_sessions;
        DROP TABLE wms.labour_shift_patterns;
        DROP FUNCTION wms.planning_check_pattern();
        ALTER TABLE wms.order_types DROP COLUMN order_cutoff, DROP COLUMN dispatch_time, DROP COLUMN weekend_dispatch;
        ALTER TABLE wms.user_activity_log DROP COLUMN recorded_by, DROP COLUMN recorded_at;
        DROP INDEX wms.user_activity_log_sessions, wms.labour_shifts_time, wms.labour_shifts_person, wms.labour_shift_blocks_shift,
            wms.labour_shift_blocks_time, wms.labour_absences_person, wms.planning_open_orders;
    """)
    previous = (SQL / "planning_20261221.sql").read_text()
    functions = {
        match.group(1): match.group(0) for match in re.finditer(r"CREATE FUNCTION wms\.(\w+)\(.*?\$\$;", previous, re.S)
    }
    view = re.search(r"CREATE VIEW wms\.planning_backlog AS.*?;", previous, re.S).group(0)
    for name in (
        "check_planning_block", "planning_performed_activity", "planning_pick_progress", "planning_carton_closed",
        "planning_split",
        "planning_check_forecast", "planning_generate", "planning_available", "planning_demand", "planning_clock",
        "planning_productivity", "planning_interval_capacity", "planning_deadlines", "planning_reverse_credit",
    ):
        _run(functions[name].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1))
    _run(view)
    _run("DROP FUNCTION wms.planning_history(date), wms.planning_name(integer), wms.planning_time_limit(integer,timestamptz)")
