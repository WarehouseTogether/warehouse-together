"""Let everyone who can open Manage Wave open the lists it now shows as tabs.

The page catalogue only sets the built-in permission groups, so this copies the
groups a site made itself. The catalogue does the same for the new pop-ups,
which don't exist yet (``access_like`` in the manifest).
"""

from alembic import op

revision = "20261227_120001"
down_revision = "20261225_120001"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        INSERT INTO engine.page_permissions (page_id, role_id)
        SELECT DISTINCT tab.id, granted.role_id
        FROM engine.pages wave
        JOIN engine.page_permissions granted ON granted.page_id = wave.id
        JOIN engine.pages tab ON tab.name IN ('wave_orders', 'wave_lines')
        WHERE wave.name = 'wave_order_selection'
          AND NOT EXISTS (SELECT 1 FROM engine.page_permissions held
                          WHERE held.page_id = tab.id AND held.role_id = granted.role_id)
    """)


def downgrade():
    """The copied permissions can't be told from ones a site gave itself, so they stay."""
