from alembic import op
import sqlalchemy as sa

revision = 'a5c43d9f861a'
down_revision = '9b321c5d90f3'
branch_labels = None
depends_on = None

def upgrade():
    op.add_column('allocation_queue', sa.Column('allocation_template_id', sa.BigInteger(), nullable=True))
    op.add_column('allocation_queue', sa.Column('allocation_type', sa.Text(), nullable=True))
    op.create_foreign_key(
        'fk_allocation_queue_template',
        'allocation_queue',
        'allocation_templates',
        ['allocation_template_id'],
        ['id']
    )


def downgrade():
    op.drop_constraint('fk_allocation_queue_template', 'allocation_queue', type_='foreignkey')
    op.drop_column('allocation_queue', 'allocation_type')
    op.drop_column('allocation_queue', 'allocation_template_id') 