import json
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingest import CONFLICT_REASON, NULL_REASON, ingest
from app.models import Company, Fact, Filing
from app.sec_client import SecError
from tests.conftest import SEC_FIXTURES

LATEST = "0000000001-25-000002"


def test_success(sec, migrated_db):
    report = ingest("exmp", sec.client(), migrated_db)

    assert (report.filings_total, report.filings_added) == (3, 3)
    assert (report.facts_total, report.facts_added, report.facts_changed) == (6, 6, 0)
    assert report.filings_without_period == 1
    assert report.facts_without_filing == 1
    assert report.facts_without_value == 2
    with Session(migrated_db) as session:
        company = session.get(Company, "0000000001")
        assert (company.ticker, company.name, company.sic) == ("EXMP", "Example Co", "3571")
        folder = "https://www.sec.gov/Archives/edgar/data/1"
        assert set(session.scalars(select(Filing.filing_url))) == {
            f"{folder}/000000000125000002/exmp-2024.htm",
            f"{folder}/000000000125000001/exmp-2023.htm",
            f"{folder}/000000000110000001/0000000001-10-000001-index.htm",
        }
        facts = {
            (f.tag, f.accession_number): (f.value, f.missing_reason)
            for f in session.scalars(select(Fact))
        }
    assert facts == {
        ("us-gaap:Revenues", "0000000001-25-000001"): (Decimal(500), None),
        ("us-gaap:Revenues", LATEST): (Decimal(480), None),  # restated, both kept
        ("us-gaap:EarningsPerShareBasic", LATEST): (Decimal("1.10"), None),
        ("us-gaap:Assets", LATEST): (Decimal(1000), None),
        ("us-gaap:Liabilities", LATEST): (None, NULL_REASON),
        ("us-gaap:Goodwill", LATEST): (None, CONFLICT_REASON),
    }


def test_rerun_adds_nothing(sec, migrated_db):
    ingest("EXMP", sec.client(), migrated_db)
    report = ingest("EXMP", sec.client(refresh=True), migrated_db)
    assert (report.filings_added, report.facts_added, report.facts_changed) == (0, 0, 0)
    assert (report.filings_total, report.facts_total) == (3, 6)


def test_rerun_updates_a_value_the_sec_corrected(sec, migrated_db):
    ingest("EXMP", sec.client(), migrated_db)
    cached = sec.cache_dir / "api/xbrl/companyfacts/CIK0000000001.json"
    data = json.loads(cached.read_bytes())
    data["facts"]["us-gaap"]["Liabilities"]["units"]["USD"][0]["val"] = 400
    cached.write_text(json.dumps(data))

    report = ingest("EXMP", sec.client(), migrated_db)

    assert (report.facts_total, report.facts_added, report.facts_changed) == (6, 0, 1)


def test_reassigned_ticker_moves_to_new_company(sec, migrated_db):
    with Session(migrated_db) as session:
        session.add(Company(cik="0000000009", ticker="EXMP", name="Old Co"))
        session.commit()
    ingest("EXMP", sec.client(), migrated_db)
    with Session(migrated_db) as session:
        assert session.get(Company, "0000000009").ticker is None


@pytest.mark.parametrize(
    ("ticker", "message"),
    [("NOPE", "Unknown ticker: NOPE"), ("bnk.a", "out of scope")],
)
def test_rejected_ticker_never_reaches_the_database(sec, ticker, message):
    with pytest.raises(SecError, match=message):
        ingest(ticker, sec.client(), engine=None)


def test_failure_partway_writes_nothing(sec, migrated_db):
    tickers = (SEC_FIXTURES / "files/company_tickers.json").read_bytes()
    sec.queued = [httpx.Response(200, content=tickers), httpx.Response(403)]
    with pytest.raises(SecError, match="403"):
        ingest("EXMP", sec.client(), migrated_db)
    with Session(migrated_db) as session:
        assert session.scalars(select(Company)).all() == []
