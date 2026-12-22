from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import api
from app.dcf import value
from app.dcf_defaults import derive
from app.ingest import ingest
from app.main import app
from app.models import Company, Fact, Filing, LlmExtraction
from app.sec_client import cache_path
from app.statements import load_statements
from tests.conftest import SEC_FIXTURES

FULL = "0000000005"
D = Decimal
AMOUNTS = {
    "Revenues": 1000,
    "OperatingIncomeLoss": 200,
    "IncomeLossFromContinuingOperationsBeforeIncomeTaxes"
    "ExtraordinaryItemsNoncontrollingInterest": 180,
    "IncomeTaxExpenseBenefit": 45,
    "DepreciationDepletionAndAmortization": 30,
    "PaymentsToAcquirePropertyPlantAndEquipment": 40,
    "WeightedAverageNumberOfDilutedSharesOutstanding": 10,
}
BALANCES = {
    "AssetsCurrent": 500,
    "LiabilitiesCurrent": 350,
    "CashAndCashEquivalentsAtCarryingValue": 100,
    "LongTermDebtNoncurrent": 250,
    "LongTermDebtCurrent": 30,
    "ShortTermBorrowings": 20,
}


def add_full_company(session, skip=()):
    session.add(Company(cik=FULL, ticker="FULL", name="Full Data 100% Co"))
    session.flush()
    for year in range(2020, 2025):
        accession = f"full-{year}"
        session.add(
            Filing(
                cik=FULL,
                accession_number=accession,
                form="10-K",
                filing_date=date(year + 1, 2, 1),
                period_end=date(year, 12, 31),
                filing_url=f"https://www.sec.gov/{accession}.htm",
            )
        )
        session.flush()
        for tag, amount in (AMOUNTS | BALANCES).items():
            if tag not in skip:
                session.add(
                    Fact(
                        cik=FULL,
                        accession_number=accession,
                        tag=f"us-gaap:{tag}",
                        unit="shares" if "Shares" in tag else "USD",
                        period_start=None if tag in BALANCES else date(year, 1, 1),
                        period_end=date(year, 12, 31),
                        value=amount * (year - 2019 if tag == "Revenues" else 1),
                    )
                )
    session.commit()


@pytest.fixture
def client(migrated_db):
    def session():
        with Session(migrated_db) as s:
            yield s

    app.dependency_overrides[api.get_session] = session
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def db(migrated_db):
    with Session(migrated_db) as s:
        yield s


# Company search


@pytest.mark.parametrize(
    ("query", "found"),
    [("exm", ["EXMP"]), ("full DATA", ["FULL"]), ("", ["EXMP", "FULL"]), ("zzz", []), ("%", [])],
)
def test_search_by_ticker_or_name(client, db, query, found):
    db.add(Company(cik="0000000001", ticker="EXMP", name="Example Co"))
    db.add(Company(cik=FULL, ticker="FULL", name="Full Data Co"))
    db.add(Company(cik="0000000006", ticker=None, name="No Longer Listed"))
    db.commit()
    response = client.get("/api/companies", params={"q": query})
    assert [c["ticker"] for c in response.json()] == found


def test_exact_ticker_comes_first(client, db):
    db.add(Company(cik="0000000001", ticker="AB", name="Contains KO inside"))
    db.add(Company(cik="0000000002", ticker="KO", name="Cola"))
    db.commit()
    tickers = [c["ticker"] for c in client.get("/api/companies?q=ko").json()]
    assert tickers == ["KO", "AB"]


@pytest.mark.parametrize(
    ("method", "path"), [("get", "financials"), ("post", "dcf"), ("get", "extractions")]
)
def test_company_that_is_not_loaded(client, method, path):
    body = {"json": {}} if method == "post" else {}
    response = client.request(method, f"/api/companies/nope/{path}", **body)
    assert response.status_code == 404
    assert response.json() == {"detail": "NOPE is not available yet"}


# Financials


