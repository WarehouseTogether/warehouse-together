"""Add auto-calculate cube trigger for container_types

Revision ID: cf6ff6f9b6f8
Revises: 98cbe7a9ee31
Create Date: 2025-10-05 23:48:17.241877

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'cf6ff6f9b6f8'
down_revision: Union[str, None] = '98cbe7a9ee31'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create a trigger function to auto-calculate cube when dimensions are set
    op.execute("""
        CREATE OR REPLACE FUNCTION calculate_container_type_cube()
        RETURNS TRIGGER AS $$
        BEGIN
            -- Only auto-calculate if cube is NULL and all dimensions are present
            IF NEW.cube IS NULL AND NEW.length IS NOT NULL AND NEW.width IS NOT NULL AND NEW.height IS NOT NULL THEN
                NEW.cube := NEW.length * NEW.width * NEW.height;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """)
    
    # Create trigger on INSERT and UPDATE
    op.execute("""
        CREATE TRIGGER container_type_cube_trigger
        BEFORE INSERT OR UPDATE ON container_types
        FOR EACH ROW
        EXECUTE FUNCTION calculate_container_type_cube();
    """)


def downgrade() -> None:
    # Drop the trigger
    op.execute("DROP TRIGGER IF EXISTS container_type_cube_trigger ON container_types;")
    
    # Drop the function
    op.execute("DROP FUNCTION IF EXISTS calculate_container_type_cube();")

