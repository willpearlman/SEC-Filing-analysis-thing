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


# The line items, and how many of the latest years of each, behind every derived assumption.
FIELD_INPUTS = {
    "revenue": {"revenue": 1},
    "year1_growth": {"revenue": YEARS},
    "ebit_margin": {"revenue": AVERAGE_YEARS, "ebit": AVERAGE_YEARS},
    "tax_rate": {"pretax_income": YEARS, "tax_expense": YEARS},
    "d_and_a_rate": {"revenue": AVERAGE_YEARS, "d_and_a": AVERAGE_YEARS},
    "capex_rate": {"revenue": AVERAGE_YEARS, "capex": AVERAGE_YEARS},
    "working_capital_rate": {
        "revenue": AVERAGE_YEARS,
        "current_assets": AVERAGE_YEARS,
        "cash": AVERAGE_YEARS,
        "current_liabilities": AVERAGE_YEARS,
        "short_term_debt": AVERAGE_YEARS,
    },
    "debt": {"total_debt": 1},
    "cash": {"cash": 1},
    "diluted_shares": {"diluted_shares": 1},
}


@dataclass(frozen=True)
class Defaults:
    assumptions: Assumptions  # None where an input is missing
    missing: dict[str, tuple[str, ...]]  # why, by assumption name
    notes: tuple[str, ...]  # caveats carried over from the statements


def derive(statements: list[AnnualStatement]) -> Defaults:
    """Derive every assumption, or stop and name everything that is missing."""
    defaults = derive_available(statements)
    if defaults.missing:
        reasons = [reason for reasons in defaults.missing.values() for reason in reasons]
        raise MissingInputError(dict.fromkeys(reasons))
    return defaults


def derive_available(statements: list[AnnualStatement]) -> Defaults:
    """Derive what the data allows. Statements must be newest first, as load_statements gives."""
    statements = statements[:YEARS]
    _require_consecutive_years(statements)
    missing: dict[str, tuple[str, ...]] = {}
    derived: dict[str, Decimal | None] = {}
    for name, inputs in FIELD_INPUTS.items():
        reasons = [
            f"{item} ({statement.period_end}): {statement.items[item].missing_reason}"
            for item, years in inputs.items()
            for statement in statements[:years]
            if statement.items[item].latest is None
        ]
        if not reasons:
            try:
                derived[name] = _derive_one(name, statements)
                continue
            except DcfError as error:
                reasons = [str(error)]
        derived[name] = None
        missing[name] = tuple(reasons)
    return Defaults(
        Assumptions(**derived, wacc=WACC, terminal_growth=TERMINAL_GROWTH),
        missing,
        tuple(
            f"{item} ({statement.period_end}): {figure.note}"
            for item, years in YEARS_NEEDED.items()
            for statement in statements[:years]
            if (figure := statement.items[item].latest) and figure.note
        ),
    )


def _derive_one(name: str, statements: list[AnnualStatement]) -> Decimal:
    def total(item: str, years: int = AVERAGE_YEARS) -> Decimal:
        return sum((_amount(s, item) for s in statements[:years]), Decimal(0))

    def share_of_revenue(amount: Decimal) -> Decimal:
        if (revenue := total("revenue")) <= 0:
            raise DcfError(f"Revenue over the last {AVERAGE_YEARS} years is not above zero")
        return amount / revenue

    latest, oldest = statements[0], statements[-1]
    match name:
        case "revenue" | "cash" | "diluted_shares":
            return _amount(latest, name)
        case "debt":
            return _amount(latest, "total_debt")
        case "year1_growth":
            first, last = _amount(oldest, "revenue"), _amount(latest, "revenue")
            if first <= 0 or last <= 0:
                raise DcfError("Revenue must be above zero to derive growth")
            return (last / first) ** (1 / Decimal(YEARS - 1)) - 1
        case "tax_rate":
            if (pretax_income := total("pretax_income", YEARS)) <= 0:
                raise DcfError(
                    f"Pretax income over the last {YEARS} years is not above zero, so a tax rate "
                    "cannot be derived"
                )
            return total("tax_expense", YEARS) / pretax_income
        case "ebit_margin":
            return share_of_revenue(total("ebit"))
        case "d_and_a_rate":
            return share_of_revenue(total("d_and_a"))
        case "capex_rate":
            return share_of_revenue(total("capex"))
        case "working_capital_rate":
            return share_of_revenue(
                (total("current_assets") - total("cash"))
                - (total("current_liabilities") - total("short_term_debt"))
            )
    raise ValueError(f"No derivation for {name}")


def _amount(statement: AnnualStatement, item: str) -> Decimal:
    return statement.items[item].latest.value


def _require_consecutive_years(statements: list[AnnualStatement]) -> None:
    if len(statements) < YEARS:
        raise MissingInputError([f"{YEARS} annual statements (only {len(statements)} available)"])
    for newer, older in zip(statements, statements[1:], strict=False):
        if not 350 <= (newer.period_end - older.period_end).days <= 380:
            raise MissingInputError(
                [f"a full fiscal year between {older.period_end} and {newer.period_end}"]
            )
