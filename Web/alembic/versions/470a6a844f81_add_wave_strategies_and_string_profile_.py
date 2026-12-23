"""add_wave_strategies_and_string_profile_ids

Revision ID: 470a6a844f81
Revises: 9eeadad74e42
Create Date: 2026-02-08 19:31:05.259812

"""
import re
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '470a6a844f81'
down_revision: Union[str, None] = '9eeadad74e42'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _slugify(s: str) -> str:
    """Normalize to safe id: lower, non-alphanumeric to underscore."""
    if not s:
        return ""
    s = re.sub(r"[^a-z0-9]+", "_", s.lower().strip())
    return s.strip("_") or ""


def upgrade() -> None:
    conn = op.get_bind()
    # 1. Create wave_strategies table and insert default (idempotent for re-runs)
    if not conn.execute(sa.text(
        "SELECT 1 FROM information_schema.tables WHERE table_schema = 'wms' AND table_name = 'wave_strategies'"
    )).scalar():
        op.create_table(
            'wave_strategies',
            sa.Column('id', sa.String(100), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('active', sa.Boolean(), nullable=True, server_default=sa.true()),
            sa.Column('created_by', sa.Integer(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.Column('updated_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['created_by'], ['user.id']),
            sa.PrimaryKeyConstraint('id'),
            schema='wms',
        )
    op.execute(
        "INSERT INTO wms.wave_strategies (id, description, active) VALUES ('default', 'Default wave execution strategy', true) ON CONFLICT (id) DO NOTHING"
    )

    # 2. Add temporary id_new to wave_profiles and backfill from name
    op.add_column(
        'wave_profiles',
        sa.Column('id_new', sa.String(100), nullable=True),
        schema='wms',
    )
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, name FROM wms.wave_profiles")).fetchall()
    seen: dict[str, int] = {}
    for (old_id, name) in rows:
        raw = (name or "").strip() or f"profile_{old_id}"
        slug = _slugify(raw) or f"profile_{old_id}"
        if slug in seen:
            seen[slug] += 1
            slug = f"{slug}_{seen[slug]}"
        else:
            seen[slug] = 1
        conn.execute(sa.text("UPDATE wms.wave_profiles SET id_new = :sid WHERE id = :oid"), {"sid": slug, "oid": old_id})
    op.alter_column(
        'wave_profiles', 'id_new',
        existing_type=sa.String(100),
        nullable=False,
        schema='wms',
    )

    # 3. Add waves.wave_profile_id_new and backfill from profile id_new
    op.add_column(
        'waves',
        sa.Column('wave_profile_id_new', sa.String(100), nullable=True),
        schema='wms',
    )
    op.execute(
        """
        UPDATE wms.waves w
        SET wave_profile_id_new = wp.id_new
        FROM wms.wave_profiles wp
        WHERE w.wave_profile_id = wp.id
        """
    )

    # 4. Drop FK from waves to wave_profiles
    op.drop_constraint(
        'waves_wave_profile_id_fkey',
        'waves',
        type_='foreignkey',
        schema='wms',
    )

    # 5. Replace wave_profiles.id with string id
    op.drop_constraint('wave_profiles_pkey', 'wave_profiles', type_='primary', schema='wms')
    op.drop_column('wave_profiles', 'id', schema='wms')
    op.alter_column(
        'wave_profiles', 'id_new',
        new_column_name='id',
        existing_type=sa.String(100),
        schema='wms',
    )
    op.create_primary_key('wave_profiles_pkey', 'wave_profiles', ['id'], schema='wms')

    # 6. Add wave_strategy_id to wave_profiles
    op.add_column(
        'wave_profiles',
        sa.Column('wave_strategy_id', sa.String(100), nullable=True),
        schema='wms',
    )
    op.execute("UPDATE wms.wave_profiles SET wave_strategy_id = 'default'")
    op.alter_column(
        'wave_profiles', 'wave_strategy_id',
        existing_type=sa.String(100),
        nullable=False,
        schema='wms',
    )
    op.create_foreign_key(
        'wave_profiles_wave_strategy_id_fkey',
        'wave_profiles', 'wave_strategies',
        ['wave_strategy_id'], ['id'],
        source_schema='wms', referent_schema='wms',
    )

    # 7. Drop name from wave_profiles
    op.drop_column('wave_profiles', 'name', schema='wms')

    # 8. Replace waves.wave_profile_id with string column
    op.drop_column('waves', 'wave_profile_id', schema='wms')
    op.alter_column(
        'waves', 'wave_profile_id_new',
        new_column_name='wave_profile_id',
        existing_type=sa.String(100),
        schema='wms',
    )
    op.create_foreign_key(
        'waves_wave_profile_id_fkey',
        'waves', 'wave_profiles',
        ['wave_profile_id'], ['id'],
        source_schema='wms', referent_schema='wms',
    )

    # 9. Add wave_strategy_id to waves (snapshot) and backfill
    op.add_column(
        'waves',
        sa.Column('wave_strategy_id', sa.String(100), nullable=True),
        schema='wms',
    )
    op.execute(
        """
        UPDATE wms.waves w
        SET wave_strategy_id = wp.wave_strategy_id
        FROM wms.wave_profiles wp
        WHERE w.wave_profile_id = wp.id
        """
    )
    op.create_foreign_key(
        'waves_wave_strategy_id_fkey',
        'waves', 'wave_strategies',
        ['wave_strategy_id'], ['id'],
        source_schema='wms', referent_schema='wms',
    )


def downgrade() -> None:
    raise NotImplementedError(
        "Downgrade not supported: wave_profiles.id and waves.wave_profile_id were converted to string IDs; "
        "reverting would require a backup of the previous numeric IDs."
    )
