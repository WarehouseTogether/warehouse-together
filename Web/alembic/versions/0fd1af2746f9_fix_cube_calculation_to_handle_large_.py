"""Fix cube calculation to handle large values

Revision ID: 0fd1af2746f9
Revises: cf6ff6f9b6f8
Create Date: 2025-10-05 23:49:36.770570

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0fd1af2746f9'
down_revision: Union[str, None] = 'cf6ff6f9b6f8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Replace the trigger function with one that casts to BIGINT to avoid overflow
    op.execute("""
        CREATE OR REPLACE FUNCTION calculate_container_type_cube()
        RETURNS TRIGGER AS $$
        BEGIN
            -- Only auto-calculate if cube is NULL and all dimensions are present
            -- Cast to BIGINT to prevent integer overflow
            IF NEW.cube IS NULL AND NEW.length IS NOT NULL AND NEW.width IS NOT NULL AND NEW.height IS NOT NULL THEN
                NEW.cube := (NEW.length::BIGINT * NEW.width::BIGINT * NEW.height::BIGINT);
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """)


def downgrade() -> None:
    # Revert to the original function (which had the overflow issue)
    op.execute("""
        CREATE OR REPLACE FUNCTION calculate_container_type_cube()
        RETURNS TRIGGER AS $$
        BEGIN
            IF NEW.cube IS NULL AND NEW.length IS NOT NULL AND NEW.width IS NOT NULL AND NEW.height IS NOT NULL THEN
                NEW.cube := NEW.length * NEW.width * NEW.height;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """)

