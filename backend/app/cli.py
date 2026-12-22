import argparse
import sys

from sqlalchemy import create_engine

from app.config import SEC_CACHE_DIR, load_env, sec_user_agent
from app.db import database_url
from app.ingest import ingest
from app.sec_client import SecClient, SecError


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="ingest", description="Load a company's 10-K filings and facts from the SEC."
    )
    parser.add_argument("ticker")
    parser.add_argument(
        "--refresh", action="store_true", help="download again instead of using the 24-hour cache"
    )
    args = parser.parse_args()
    load_env()
    try:
        engine = create_engine(database_url())
        with SecClient(sec_user_agent(), SEC_CACHE_DIR, refresh=args.refresh) as client:
            report = ingest(args.ticker, client, engine)
    except (SecError, RuntimeError) as error:
        sys.exit(f"Error: {error}")

    print(f"{report.name} (CIK {report.cik})")
    print(f"filings: {report.filings_total} stored, {report.filings_added} added")
    print(
        f"facts: {report.facts_total} stored, {report.facts_added} added, "
        f"{report.facts_changed} changed"
    )
    print(f"facts stored without a value: {report.facts_without_value}")
    print(f"skipped, filing has no report date: {report.filings_without_period} filings")
    print(f"skipped, filing not stored: {report.facts_without_filing} facts")
