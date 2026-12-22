"""Load one company's 10-K filings and XBRL facts into Postgres."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import Connection, Engine, func, literal_column, or_, select, update
from sqlalchemy.dialects.postgresql import insert

from app.models import Company, Fact, Filing
from app.sec_client import SecClient, SecError, SecNotFound

FORMS = {"10-K", "10-K/A"}
BATCH_SIZE = 1000
NULL_REASON = "SEC companyfacts reports null"
CONFLICT_REASON = "SEC companyfacts reports conflicting values in this filing"

Row = dict[str, Any]


@dataclass
class Report:
    cik: str
    name: str
    filings_total: int
    filings_added: int
    facts_total: int
    facts_added: int
    facts_changed: int
    filings_without_period: int  # skipped: the SEC gives no report date
    facts_without_filing: int  # skipped: 10-K facts whose filing is not stored
    facts_without_value: int


def ingest(ticker: str, client: SecClient, engine: Engine) -> Report:
    ticker = ticker.strip().upper().replace(".", "-")
    cik = find_cik(client.tickers(), ticker)
    submissions = client.submissions(cik)
    company = {
        "cik": cik,
        "ticker": ticker,
        "name": submissions["name"],
        "sic": submissions.get("sic") or None,
    }
    check_in_scope(company)

    pages = [submissions["filings"]["recent"]]
    pages += [client.older_submissions(f["name"]) for f in submissions["filings"]["files"]]
    filings, without_period = parse_filings(cik, pages)
    if not filings:
        raise SecError(f"{ticker} has no 10-K filings")
    try:
        company_facts = client.company_facts(cik)
    except SecNotFound as error:
        raise SecError(f"{ticker} has no XBRL facts at the SEC") from error
    facts, without_filing = parse_facts(
        cik, company_facts, {f["accession_number"] for f in filings}
    )

    with engine.begin() as conn:
        _save_company(conn, company)
        filings_added, _ = _upsert(conn, Filing, filings, ["cik", "accession_number"])
        facts_added, facts_changed = _upsert(
            conn,
            Fact,
            facts,
            ["cik", "tag", "unit", "period_start", "period_end", "accession_number"],
        )
        return Report(
            cik=cik,
            name=company["name"],
            filings_total=_count(conn, Filing, cik),
            filings_added=filings_added,
            facts_total=_count(conn, Fact, cik),
            facts_added=facts_added,
            facts_changed=facts_changed,
            filings_without_period=without_period,
            facts_without_filing=without_filing,
            facts_without_value=sum(f["value"] is None for f in facts),
        )


def find_cik(tickers: dict[str, Any], ticker: str) -> str:
    for entry in tickers.values():
        if entry["ticker"].upper() == ticker:
            return f"{entry['cik_str']:010d}"
    raise SecError(f"Unknown ticker: {ticker}")


def check_in_scope(company: Row) -> None:
    sic = company["sic"] or ""
    if sic.startswith(("60", "63")) or sic in {"6712", "6798"}:
        raise SecError(f"{company['name']} is a bank, insurer or REIT (SIC {sic}): out of scope")


def parse_filings(cik: str, pages: list[dict[str, list[Any]]]) -> tuple[list[Row], int]:
    """Return 10-K rows, and how many were skipped for having no report date."""
    filings: dict[str, Row] = {}
    skipped = 0
    for page in pages:
        for form, accession, filed, period, document in zip(
            page["form"],
            page["accessionNumber"],
            page["filingDate"],
            page["reportDate"],
            page["primaryDocument"],
            strict=True,
        ):
            if form not in FORMS:
                continue
            if not period:
                skipped += 1
                continue
            folder = accession.replace("-", "")
            filings[accession] = {
                "cik": cik,
                "accession_number": accession,
                "form": form,
                "filing_date": date.fromisoformat(filed),
                "period_end": date.fromisoformat(period),
                "filing_url": f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{folder}/"
                + (document or f"{accession}-index.htm"),
            }
    return list(filings.values()), skipped


def parse_facts(
    cik: str, company_facts: dict[str, Any], accessions: set[str]
) -> tuple[list[Row], int]:
    """Return fact rows for the given filings, and how many 10-K facts had no stored filing."""
    facts: dict[tuple[Any, ...], Row] = {}
    skipped = 0
    for tag, unit, item in _iter_facts(company_facts):
        if item["accn"] not in accessions:
            skipped += item.get("form") in FORMS
            continue
        start = item.get("start")
        value = item.get("val")
        key = (tag, unit, start, item["end"], item["accn"])
        row = {
            "cik": cik,
            "accession_number": item["accn"],
            "tag": tag,
            "unit": unit,
            "period_start": date.fromisoformat(start) if start else None,
            "period_end": date.fromisoformat(item["end"]),
            "value": value,
            "missing_reason": NULL_REASON if value is None else None,
        }
        if key in facts and facts[key]["value"] != value:
            # Choosing one would be a guess, so store neither.
            row |= {"value": None, "missing_reason": CONFLICT_REASON}
        if key not in facts or facts[key]["missing_reason"] != CONFLICT_REASON:
            facts[key] = row
    return list(facts.values()), skipped


def _iter_facts(company_facts: dict[str, Any]) -> Iterator[tuple[str, str, dict[str, Any]]]:
    for taxonomy, tags in company_facts["facts"].items():
        for name, details in tags.items():
            for unit, items in details["units"].items():
                for item in items:
                    yield f"{taxonomy}:{name}", unit, item


def _save_company(conn: Connection, company: Row) -> None:
    # Tickers get reassigned, so release this one from any previous owner first.
    conn.execute(
        update(Company)
        .where(Company.ticker == company["ticker"], Company.cik != company["cik"])
        .values(ticker=None)
    )
    _upsert(conn, Company, [company], ["cik"])


def _upsert(conn: Connection, model: Any, rows: list[Row], key: list[str]) -> tuple[int, int]:
    """Insert new rows and update changed ones. Returns (added, changed)."""
    added = changed = 0
    for start in range(0, len(rows), BATCH_SIZE):
        statement = insert(model).values(rows[start : start + BATCH_SIZE])
        columns = [name for name in rows[0] if name not in key]
        statement = statement.on_conflict_do_update(
            index_elements=key,
            set_={name: statement.excluded[name] for name in columns},
            where=or_(
                *(
                    getattr(model, name).is_distinct_from(statement.excluded[name])
                    for name in columns
                )
            ),
        ).returning(literal_column("xmax = 0"))  # true for inserts, false for updates
        inserted = conn.execute(statement).scalars().all()
        added += sum(inserted)
        changed += len(inserted) - sum(inserted)
    return added, changed


def _count(conn: Connection, model: Any, cik: str) -> int:
    return conn.scalar(select(func.count()).select_from(model).where(model.cik == cik))
