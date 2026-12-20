"""Holder observations, running balances, and statement-scoped source ids.

Revision ID: 20261219_0010
Revises: 20261219_0009

Reprocess inserts a new statement and new transaction rows. A case-wide unique
source_transaction_id would block that append. Holder names and balances stay
on observations and transactions, not on the instrument key.
"""

from alembic import op

revision = "20261219_0010"
down_revision = "20261219_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE account_observations
          ADD COLUMN holder_name_raw text,
          ADD COLUMN bank_name_raw text;

        ALTER TABLE transactions
          ADD COLUMN balance_after numeric(20, 4);

        DROP INDEX IF EXISTS transactions_source_id;
        CREATE UNIQUE INDEX transactions_source_id
          ON transactions (statement_id, source_transaction_id)
          WHERE source_transaction_id IS NOT NULL;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS transactions_source_id;
        CREATE UNIQUE INDEX transactions_source_id
          ON transactions (case_id, source_transaction_id)
          WHERE source_transaction_id IS NOT NULL;

        ALTER TABLE transactions DROP COLUMN IF EXISTS balance_after;
        ALTER TABLE account_observations
          DROP COLUMN IF EXISTS holder_name_raw,
          DROP COLUMN IF EXISTS bank_name_raw;
        """
    )
