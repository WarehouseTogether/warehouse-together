"""Let a wave profile allocate, cluster and release its waves automatically.

Adds five boolean columns, all off, so existing profiles and waves keep their
manual steps. Locks and duration: brief exclusive locks on ``wms.wave_profiles``
and ``wms.waves``; a constant default does not rewrite the rows. Interrupted
run: one transaction; retry. Recovery: ``downgrade()`` removes the columns.
"""

from alembic import op
import sqlalchemy as sa

revision = "20261224_120001"
down_revision = "20261223_140001"
branch_labels = None
depends_on = None

COLUMNS = (
    ("wave_profiles", "auto_allocate"),
    ("wave_profiles", "auto_cluster"),
    ("wave_profiles", "auto_release"),
    ("waves", "auto_cluster"),
    ("waves", "auto_release"),
)


def upgrade():
    for table, name in COLUMNS:
        op.add_column(
            table, sa.Column(name, sa.Boolean(), nullable=False, server_default=sa.text("false")), schema="wms"
        )


def downgrade():
    for table, name in reversed(COLUMNS):
        op.drop_column(table, name, schema="wms")
