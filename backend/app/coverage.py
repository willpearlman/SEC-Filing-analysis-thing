"""Print annual statements and which line items are covered."""

import argparse
import sys

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.config import load_env
from app.db import database_url
from app.statements import AnnualStatement, load_statements
from app.tag_map import LINE_ITEMS

MILLION = 1_000_000


def format_coverage(ticker: str, statements: list[AnnualStatement]) -> str:
    lines = [f"{ticker}, in millions"]
    lines.append(
        f"{'':20}" + "".join(f"{s.period_end.isoformat():>13}" for s in statements) + "  covered"
    )
    notes: dict[str, list[str]] = {}
    for item in LINE_ITEMS:
        cells = []
        for statement in statements:
            entry = statement.items[item.name]
            if entry.latest is None:
                cells.append("null ")
                notes.setdefault(f"{item.name}: {entry.missing_reason}", []).append(
                    str(statement.period_end)
                )
                continue
            decimals = 1 if item.unit == "shares" else 0
            cells.append(
                f"{entry.latest.value / MILLION:,.{decimals}f}{'*' if entry.restated else ' '}"
            )
            if entry.latest.note:
                notes.setdefault(f"{item.name}: {entry.latest.note}", []).append(
                    str(statement.period_end)
                )
            if entry.restated:
                original = f"{entry.original.value / MILLION:,.{decimals}f}"
                notes.setdefault(f"{item.name}: restated, originally {original}", []).append(
                    str(statement.period_end)
                )
        covered = sum(s.items[item.name].latest is not None for s in statements)
        lines.append(
            f"{item.name:20}"
            + "".join(f"{cell:>13}" for cell in cells)
            + f"  {covered}/{len(statements)}"
        )
    lines += [f"  {', '.join(years)}: {note}" for note, years in notes.items()]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(prog="statement-coverage", description=__doc__)
    parser.add_argument("tickers", nargs="+")
    parser.add_argument("--years", type=int, default=5)
    args = parser.parse_args()
    load_env()
    try:
        with Session(create_engine(database_url())) as session:
            for ticker in args.tickers:
                ticker = ticker.upper().replace(".", "-")
                print(format_coverage(ticker, load_statements(session, ticker, args.years)))
                print("  * restated since first filed\n")
    except (LookupError, RuntimeError) as error:
        sys.exit(f"Error: {error}")
