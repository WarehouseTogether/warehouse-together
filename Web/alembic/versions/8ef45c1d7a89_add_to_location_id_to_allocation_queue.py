from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = '8ef45c1d7a89'
down_revision = 'fdc9afe44eb4'  # Replace with the current HEAD in your repo
branch_labels = None
depends_on = None

def upgrade():
    op.add_column('allocation_queue', sa.Column('to_location_id', sa.Text(), nullable=True))
    # Optionally add a foreign-key constraint (uncomment if desired and supported):
    # op.create_foreign_key(
    #     'fk_allocation_queue_to_location',
    #     'allocation_queue',
    #     'locations',
    #     ['to_location_id'],
    #     ['id'],
    # )


def downgrade():
    # If you created a FK above, drop it first.
    # op.drop_constraint('fk_allocation_queue_to_location', 'allocation_queue', type_='foreignkey')
    op.drop_column('allocation_queue', 'to_location_id') 