def test_every_number_carries_its_source(client, db):
    add_full_company(db)
    data = client.get("/api/companies/full/financials").json()
    assert data["company"] == {"ticker": "FULL", "name": "Full Data 100% Co", "cik": FULL}
    assert data["period_ends"] == [f"{year}-12-31" for year in range(2024, 2019, -1)]
    assert len(data["rows"]) == 11
    revenue = data["rows"][0]["cells"][0]
    assert revenue["latest"] == {
        "value": "5000",
        "derived": False,
        "note": None,
        "sources": [
            {
                "tag": "us-gaap:Revenues",
                "unit": "USD",
                "value": "5000",
                "period_start": "2024-01-01",
                "period_end": "2024-12-31",
                "accession_number": "full-2024",
                "filing_date": "2025-02-01",
                "filing_url": "https://www.sec.gov/full-2024.htm",
            }
        ],
    }
    for row in data["rows"]:
        for cell in row["cells"]:
            assert sum(D(s["value"]) for s in cell["latest"]["sources"]) == D(
                cell["latest"]["value"]
            )
    debt = next(row for row in data["rows"] if row["item"] == "total_debt")["cells"][0]["latest"]
    assert (debt["value"], debt["derived"], len(debt["sources"])) == ("300", True, 3)


def test_restated_and_missing_numbers(client, sec, migrated_db):
    ingest("EXMP", sec.client(), migrated_db)
    rows = client.get("/api/companies/EXMP/financials").json()["rows"]
    this_year, last_year = rows[0]["cells"]
    assert this_year["latest"] is None
    assert "Tried: Revenues" in this_year["missing_reason"]
    assert last_year["restated"]
    assert (last_year["latest"]["value"], last_year["original"]["value"]) == ("480", "500")


# DCF


def calculate(client, **overrides):
    response = client.post("/api/companies/FULL/dcf", json=overrides)
    assert response.status_code == 200
    return response.json()


def by_name(data):
    return {i["name"]: i for i in data["inputs"]}


def test_dcf_defaults_match_the_engine(client, db):
    add_full_company(db)
    data = calculate(client)
    expected = value(derive(load_statements(db, "FULL")).assumptions)
    assert D(data["result"]["valuation"]["value_per_share"]) == expected.value_per_share
    assert D(data["result"]["scenarios"]["base"]) == expected.value_per_share
    assert D(data["result"]["grid"][2][2]["value_per_share"]) == expected.value_per_share
    assert len(data["result"]["valuation"]["forecast"]) == 5
    assert data["error"] is None
    kinds = {i["name"]: i["kind"] for i in data["inputs"]}
    assert {name for name, kind in kinds.items() if kind == "reported"} == {
        "revenue",
        "debt",
        "cash",
        "diluted_shares",
    }
    assert not any(i["edited"] for i in data["inputs"])


def test_dcf_uses_edits_and_keeps_the_default_visible(client, db):
    add_full_company(db)
    base = calculate(client)
    edited = calculate(client, wacc="0.12")
    wacc = by_name(edited)["wacc"]
    assert (D(wacc["value"]), D(wacc["default"]), wacc["edited"]) == (D("0.12"), D("0.09"), True)
    per_share = [D(d["result"]["valuation"]["value_per_share"]) for d in (edited, base)]
    assert per_share[0] < per_share[1]


def test_dcf_explains_wacc_at_or_below_growth(client, db):
    add_full_company(db)
    data = calculate(client, wacc="0.02")
    assert data["result"] is None
    assert "must be higher than terminal growth" in data["error"]
    assert len(data["inputs"]) == 12  # still there to be corrected


def test_dcf_blanks_only_a_scenario_that_cannot_be_valued(client, db):
    add_full_company(db)
    data = calculate(client, year1_growth="-0.99")
    assert data["result"]["scenarios"]["bear"] is None
    assert data["result"]["scenarios"]["base"] is not None


