"""Planning and labour records, constraints and report queries."""

from pathlib import Path

from alembic import op

revision = "20261221_120001"
down_revision = "20261220_120001"
branch_labels = None
depends_on = None


def install(connection):
    sql = Path(__file__).resolve().parents[1] / "sql" / "planning_20261221.sql"
    connection.exec_driver_sql(sql.read_text(), execution_options={"no_parameters": True})


def upgrade():
    install(op.get_bind())


def downgrade():
    # Downgrading removes planning data. Shared reason codes and the skill
    # dictionary belong to earlier revisions and may have other consumers.
    op.execute("""
        DROP TRIGGER planning_outcome ON engine.warehouse_events;
        DROP TRIGGER planning_carton ON wms.containers;
        DROP TRIGGER planning_pick ON wms.task_detail;
        DROP FUNCTION wms.planning_log_outcome(), wms.planning_carton_closed(), wms.planning_pick_progress();
        DROP FUNCTION wms.planning_deadlines(date), wms.planning_interval_capacity(timestamptz,timestamptz);
        DROP VIEW wms.planning_backlog;
        DROP FUNCTION wms.planning_productivity(date), wms.planning_reverse_credit(bigint);
        DROP FUNCTION wms.planning_clock(integer,text,text), wms.planning_credit(integer,text,text,text,text,numeric);
        DROP FUNCTION IF EXISTS wms.planning_performed_activity(integer,text);
        DROP FUNCTION wms.planning_actor(), wms.planning_set_skill(integer,text,integer);
        DROP FUNCTION wms.planning_generate(date), wms.planning_save_forecast(text,date,timestamptz,integer);
        DROP FUNCTION wms.planning_split(text,date,integer), wms.planning_available(date), wms.planning_demand(date);
        DROP FUNCTION wms.planning_factor(integer,text,date);
        DROP TABLE wms.user_activity_log, wms.order_forecast, wms.labour_absences, wms.labour_shift_blocks;
        DROP FUNCTION wms.planning_check_forecast(), wms.planning_hours(date), wms.planning_check_reason(), wms.planning_immutable_log();
        DROP TABLE wms.labour_shifts, wms.labour_workload_factors, wms.labour_activities, wms.order_types, wms.user_labour_skills, wms.labour_skill_levels;
        DROP FUNCTION wms.check_planning_block();
        DROP INDEX wms.planning_order_arrivals;
        ALTER TABLE public."user" DROP COLUMN team_id, DROP COLUMN contracted_weekly_hours;
        ALTER TABLE wms.labour_skills DROP COLUMN active;
        DROP TABLE wms.labour_teams;
    """)
