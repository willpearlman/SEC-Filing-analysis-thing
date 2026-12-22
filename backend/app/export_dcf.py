"""Write a company's base case to CSV: inputs in one file, engine results in another."""

import argparse
import csv
import sys
from dataclasses import fields
from decimal import Decimal
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.config import BACKEND_DIR, load_env
from app.db import database_url
from app.dcf import DcfError, Valuation, scenarios, sensitivity, value
from app.dcf_defaults import DERIVATIONS, YEARS_NEEDED, Defaults, derive
from app.statements import AnnualStatement, load_statements
from app.tag_map import LINE_ITEMS

DOCS_DIR = BACKEND_DIR.parent / "docs"
AMOUNTS = {"revenue": "USD", "debt": "USD", "cash": "USD", "diluted_shares": "shares"}

METHOD = {
    "forecast_years": ("5", "Year 1 is the first fiscal year after the latest reported one"),
    "growth_path": ("equal steps", "year1_growth in year 1, reaching terminal_growth in year 5"),
    "cash_flow_timing": ("year-end", "Year n is discounted by (1 + wacc) ^ n"),
    "working_capital_change": (
        "rate x revenue increase",
        "working_capital_rate x (this year's revenue - last year's); an increase lowers FCFF",
    ),
    "terminal_value": ("Gordon growth", "Year 5 FCFF grown once, discounted as year 5"),
}


def input_rows(
    ticker: str, statements: list[AnnualStatement], defaults: Defaults
) -> list[list[str]]:
    rows = [["section", "item", "period_end", "value", "unit", "how", "accession", "filing_url"]]
    rows.append(["company", "ticker", "", ticker, "", "", "", ""])
    units = {item.name: item.unit for item in LINE_ITEMS}
    for item, years in YEARS_NEEDED.items():
        for statement in statements[:years]:
            figure = statement.items[item].latest
            how = " + ".join(source.tag for source in figure.sources)
            rows.append(
                [
                    "reported",
                    item,
                    statement.period_end.isoformat(),
                    _plain(figure.value),
                    units[item],
                    f"{how} ({figure.note})" if figure.note else how,
                    figure.sources[0].accession_number,
                    figure.sources[0].filing_url,
                ]
            )
    for field in fields(defaults.assumptions):
        amount = getattr(defaults.assumptions, field.name)
        unit = AMOUNTS.get(field.name, "fraction")
        rows.append(
            ["assumption", field.name, "", _plain(amount), unit, DERIVATIONS[field.name], "", ""]
        )
    for item, (choice, how) in METHOD.items():
        rows.append(["method", item, "", choice, "", how, "", ""])
    return rows


def result_rows(result: Valuation) -> list[list[str]]:
    rows = [["item", *(f"year_{y.year}" for y in result.forecast)]]
    for field in fields(result.forecast[0]):
        if field.name != "year":
            rows.append([field.name, *(_plain(getattr(y, field.name)) for y in result.forecast)])
    rows.append([])
    rows.append(["item", "value"])
    for name in (
        "terminal_value",
        "terminal_present_value",
        "enterprise_value",
        "equity_value",
        "value_per_share",
    ):
        rows.append([name, _plain(getattr(result, name))])
    return rows


def summary(ticker: str, defaults: Defaults) -> str:
    base = defaults.assumptions
    lines = [f"{ticker} value per share"]
    for name, assumptions in scenarios(base).items():
        lines.append(f"  {name}: {value(assumptions).value_per_share:,.2f}")
    grid = sensitivity(base)
    lines.append("WACC (down) by terminal growth (across)")
    lines.append(" " * 8 + "".join(f"{cell.terminal_growth:>10.2%}" for cell in grid[0]))
    for row in grid:
        cells = (
            "n/a" if cell.value_per_share is None else f"{cell.value_per_share:,.2f}"
            for cell in row
        )
        lines.append(f"{row[0].wacc:>8.2%}" + "".join(f"{cell:>10}" for cell in cells))
    lines += [f"Warning: {warning}" for warning in value(base).warnings]
    lines += [f"Note: {note}" for note in defaults.notes]
    return "\n".join(lines)


def _plain(number: Decimal) -> str:
    return f"{number:f}"


def _write(path: Path, rows: list[list[str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as file:
        csv.writer(file, lineterminator="\n").writerows(rows)
    print(f"Wrote {path}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="dcf", description="Print a company's default DCF.")
    parser.add_argument("ticker")
    parser.add_argument(
        "--export",
        action="store_true",
        help="also write docs/dcf_check.csv and docs/dcf_results.csv",
    )
    args = parser.parse_args()
    ticker = args.ticker.upper().replace(".", "-")
    load_env()
    try:
        with Session(create_engine(database_url())) as session:
            statements = load_statements(session, ticker)
        defaults = derive(statements)
        print(summary(ticker, defaults))
        if args.export:
            _write(DOCS_DIR / "dcf_check.csv", input_rows(ticker, statements, defaults))
            _write(DOCS_DIR / "dcf_results.csv", result_rows(value(defaults.assumptions)))
    except (DcfError, LookupError, RuntimeError) as error:
        sys.exit(f"Error: {error}")
