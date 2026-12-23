from alembic import op
import sqlalchemy as sa

revision = '9b321c5d90f3'
down_revision = '8ef45c1d7a89'
branch_labels = None
depends_on = None

def upgrade():
    op.add_column('allocation_queue', sa.Column('log', sa.Text(), nullable=True))


def downgrade():
    op.drop_column('allocation_queue', 'log') 