def test_dcf_names_missing_inputs_and_accepts_the_users_value(client, db):
    add_full_company(db, skip=("CashAndCashEquivalentsAtCarryingValue",))
    data = calculate(client)
    assert data["result"] is None
    assert data["error"] == "Missing: Working capital, % of revenue increase; Cash"
    cash = by_name(data)["cash"]
    assert cash["value"] is None
    assert "cash (2024-12-31): No annual cash reported" in cash["missing_reasons"][0]

    filled = calculate(client, cash="100", working_capital_rate="0.05")
    assert filled["result"] is not None
    assert by_name(filled)["cash"]["edited"]


def test_reported_numbers_cannot_be_overridden(client, db):
    add_full_company(db)
    response = client.post("/api/companies/FULL/dcf", json={"cash": "999"})
    assert response.status_code == 422
    assert response.json()["detail"] == "Cash is reported and cannot be changed"


@pytest.mark.parametrize("body", [{"wacc": "abc"}, {"wacc": "NaN"}, {"typo": "1"}])
def test_invalid_edits_are_rejected(client, db, body):
    add_full_company(db)
    assert client.post("/api/companies/FULL/dcf", json=body).status_code == 422


def test_dcf_with_too_few_years(client, sec, migrated_db):
    ingest("EXMP", sec.client(), migrated_db)
    data = client.post("/api/companies/EXMP/dcf", json={}).json()
    assert data["result"] is None
    assert "only 2 available" in data["error"]


# Extractions

QUOTE = "Net sales rose 8% because we opened new stores"


def add_extraction(session, **changes):
    items = [
        {"category": "revenue_driver", "quote": QUOTE, "summary": "New stores."},
        {"category": "major_risk", "quote": "This is not in the filing", "summary": "Fake."},
    ]
    row = {
        "cik": "0000000001",
        "accession_number": "0000000001-25-000002",
        "kind": "insights",
        "model": "claude-haiku-5-5",
        "prompt_version": "v2",
        "input_hash": "a",
        "run": 1,
        "output": {"items": items},
        "input_tokens": 1,
        "output_tokens": 1,
        "cost_usd": 0,
    }
    session.add(LlmExtraction(**(row | changes)))
    session.commit()


@pytest.fixture
def loaded(client, sec, migrated_db, tmp_path, monkeypatch):
    ingest("EXMP", sec.client(), migrated_db)
    monkeypatch.setattr(api, "SEC_CACHE_DIR", tmp_path / "api-cache")
    return client


def save_filing():
    url = "https://www.sec.gov/Archives/edgar/data/1/000000000125000002/exmp-2024.htm"
    path = cache_path(api.SEC_CACHE_DIR, url)
    path.parent.mkdir(parents=True)
    path.write_bytes(cache_path(SEC_FIXTURES, url).read_bytes())


def test_only_insights_with_real_quotes_are_shown(loaded, db):
    save_filing()
    add_extraction(db)
    data = loaded.get("/api/companies/EXMP/extractions").json()
    assert data["status"] == "ready"
    assert data["insights"] == [
        {"category": "revenue_driver", "summary": "New stores.", "quote": QUOTE}
    ]
    assert data["rejected"] == 1
    assert data["filing_url"].endswith("exmp-2024.htm")


@pytest.mark.parametrize(
    "changes",
    [
        None,
        {"prompt_version": "v1"},
        {"kind": "financials"},
        {"output": None, "error": "stopped early: refusal"},
        {"accession_number": "0000000001-25-000001"},
    ],
)
def test_not_extracted(loaded, db, changes):
    if changes:
        add_extraction(db, **changes)
    data = loaded.get("/api/companies/EXMP/extractions").json()
    assert (data["status"], data["insights"]) == ("not_extracted", [])


def test_quotes_that_cannot_be_checked_are_not_shown(loaded, db):
    add_extraction(db)
    response = loaded.get("/api/companies/EXMP/extractions")
    assert response.status_code == 503
    assert "quotes cannot be checked" in response.json()["detail"]
