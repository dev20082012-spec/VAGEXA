"""Allow a correction to insert a second evidence row for the same object.

Revision ID: 20261219_0015
Revises: 20261219_0014
"""

from alembic import op

revision = "20261219_0015"
down_revision = "20261219_0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE evidence_records
          DROP CONSTRAINT IF EXISTS evidence_records_case_id_kind_object_id_key;
        CREATE INDEX IF NOT EXISTS evidence_records_object
          ON evidence_records (case_id, kind, object_id, created_at);
        CREATE UNIQUE INDEX IF NOT EXISTS evidence_records_one_superseder
          ON evidence_records (supersedes_id)
          WHERE supersedes_id IS NOT NULL;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS evidence_records_one_superseder;
        DROP INDEX IF EXISTS evidence_records_object;
        ALTER TABLE evidence_records
          ADD CONSTRAINT evidence_records_case_id_kind_object_id_key
          UNIQUE (case_id, kind, object_id);
        """
    )
