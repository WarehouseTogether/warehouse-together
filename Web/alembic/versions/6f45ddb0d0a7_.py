"""empty message

Revision ID: 6f45ddb0d0a7
Revises: 961f993e144f
Create Date: 2025-04-20 22:40:24.069725

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '6f45ddb0d0a7'
down_revision = '961f993e144f'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1) Drop FKs referencing zones.id
    op.drop_constraint('area_zones_zone_id_fkey', 'area_zones', type_='foreignkey')
    op.drop_constraint('locations_zone_id_fkey', 'locations', type_='foreignkey')

    # 2) Alter zones.id → TEXT (keep the default sequence)
    op.alter_column(
        'zones', 'id',
        existing_type=sa.INTEGER(),
        type_=sa.Text(),
        postgresql_using='id::text',
        existing_nullable=False,
        existing_server_default=sa.text("nextval('zones_id_seq'::regclass)")
    )

    # 3) Alter referencing columns with explicit casts
    op.alter_column(
        'area_zones', 'zone_id',
        existing_type=sa.INTEGER(),
        type_=sa.Text(),
        postgresql_using='zone_id::text',
        existing_nullable=False
    )
    op.alter_column(
        'locations', 'zone_id',
        existing_type=sa.INTEGER(),
        type_=sa.Text(),
        postgresql_using='zone_id::text',
        existing_nullable=True
    )

    # 4) Drop columns you no longer need
    op.drop_column('zones', 'name')
    op.drop_constraint('task_header_wave_id_fkey', 'task_header', type_='foreignkey')
    op.drop_column('task_header', 'wave_id')

    # 5) Re-create the FKs now that the types match
    op.create_foreign_key(
        'area_zones_zone_id_fkey',
        'area_zones', 'zones',
        ['zone_id'], ['id'],
    )
    op.create_foreign_key(
        'locations_zone_id_fkey',
        'locations', 'zones',
        ['zone_id'], ['id'],
    )


def downgrade() -> None:
    # 1) Drop the new FKs
    op.drop_constraint('area_zones_zone_id_fkey', 'area_zones', type_='foreignkey')
    op.drop_constraint('locations_zone_id_fkey', 'locations', type_='foreignkey')

    # 2) Re‐add the dropped columns
    op.add_column('zones', sa.Column('name', sa.Text(), nullable=True))
    op.add_column('task_header', sa.Column('wave_id', sa.Text(), nullable=True))
    op.create_foreign_key(
        'task_header_wave_id_fkey',
        'task_header', 'waves',
        ['wave_id'], ['name'],
    )

    # 3) Revert the column types, casting back to integer
    op.alter_column(
        'locations', 'zone_id',
        existing_type=sa.Text(),
        type_=sa.Integer(),
        postgresql_using='zone_id::integer',
        existing_nullable=True
    )
    op.alter_column(
        'area_zones', 'zone_id',
        existing_type=sa.Text(),
        type_=sa.Integer(),
        postgresql_using='zone_id::integer',
        existing_nullable=False
    )
    op.alter_column(
        'zones', 'id',
        existing_type=sa.Text(),
        type_=sa.Integer(),
        postgresql_using='id::integer',
        existing_nullable=False,
        existing_server_default=sa.text("nextval('zones_id_seq'::regclass)")
    )

    # 4) Re-create the original FKs
    op.create_foreign_key(
        'area_zones_zone_id_fkey',
        'area_zones', 'zones',
        ['zone_id'], ['id'],
    )
    op.create_foreign_key(
        'locations_zone_id_fkey',
        'locations', 'zones',
        ['zone_id'], ['id'],
    )
