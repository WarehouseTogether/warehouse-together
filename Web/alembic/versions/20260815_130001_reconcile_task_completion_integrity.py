"""reconcile task completion facts and enforce terminal invariants

Revision ID: 20260815_130001
Revises: 20260815_120001
Create Date: 2026-08-15 13:00:01

The historical repair is deliberately conservative.  Quantity is copied only
when a completed detail has a planned quantity, completion time is derived
from existing creation/assignment timestamps, and contradictory headers are
reopened.  Anything without sufficient evidence aborts the migration before
the new checks are installed.
"""

from alembic import op
import sqlalchemy as sa


revision = "20260815_130001"
down_revision = "20260815_120001"
branch_labels = None
depends_on = None

SCHEMA = "wms"
HEADER = "task_header"
DETAIL = "task_detail"
HEADER_COMPLETION_CHECK = "ck_task_header_complete_requires_completed_at"
DETAIL_QUANTITY_CHECK = "ck_task_detail_complete_requires_actual_quantity"
RECONCILIATION_NOTE = "[task-integrity-reconciliation 2026-08-15]"


def _inspector():
    return sa.inspect(op.get_bind())


def _table_exists(table_name: str) -> bool:
    return _inspector().has_table(table_name, schema=SCHEMA)


def _check_exists(table_name: str, constraint_name: str) -> bool:
    if not _table_exists(table_name):
        return False
    return any(
        constraint.get("name") == constraint_name
        for constraint in _inspector().get_check_constraints(table_name, schema=SCHEMA)
    )


def _append_note(column, note: str):
    return sa.case(
        (column.is_(None), sa.literal(note)),
        else_=column + sa.literal("\n") + sa.literal(note),
    )


def _ids(conn, statement):
    return [row[0] for row in conn.execute(statement).all()]


