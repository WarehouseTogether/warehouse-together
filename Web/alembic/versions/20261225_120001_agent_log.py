"""Keep agent conversations, and a log of what each step did.

Adds the empty tables ``engine.agent_log`` and ``engine.agent_conversations``. Locks and duration: none on existing
tables; immediate. Interrupted run: one transaction; retry. Recovery:
``downgrade()`` drops both tables and the conversations in them.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261225_120001"
down_revision = "20261224_120001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "agent_log",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("conversation_id", sa.String(64), nullable=False),
        sa.Column("run_id", sa.String(64)),
        sa.Column("page_name", sa.Text(), nullable=False),
        sa.Column("asked_by", sa.Text()),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("event", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("model", sa.Text()),
        sa.Column("request", sa.Text()),
        sa.Column("reply", sa.Text()),
        sa.Column("calls", JSONB()),
        sa.Column("error", sa.Text()),
        sa.Column("tokens", sa.BigInteger()),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        schema="engine",
    )
    op.create_index("ix_agent_log_conversation", "agent_log", ["conversation_id", "id"], schema="engine")
    op.create_index("ix_agent_log_started_at", "agent_log", ["started_at"], schema="engine")
    op.create_table(
        "agent_conversations",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("page_name", sa.Text(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("asked_by", sa.Text()),
        sa.Column("params", JSONB(), nullable=False),
        sa.Column("state", JSONB(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        schema="engine",
    )
    op.create_index(
        "ix_agent_conversations_owner", "agent_conversations", ["user_id", "page_name", "updated_at"], schema="engine"
    )


def downgrade():
    op.drop_table("agent_conversations", schema="engine")
    op.drop_table("agent_log", schema="engine")
