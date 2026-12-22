"""Runs the real migration on a new, empty database. Needs DATABASE_URL."""

from datetime import date
from decimal import Decimal

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Company, Fact, Filing
from tests.conftest import ALEMBIC_INI

CIK = "0000000001"


@pytest.fixture
def session(migrated_db):
    with Session(migrated_db) as s:
        s.add(Company(cik=CIK, name="Example Co"))
        s.flush()
        for accession in ("original", "restated"):
            s.add(
                Filing(
                    cik=CIK,
                    accession_number=accession,
                    form="10-K",
                    filing_date=date(2025, 2, 1),
                    period_end=date(2024, 12, 31),
                    filing_url=f"https://example.test/{accession}",
                )
            )
        s.commit()
        yield s


def fact(**overrides):
    fields = {
        "cik": CIK,
        "accession_number": "original",
        "tag": "us-gaap:Assets",
        "unit": "USD",
        "period_start": None,
        "period_end": date(2024, 12, 31),
        "value": Decimal("100"),
    }
    return Fact(**(fields | overrides))


def test_upgrade_matches_models_and_downgrades(empty_db):
    config = Config(ALEMBIC_INI)
    assert inspect(empty_db).get_table_names() == []
    command.upgrade(config, "head")
    assert set(inspect(empty_db).get_table_names()) == {
        "alembic_version",
        "companies",
        "filings",
        "facts",
        "llm_extractions",
    }
    command.check(config)
    command.downgrade(config, "base")
    assert inspect(empty_db).get_table_names() == ["alembic_version"]


def test_restated_value_is_kept(session):
    session.add_all([fact(), fact(accession_number="restated", value=Decimal("90"))])
    session.commit()
    assert session.scalar(select(func.count()).select_from(Fact)) == 2


@pytest.mark.parametrize("period_start", [None, date(2024, 1, 1)])
def test_duplicate_fact_is_rejected(session, period_start):
    session.add_all([fact(period_start=period_start), fact(period_start=period_start)])
    with pytest.raises(IntegrityError, match="uq_facts_identity"):
        session.commit()


def test_missing_value_with_reason_is_accepted(session):
    session.add(fact(value=None, missing_reason="Tag not in filing"))
    session.commit()


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"value": None}, "ck_facts_value_or_reason"),
        ({"missing_reason": "Has a value too"}, "ck_facts_value_or_reason"),
        ({"value": Decimal("NaN")}, "ck_facts_value_finite"),
        ({"accession_number": "unknown"}, "fk_facts_filings"),
    ],
)
def test_invalid_fact_is_rejected(session, overrides, constraint):
    session.add(fact(**overrides))
    with pytest.raises(IntegrityError, match=constraint):
        session.commit()
