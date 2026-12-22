from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CHAR,
    BigInteger,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    MetaData,
    Numeric,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "pk": "pk_%(table_name)s",
            "fk": "fk_%(table_name)s_%(referred_table_name)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
        }
    )
    type_annotation_map = {str: Text}


class Company(Base):
    __tablename__ = "companies"
    __table_args__ = (CheckConstraint("cik ~ '^[0-9]{10}$'", name="cik_format"),)

    cik: Mapped[str] = mapped_column(CHAR(10), primary_key=True)
    ticker: Mapped[str | None] = mapped_column(unique=True)
    name: Mapped[str]
    sic: Mapped[str | None]


class Filing(Base):
    """Keyed by company and accession: one combined 10-K can cover several companies."""

    __tablename__ = "filings"

    cik: Mapped[str] = mapped_column(CHAR(10), ForeignKey("companies.cik"), primary_key=True)
    accession_number: Mapped[str] = mapped_column(primary_key=True)
    form: Mapped[str]
    filing_date: Mapped[date]
    period_end: Mapped[date]
    filing_url: Mapped[str]


class Fact(Base):
    """One reported value from one filing. Restated values are separate rows."""

    __tablename__ = "facts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["cik", "accession_number"], ["filings.cik", "filings.accession_number"]
        ),
        # NULLS NOT DISTINCT: point-in-time facts have no period_start but must still be unique.
        UniqueConstraint(
            "cik",
            "tag",
            "unit",
            "period_start",
            "period_end",
            "accession_number",
            name="uq_facts_identity",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint("(value IS NULL) <> (missing_reason IS NULL)", name="value_or_reason"),
        # Postgres sorts NaN above every number, so this also rejects infinity.
        CheckConstraint(
            "value < 'Infinity'::numeric AND value > '-Infinity'::numeric", name="value_finite"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    cik: Mapped[str] = mapped_column(CHAR(10))
    accession_number: Mapped[str]
    tag: Mapped[str]  # includes the taxonomy prefix, e.g. us-gaap:Assets
    unit: Mapped[str]
    period_start: Mapped[date | None]  # null for point-in-time facts
    period_end: Mapped[date]
    value: Mapped[Decimal | None] = mapped_column(Numeric)
    missing_reason: Mapped[str | None]


class LlmExtraction(Base):
    """One LLM call and its raw output, kept apart from reported facts.

    Doubles as the response cache and the spending record, so failed calls are stored too.
    """

    __tablename__ = "llm_extractions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["cik", "accession_number"], ["filings.cik", "filings.accession_number"]
        ),
        UniqueConstraint(
            "cik",
            "accession_number",
            "kind",
            "model",
            "prompt_version",
            "input_hash",
            "run",
            name="uq_llm_extractions_run",
        ),
        CheckConstraint("(output IS NULL) <> (error IS NULL)", name="output_or_error"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    cik: Mapped[str] = mapped_column(CHAR(10))
    accession_number: Mapped[str]
    kind: Mapped[str]
    model: Mapped[str]
    prompt_version: Mapped[str]
    input_hash: Mapped[str]  # changes when the prompt, schema or filing text sent changes
    run: Mapped[int]  # repeats of the same request, to measure how much answers vary
    output: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    error: Mapped[str | None]
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    cost_usd: Mapped[Decimal] = mapped_column(Numeric)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now()
    )
