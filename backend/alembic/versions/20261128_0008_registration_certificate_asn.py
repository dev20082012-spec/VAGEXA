"""Synthetic registration, certificate, and ASN observations.

Revision ID: 20261128_0008
Revises: 20261122_0007

These rows are investigator-supplied or seeded notes. They are not live RDAP,
certificate-transparency, or routing lookups.
"""

from alembic import op

revision = "20261128_0008"
down_revision = "20261122_0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE autonomous_systems (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          asn integer NOT NULL UNIQUE CHECK (asn > 0),
          name text NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TRIGGER autonomous_systems_append_only
          BEFORE UPDATE OR DELETE ON autonomous_systems
          FOR EACH ROW EXECUTE FUNCTION vagexa_forbid_mutation();

        CREATE TABLE registration_observations (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          case_id uuid NOT NULL REFERENCES cases (id),
          domain_id uuid NOT NULL REFERENCES domain_names (id),
          source_record_id text NOT NULL,
          registrant_label text NOT NULL,
          registrar_label text NOT NULL,
          nameservers text NOT NULL,
          registered_on date NOT NULL,
          observed_at timestamptz NOT NULL,
          source_note text NOT NULL,
          data_classification text NOT NULL,
          provenance_id uuid NOT NULL REFERENCES provenance_records (id),
          created_at timestamptz NOT NULL DEFAULT now(),
          UNIQUE (case_id, source_record_id)
        );
        CREATE INDEX registration_observations_case ON registration_observations (case_id, observed_at);
        CREATE TRIGGER registration_observations_append_only
          BEFORE UPDATE OR DELETE ON registration_observations
          FOR EACH ROW EXECUTE FUNCTION vagexa_forbid_mutation();

        CREATE TABLE certificate_observations (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          case_id uuid NOT NULL REFERENCES cases (id),
          domain_id uuid NOT NULL REFERENCES domain_names (id),
          source_record_id text NOT NULL,
          fingerprint text NOT NULL,
          issuer_label text NOT NULL,
          subject_label text NOT NULL,
          not_before date NOT NULL,
          not_after date NOT NULL,
          observed_at timestamptz NOT NULL,
          source_note text NOT NULL,
          data_classification text NOT NULL,
          provenance_id uuid NOT NULL REFERENCES provenance_records (id),
          created_at timestamptz NOT NULL DEFAULT now(),
          UNIQUE (case_id, source_record_id)
        );
        CREATE INDEX certificate_observations_case ON certificate_observations (case_id, observed_at);
        CREATE TRIGGER certificate_observations_append_only
          BEFORE UPDATE OR DELETE ON certificate_observations
          FOR EACH ROW EXECUTE FUNCTION vagexa_forbid_mutation();

        CREATE TABLE asn_observations (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          case_id uuid NOT NULL REFERENCES cases (id),
          ip_address_id uuid NOT NULL REFERENCES ip_addresses (id),
          autonomous_system_id uuid NOT NULL REFERENCES autonomous_systems (id),
          source_record_id text NOT NULL,
          observed_at timestamptz NOT NULL,
          source_note text NOT NULL,
          data_classification text NOT NULL,
          provenance_id uuid NOT NULL REFERENCES provenance_records (id),
          created_at timestamptz NOT NULL DEFAULT now(),
          UNIQUE (case_id, source_record_id)
        );
        CREATE INDEX asn_observations_case ON asn_observations (case_id, observed_at);
        CREATE TRIGGER asn_observations_append_only
          BEFORE UPDATE OR DELETE ON asn_observations
          FOR EACH ROW EXECUTE FUNCTION vagexa_forbid_mutation();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS asn_observations;
        DROP TABLE IF EXISTS certificate_observations;
        DROP TABLE IF EXISTS registration_observations;
        DROP TABLE IF EXISTS autonomous_systems;
        """
    )
