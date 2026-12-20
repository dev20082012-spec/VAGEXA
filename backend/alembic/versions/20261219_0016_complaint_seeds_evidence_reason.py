"""Store confirmed complaint seeds and the reason on an evidence correction.

Revision ID: 20261219_0016
Revises: 20261219_0015
"""

from alembic import op

revision = "20261219_0016"
down_revision = "20261219_0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE evidence_records
          ADD COLUMN IF NOT EXISTS correction_reason text;
        CREATE TABLE IF NOT EXISTS complaint_seeds (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          case_id uuid NOT NULL REFERENCES cases(id),
          complaint_id uuid NOT NULL REFERENCES complaints(id),
          transaction_id uuid NOT NULL REFERENCES transactions(id),
          confirmed_by uuid NOT NULL REFERENCES users(id),
          created_at timestamptz NOT NULL DEFAULT now(),
          UNIQUE (complaint_id, transaction_id)
        );
        CREATE INDEX IF NOT EXISTS complaint_seeds_case
          ON complaint_seeds (case_id, complaint_id);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS complaint_seeds;
        ALTER TABLE evidence_records DROP COLUMN IF EXISTS correction_reason;
        """
    )
