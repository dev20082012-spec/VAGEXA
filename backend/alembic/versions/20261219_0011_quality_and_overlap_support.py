"""Allow data-quality runs and registration or certificate relationship support.

Revision ID: 20261219_0011
Revises: 20261219_0010
"""

from alembic import op

revision = "20261219_0011"
down_revision = "20261219_0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE analytical_runs DROP CONSTRAINT analytical_runs_run_kind_check;
        ALTER TABLE analytical_runs ADD CONSTRAINT analytical_runs_run_kind_check
          CHECK (run_kind IN ('trace', 'indicators', 'statement_walk', 'correlation', 'data_quality'));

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
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE relationship_support DROP CONSTRAINT relationship_support_object_kind_check;
        ALTER TABLE relationship_support ADD CONSTRAINT relationship_support_object_kind_check
          CHECK (object_kind IN ('transaction', 'dns_observation', 'hosting_observation', 'gateway_record'));

        ALTER TABLE analytical_runs DROP CONSTRAINT analytical_runs_run_kind_check;
        ALTER TABLE analytical_runs ADD CONSTRAINT analytical_runs_run_kind_check
          CHECK (run_kind IN ('trace', 'indicators', 'statement_walk', 'correlation'));
        """
    )
