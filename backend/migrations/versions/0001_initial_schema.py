"""Create companies, filings, facts and llm_extractions."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "companies",
        sa.Column("cik", sa.CHAR(10), nullable=False),
        sa.Column("ticker", sa.Text()),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("sic", sa.Text()),
        sa.CheckConstraint("cik ~ '^[0-9]{10}$'", name=op.f("ck_companies_cik_format")),
        sa.PrimaryKeyConstraint("cik", name=op.f("pk_companies")),
        sa.UniqueConstraint("ticker", name=op.f("uq_companies_ticker")),
    )
    op.create_table(
        "filings",
        sa.Column("cik", sa.CHAR(10), nullable=False),
        sa.Column("accession_number", sa.Text(), nullable=False),
        sa.Column("form", sa.Text(), nullable=False),
        sa.Column("filing_date", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("filing_url", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["cik"], ["companies.cik"], name=op.f("fk_filings_companies")),
        sa.PrimaryKeyConstraint("cik", "accession_number", name=op.f("pk_filings")),
    )
    op.create_table(
        "facts",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("cik", sa.CHAR(10), nullable=False),
        sa.Column("accession_number", sa.Text(), nullable=False),
        sa.Column("tag", sa.Text(), nullable=False),
        sa.Column("unit", sa.Text(), nullable=False),
        sa.Column("period_start", sa.Date()),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("value", sa.Numeric()),
        sa.Column("missing_reason", sa.Text()),
        sa.CheckConstraint(
            "(value IS NULL) <> (missing_reason IS NULL)", name=op.f("ck_facts_value_or_reason")
        ),
        sa.CheckConstraint(
            "value < 'Infinity'::numeric AND value > '-Infinity'::numeric",
            name=op.f("ck_facts_value_finite"),
        ),
        sa.ForeignKeyConstraint(
            ["cik", "accession_number"],
            ["filings.cik", "filings.accession_number"],
            name=op.f("fk_facts_filings"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_facts")),
        sa.UniqueConstraint(
            "cik",
            "tag",
            "unit",
            "period_start",
            "period_end",
            "accession_number",
            name=op.f("uq_facts_identity"),
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_table(
        "llm_extractions",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("cik", sa.CHAR(10), nullable=False),
        sa.Column("accession_number", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column("output", postgresql.JSONB(), nullable=False),
        sa.Column("source_excerpt", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["cik", "accession_number"],
            ["filings.cik", "filings.accession_number"],
            name=op.f("fk_llm_extractions_filings"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_llm_extractions")),
        sa.UniqueConstraint(
            "cik",
            "accession_number",
            "kind",
            "model",
            "prompt_version",
            name=op.f("uq_llm_extractions_run"),
        ),
    )


def downgrade() -> None:
    op.drop_table("llm_extractions")
    op.drop_table("facts")
    op.drop_table("filings")
    op.drop_table("companies")
