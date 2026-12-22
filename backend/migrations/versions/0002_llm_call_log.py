"""Store each LLM call with its run, tokens, cost and outcome."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

OLD_KEY = ["cik", "accession_number", "kind", "model", "prompt_version"]


def upgrade() -> None:
    # Nothing wrote to this table before this migration, so it has no rows to convert.
    op.drop_constraint("uq_llm_extractions_run", "llm_extractions")
    op.drop_column("llm_extractions", "source_excerpt")
    op.alter_column("llm_extractions", "output", nullable=True)
    op.add_column("llm_extractions", sa.Column("input_hash", sa.Text(), nullable=False))
    op.add_column("llm_extractions", sa.Column("run", sa.Integer(), nullable=False))
    op.add_column("llm_extractions", sa.Column("error", sa.Text()))
    op.add_column("llm_extractions", sa.Column("input_tokens", sa.Integer(), nullable=False))
    op.add_column("llm_extractions", sa.Column("output_tokens", sa.Integer(), nullable=False))
    op.add_column("llm_extractions", sa.Column("cost_usd", sa.Numeric(), nullable=False))
    op.create_check_constraint(
        op.f("ck_llm_extractions_output_or_error"),
        "llm_extractions",
        "(output IS NULL) <> (error IS NULL)",
    )
    op.create_unique_constraint(
        "uq_llm_extractions_run", "llm_extractions", [*OLD_KEY, "input_hash", "run"]
    )


def downgrade() -> None:
    # The old layout cannot hold repeated runs or failed calls.
    op.execute("DELETE FROM llm_extractions")
    op.drop_constraint("uq_llm_extractions_run", "llm_extractions")
    op.drop_constraint(op.f("ck_llm_extractions_output_or_error"), "llm_extractions")
    for column in ("cost_usd", "output_tokens", "input_tokens", "error", "run", "input_hash"):
        op.drop_column("llm_extractions", column)
    op.alter_column("llm_extractions", "output", nullable=False, existing_type=postgresql.JSONB())
    op.add_column("llm_extractions", sa.Column("source_excerpt", sa.Text(), nullable=False))
    op.create_unique_constraint("uq_llm_extractions_run", "llm_extractions", OLD_KEY)