def upgrade() -> None:
    if not _table_exists(HEADER) or not _table_exists(DETAIL):
        return

    conn = op.get_bind()
    headers = sa.table(
        HEADER,
        sa.column("id", sa.BigInteger),
        sa.column("status", sa.String),
        sa.column("creation_date", sa.DateTime(timezone=True)),
        sa.column("assigned_at", sa.DateTime(timezone=True)),
        sa.column("completed_at", sa.DateTime(timezone=True)),
        sa.column("notes", sa.Text),
        schema=SCHEMA,
    )
    details = sa.table(
        DETAIL,
        sa.column("id", sa.BigInteger),
        sa.column("task_header_id", sa.BigInteger),
        sa.column("status", sa.String),
        sa.column("planned_quantity", sa.Numeric),
        sa.column("actual_quantity", sa.Numeric),
        schema=SCHEMA,
    )

    # A completed detail without planned quantity has no deterministic actual
    # quantity.  Leave it for an operator rather than guessing.
    unresolved_quantity = _ids(
        conn,
        sa.select(details.c.id).where(
            details.c.status == "COMPLETE",
            details.c.actual_quantity.is_(None),
            details.c.planned_quantity.is_(None),
        ),
    )
    if unresolved_quantity:
        raise RuntimeError(
            "Cannot reconcile completed task details without planned quantity: "
            f"{unresolved_quantity[:20]}"
        )

    # All known quantity-bearing historical completions have a planned
    # quantity.  Preserve that execution fact as the actual quantity.
    completed_detail_ids = _ids(
        conn,
        sa.select(details.c.id).where(
            details.c.status == "COMPLETE",
            details.c.actual_quantity.is_(None),
            details.c.planned_quantity.is_not(None),
        ),
    )
    if completed_detail_ids:
        conn.execute(
            sa.update(details)
            .where(details.c.id.in_(completed_detail_ids))
            .values(actual_quantity=details.c.planned_quantity)
        )
        affected_headers = _ids(
            conn,
            sa.select(details.c.task_header_id).where(
                details.c.id.in_(completed_detail_ids),
            ).distinct(),
        )
        if affected_headers:
            conn.execute(
                sa.update(headers)
                .where(headers.c.id.in_(affected_headers))
                .values(
                    notes=_append_note(
                        headers.c.notes,
                        f"{RECONCILIATION_NOTE} actual_quantity copied from planned_quantity",
                    )
                )
            )

    # A missing completion timestamp is recoverable from creation/assignment
    # chronology.  If both are absent, fail before constraints are added.
    unresolved_completion_time = _ids(
        conn,
        sa.select(headers.c.id).where(
            headers.c.status == "COMPLETE",
            headers.c.completed_at.is_(None),
            headers.c.creation_date.is_(None),
            headers.c.assigned_at.is_(None),
        ),
    )
    if unresolved_completion_time:
        raise RuntimeError(
            "Cannot reconcile completed task headers without a creation or assignment time: "
            f"{unresolved_completion_time[:20]}"
        )

    completion_time = sa.case(
        (
            headers.c.assigned_at.is_not(None)
            & (
                headers.c.creation_date.is_(None)
                | (headers.c.assigned_at > headers.c.creation_date)
            ),
            headers.c.assigned_at,
        ),
        else_=headers.c.creation_date,
    )
    missing_completion_ids = _ids(
        conn,
        sa.select(headers.c.id).where(
            headers.c.status == "COMPLETE",
            headers.c.completed_at.is_(None),
        ),
    )
    if missing_completion_ids:
        conn.execute(
            sa.update(headers)
            .where(headers.c.id.in_(missing_completion_ids))
            .values(
                completed_at=completion_time,
                notes=_append_note(
                    headers.c.notes,
                    f"{RECONCILIATION_NOTE} completed_at derived from creation/assignment",
                ),
            )
        )

    # A terminal header with open work is contradictory.  Reopen it based on
    # the child state, retaining any user/equipment attribution for review.
    terminal_detail_statuses = ("COMPLETE", "CANCELLED", "SHORT")
    open_rows = conn.execute(
        sa.select(headers.c.id, details.c.status)
        .select_from(headers.join(details, details.c.task_header_id == headers.c.id))
        .where(
            headers.c.status == "COMPLETE",
            details.c.status.not_in(terminal_detail_statuses),
        )
    ).all()
    allowed_open_statuses = {"PLANNED", "RELEASED", "ASSIGNED", "IN_PROGRESS", "IN PROGRESS", "PARTIAL"}
    by_header = {}
    for header_id, detail_status in open_rows:
        normalized = str(detail_status or "").strip().upper()
        if normalized not in allowed_open_statuses:
            raise RuntimeError(
                f"Cannot deterministically reopen task header {header_id}; "
                f"unknown open detail status {detail_status!r}"
            )
        by_header.setdefault(header_id, []).append(normalized)

    for header_id, statuses in by_header.items():
        reopened_status = "IN_PROGRESS" if any(
            status in {"ASSIGNED", "IN_PROGRESS", "IN PROGRESS", "PARTIAL"}
            for status in statuses
        ) else "RELEASED"
        conn.execute(
            sa.update(headers)
            .where(headers.c.id == header_id)
            .values(
                status=reopened_status,
                completed_at=None,
                notes=_append_note(
                    headers.c.notes,
                    f"{RECONCILIATION_NOTE} reopened due to open detail ({reopened_status})",
                ),
            )
        )

    # Normalize historical naive-UTC values that landed before creation after
    # PostgreSQL converted them as local time.  Creation is the safe lower
    # bound; rows without it remain untouched because they are not provable.
    before_creation_ids = _ids(
        conn,
        sa.select(headers.c.id).where(
            headers.c.status == "COMPLETE",
            headers.c.completed_at.is_not(None),
            headers.c.creation_date.is_not(None),
            headers.c.completed_at < headers.c.creation_date,
        ),
    )
    if before_creation_ids:
        conn.execute(
            sa.update(headers)
            .where(headers.c.id.in_(before_creation_ids))
            .values(
                completed_at=headers.c.creation_date,
                notes=_append_note(
                    headers.c.notes,
                    f"{RECONCILIATION_NOTE} completed_at normalized to creation_date",
                ),
            )
        )

    if not _check_exists(HEADER, HEADER_COMPLETION_CHECK):
        op.create_check_constraint(
            HEADER_COMPLETION_CHECK,
            HEADER,
            "status <> 'COMPLETE' OR completed_at IS NOT NULL",
            schema=SCHEMA,
        )
    if not _check_exists(DETAIL, DETAIL_QUANTITY_CHECK):
        op.create_check_constraint(
            DETAIL_QUANTITY_CHECK,
            DETAIL,
            "status <> 'COMPLETE' OR actual_quantity IS NOT NULL",
            schema=SCHEMA,
        )


def downgrade() -> None:
    if _check_exists(DETAIL, DETAIL_QUANTITY_CHECK):
        op.drop_constraint(DETAIL_QUANTITY_CHECK, DETAIL, schema=SCHEMA, type_="check")
    if _check_exists(HEADER, HEADER_COMPLETION_CHECK):
        op.drop_constraint(HEADER_COMPLETION_CHECK, HEADER, schema=SCHEMA, type_="check")
