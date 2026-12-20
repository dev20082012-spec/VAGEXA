"""Store versioned narration extracts on statement rows.

Revision ID: 20261219_0012
Revises: 20261219_0011
"""

from alembic import op

revision = "20261219_0012"
down_revision = "20261219_0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE transactions
          ADD COLUMN extracted_vpa text,
          ADD COLUMN extracted_utr text,
          ADD COLUMN extractor_version text;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE transactions
          DROP COLUMN IF EXISTS extractor_version,
          DROP COLUMN IF EXISTS extracted_utr,
          DROP COLUMN IF EXISTS extracted_vpa;
        """
    )
