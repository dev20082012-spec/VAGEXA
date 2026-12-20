"""Allow a complaint to be an endpoint of a containment proposal.

Revision ID: 20261219_0013
Revises: 20261219_0012
"""

from alembic import op

revision = "20261219_0013"
down_revision = "20261219_0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE relationships DROP CONSTRAINT relationships_from_kind_check;
        ALTER TABLE relationships ADD CONSTRAINT relationships_from_kind_check
          CHECK (from_kind IN ('account', 'domain', 'ip', 'complaint'));

        ALTER TABLE relationship_support DROP CONSTRAINT relationship_support_object_kind_check;
        ALTER TABLE relationship_support ADD CONSTRAINT relationship_support_object_kind_check
          CHECK (object_kind IN (
            'transaction',
            'dns_observation',
            'hosting_observation',
            'gateway_record',
            'registration_observation',
            'certificate_observation',
            'complaint'
          ));

        ALTER TABLE evidence_records DROP CONSTRAINT evidence_records_kind_check;
        ALTER TABLE evidence_records ADD CONSTRAINT evidence_records_kind_check
          CHECK (kind IN (
            'source_file', 'transaction', 'observation', 'analytical_finding',
            'report', 'annotation', 'complaint'
          ));
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE evidence_records DROP CONSTRAINT evidence_records_kind_check;
        ALTER TABLE evidence_records ADD CONSTRAINT evidence_records_kind_check
          CHECK (kind IN (
            'source_file', 'transaction', 'observation', 'analytical_finding', 'report', 'annotation'
          ));

        ALTER TABLE relationship_support DROP CONSTRAINT relationship_support_object_kind_check;
        ALTER TABLE relationship_support ADD CONSTRAINT relationship_support_object_kind_check
          CHECK (object_kind IN (
            'transaction',
            'dns_observation',
            'hosting_observation',
            'gateway_record',
            'registration_observation',
            'certificate_observation'
          ));

        ALTER TABLE relationships DROP CONSTRAINT relationships_from_kind_check;
        ALTER TABLE relationships ADD CONSTRAINT relationships_from_kind_check
          CHECK (from_kind IN ('account', 'domain', 'ip'));
        """
    )
