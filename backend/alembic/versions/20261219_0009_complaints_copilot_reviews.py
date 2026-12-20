"""Complaints, copilot queries, finding reviews, and annotations.

Revision ID: 20261219_0009
Revises: 20261128_0008

These tables hold case narrative, tool-grounded questions, and investigator
review notes. They are append-only. Complaint text is not copied into audit.
"""

from alembic import op

revision = "20261219_0009"
down_revision = "20261128_0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE complaints (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          case_id uuid NOT NULL REFERENCES cases (id),
          external_reference text NOT NULL,
          reported_at timestamptz,
          narrative text NOT NULL,
          data_classification text NOT NULL,
          provenance_id uuid NOT NULL REFERENCES provenance_records (id),
          created_at timestamptz NOT NULL DEFAULT now(),
          UNIQUE (case_id, external_reference),
          CONSTRAINT complaints_reference_len CHECK (char_length(external_reference) BETWEEN 1 AND 64),
          CONSTRAINT complaints_narrative_len CHECK (char_length(narrative) BETWEEN 1 AND 8000)
        );
        CREATE INDEX complaints_case ON complaints (case_id, created_at);
        CREATE TRIGGER complaints_append_only
          BEFORE UPDATE OR DELETE ON complaints
          FOR EACH ROW EXECUTE FUNCTION vagexa_forbid_mutation();

        CREATE TABLE copilot_queries (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          case_id uuid NOT NULL REFERENCES cases (id),
          actor_id uuid NOT NULL REFERENCES users (id),
          mode text NOT NULL CHECK (mode IN ('deterministic', 'assisted')),
          question_text text,
          tool_trace jsonb NOT NULL,
          evidence_bundle_hash text NOT NULL,
          response jsonb NOT NULL,
          model_id text,
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX copilot_queries_case ON copilot_queries (case_id, created_at);
        CREATE TRIGGER copilot_queries_append_only
          BEFORE UPDATE OR DELETE ON copilot_queries
          FOR EACH ROW EXECUTE FUNCTION vagexa_forbid_mutation();

        CREATE TABLE finding_reviews (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          finding_id uuid NOT NULL REFERENCES findings (id),
          case_id uuid NOT NULL REFERENCES cases (id),
          decision text NOT NULL CHECK (decision IN ('investigate_further', 'dismiss')),
          note text NOT NULL,
          decided_by uuid NOT NULL REFERENCES users (id),
          created_at timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT finding_reviews_note_len CHECK (char_length(note) BETWEEN 1 AND 2000)
        );
        CREATE INDEX finding_reviews_finding ON finding_reviews (finding_id, created_at);
        CREATE TRIGGER finding_reviews_append_only
          BEFORE UPDATE OR DELETE ON finding_reviews
          FOR EACH ROW EXECUTE FUNCTION vagexa_forbid_mutation();

        CREATE TABLE annotations (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          case_id uuid NOT NULL REFERENCES cases (id),
          target_kind text NOT NULL,
          target_id uuid NOT NULL,
          body text NOT NULL,
          created_by uuid NOT NULL REFERENCES users (id),
          created_at timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT annotations_body_len CHECK (char_length(body) BETWEEN 1 AND 2000)
        );
        CREATE INDEX annotations_case ON annotations (case_id, created_at);
        CREATE TRIGGER annotations_append_only
          BEFORE UPDATE OR DELETE ON annotations
          FOR EACH ROW EXECUTE FUNCTION vagexa_forbid_mutation();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS annotations;
        DROP TABLE IF EXISTS finding_reviews;
        DROP TABLE IF EXISTS copilot_queries;
        DROP TABLE IF EXISTS complaints;
        """
    )
