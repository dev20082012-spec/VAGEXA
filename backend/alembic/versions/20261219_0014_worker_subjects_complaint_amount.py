"""Keep parse subjects on the source file, and store optional complaint amounts.

Revision ID: 20261219_0014
Revises: 20261219_0013
"""

from alembic import op

revision = "20261219_0014"
down_revision = "20261219_0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE source_files
          ADD COLUMN subject_account text,
          ADD COLUMN subject_ifsc text,
          ADD COLUMN subject_vpa text;

        ALTER TABLE complaints
          ADD COLUMN amount numeric(20, 4),
          ADD COLUMN currency text;

        ALTER TABLE complaints
          ADD CONSTRAINT complaints_amount_currency_check
          CHECK (
            (amount IS NULL AND currency IS NULL)
            OR (amount IS NOT NULL AND amount > 0 AND currency IS NOT NULL AND char_length(currency) = 3)
          );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE complaints DROP CONSTRAINT IF EXISTS complaints_amount_currency_check;
        ALTER TABLE complaints DROP COLUMN IF EXISTS currency;
        ALTER TABLE complaints DROP COLUMN IF EXISTS amount;
        ALTER TABLE source_files DROP COLUMN IF EXISTS subject_vpa;
        ALTER TABLE source_files DROP COLUMN IF EXISTS subject_ifsc;
        ALTER TABLE source_files DROP COLUMN IF EXISTS subject_account;
        """
    )
