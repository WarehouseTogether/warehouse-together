"""add_page_views

Revision ID: 20260301_100001
Revises: 1e5f9b6e4d2a, 20260207_163107, 20260222_130001, a1b2c3d4e5f6, c2786b8ffadf, c9ff5b5b469b
Create Date: 2026-03-01 10:00:01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '20260301_100001'
down_revision: Union[str, None] = (
    '1e5f9b6e4d2a',
    '20260207_163107',
    '20260222_130001',
    'a1b2c3d4e5f6',
    'c2786b8ffadf',
    'c9ff5b5b469b',
)
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if inspector.has_table('page_views', schema='engine'):
        return

    op.create_table(
        'page_views',
        sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('page_id', sa.BigInteger(), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('scope', sa.String(length=16), nullable=False, server_default='USER'),
        sa.Column('owner_user_id', sa.Integer(), nullable=True),
        sa.Column('is_default', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('state_json', postgresql.JSON(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::json")),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('CURRENT_TIMESTAMP')),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('CURRENT_TIMESTAMP')),
        sa.CheckConstraint("scope IN ('GLOBAL', 'USER')", name='ck_page_views_scope'),
        sa.CheckConstraint(
            "(scope = 'GLOBAL' AND owner_user_id IS NULL) OR (scope = 'USER' AND owner_user_id IS NOT NULL)",
            name='ck_page_views_scope_owner',
        ),
        sa.ForeignKeyConstraint(['owner_user_id'], ['user.id']),
        sa.ForeignKeyConstraint(['page_id'], ['engine.pages.id']),
        sa.PrimaryKeyConstraint('id'),
        schema='engine',
    )

    op.create_index('ix_page_views_page_id', 'page_views', ['page_id'], unique=False, schema='engine')
    op.create_index('ix_page_views_owner_user_id', 'page_views', ['owner_user_id'], unique=False, schema='engine')


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table('page_views', schema='engine'):
        return

    existing_indexes = {idx['name'] for idx in inspector.get_indexes('page_views', schema='engine')}
    if 'ix_page_views_owner_user_id' in existing_indexes:
        op.drop_index('ix_page_views_owner_user_id', table_name='page_views', schema='engine')
    if 'ix_page_views_page_id' in existing_indexes:
        op.drop_index('ix_page_views_page_id', table_name='page_views', schema='engine')

    op.drop_table('page_views', schema='engine')
