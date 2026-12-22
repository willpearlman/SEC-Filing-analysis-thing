"""Derive default DCF assumptions from annual statements."""

from dataclasses import dataclass
from decimal import Decimal

from app.dcf import Assumptions, DcfError, MissingInputError
from app.statements import AnnualStatement

WACC = Decimal("0.09")  # judgment, not from filings
TERMINAL_GROWTH = Decimal("0.025")  # judgment, not from filings
YEARS = 5
AVERAGE_YEARS = 3

# How many of the latest years each line item is needed for.
YEARS_NEEDED = {
    "revenue": 5,
    "pretax_income": 5,
    "tax_expense": 5,
    "ebit": 3,
    "d_and_a": 3,
    "capex": 3,
    "current_assets": 3,
    "cash": 3,
    "current_liabilities": 3,
    "short_term_debt": 3,
    "total_debt": 1,
    "diluted_shares": 1,
}

DERIVATIONS = {
    "revenue": "Latest fiscal year",
    "year1_growth": "(latest revenue / revenue 4 years earlier) ^ (1/4) - 1",
    "ebit_margin": "Sum of last 3 years' EBIT / sum of last 3 years' revenue",
    "tax_rate": "Sum of last 5 years' tax expense / sum of last 5 years' pretax income",
    "d_and_a_rate": "Sum of last 3 years' D&A / sum of last 3 years' revenue",
    "capex_rate": "Sum of last 3 years' capex / sum of last 3 years' revenue",
    "working_capital_rate": (
        "Sum of last 3 years' operating working capital / sum of last 3 years' revenue, where "
        "operating working capital = (current assets - cash) - "
        "(current liabilities - short-term debt)"
    ),
    "wacc": "Fixed default: judgment, not from filings",
    "terminal_growth": "Fixed default: judgment, not from filings",
    "debt": "Latest fiscal year-end total debt",
    "cash": "Latest fiscal year-end cash and cash equivalents; excludes marketable securities",
    "diluted_shares": "Latest fiscal year weighted average",
}


@dataclass(frozen=True)
class Defaults:
    assumptions: Assumptions
    notes: tuple[str, ...]  # caveats carried over from the statements


def derive(statements: list[AnnualStatement]) -> Defaults:
    """Statements must be newest first, as load_statements returns them."""
    statements = statements[:YEARS]
    _require_inputs(statements)
    latest, oldest = statements[0], statements[-1]

    def total(item: str, years: int = AVERAGE_YEARS) -> Decimal:
        return sum((_amount(s, item) for s in statements[:years]), Decimal(0))

    revenue = total("revenue")
    pretax_income = total("pretax_income", YEARS)
    if revenue <= 0 or _amount(latest, "revenue") <= 0 or _amount(oldest, "revenue") <= 0:
        raise DcfError("Revenue must be above zero to derive growth and margins")
    if pretax_income <= 0:
        raise DcfError(
            f"Pretax income over the last {YEARS} years is not above zero, so a tax rate "
            "cannot be derived"
        )
    working_capital = (total("current_assets") - total("cash")) - (
        total("current_liabilities") - total("short_term_debt")
    )
    growth = (_amount(latest, "revenue") / _amount(oldest, "revenue")) ** (
        1 / Decimal(YEARS - 1)
    ) - 1
    return Defaults(
        Assumptions(
            revenue=_amount(latest, "revenue"),
            year1_growth=growth,
            ebit_margin=total("ebit") / revenue,
            tax_rate=total("tax_expense", YEARS) / pretax_income,
            d_and_a_rate=total("d_and_a") / revenue,
            capex_rate=total("capex") / revenue,
            working_capital_rate=working_capital / revenue,
            wacc=WACC,
            terminal_growth=TERMINAL_GROWTH,
            debt=_amount(latest, "total_debt"),
            cash=_amount(latest, "cash"),
            diluted_shares=_amount(latest, "diluted_shares"),
        ),
        tuple(
            f"{item} ({statement.period_end}): {note}"
            for item, years in YEARS_NEEDED.items()
            for statement in statements[:years]
            if (note := statement.items[item].latest.note)
        ),
    )


def _amount(statement: AnnualStatement, item: str) -> Decimal:
    return statement.items[item].latest.value


def _require_inputs(statements: list[AnnualStatement]) -> None:
    if len(statements) < YEARS:
        raise MissingInputError([f"{YEARS} annual statements (only {len(statements)} available)"])
    missing = [
        f"{item} ({statement.period_end}): {statement.items[item].missing_reason}"
        for item, years in YEARS_NEEDED.items()
        for statement in statements[:years]
        if statement.items[item].latest is None
    ]
    if missing:
        raise MissingInputError(missing)
    for newer, older in zip(statements, statements[1:], strict=False):
        if not 350 <= (newer.period_end - older.period_end).days <= 380:
            raise MissingInputError(
                [f"a full fiscal year between {older.period_end} and {newer.period_end}"]
            )
