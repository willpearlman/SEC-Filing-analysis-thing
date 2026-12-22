"""Which XBRL tags supply each line item, in the order they are tried."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Tags:
    """One way to get a figure: a single tag, or several added together."""

    names: tuple[str, ...]
    need_all: bool = True


@dataclass(frozen=True)
class Part:
    name: str
    options: tuple[Tags, ...]
    required: bool = True


@dataclass(frozen=True)
class LineItem:
    name: str
    parts: tuple[Part, ...]
    unit: str = "USD"
    instant: bool = False  # true for balance sheet items
    excluded: tuple[str, str] | None = None  # (tag, description) to mention in a note


def _one_of(name: str, *tags: str | Tags) -> tuple[Part, ...]:
    options = tuple(t if isinstance(t, Tags) else Tags((t,)) for t in tags)
    return (Part(name, options),)


_PRETAX = "IncomeLossFromContinuingOperationsBeforeIncomeTaxes"

_SHORT_TERM_DEBT = (
    Part(
        "current portion of long-term debt",
        (
            Tags(("LongTermDebtCurrent",)),
            Tags(("LongTermDebtAndCapitalLeaseObligationsCurrent",)),
            Tags(("LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths",)),
        ),
    ),
    Part(
        "short-term debt",
        (
            Tags(("ShortTermBorrowings",)),
            Tags(("CommercialPaper", "OtherShortTermBorrowings"), need_all=False),
        ),
        required=False,
    ),
)

LINE_ITEMS = (
    LineItem(
        "revenue",
        _one_of(
            "revenue",
            "Revenues",
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "SalesRevenueNet",
        ),
    ),
    LineItem("ebit", _one_of("operating income", "OperatingIncomeLoss")),
    LineItem(
        "pretax_income",
        _one_of(
            "pretax income",
            f"{_PRETAX}ExtraordinaryItemsNoncontrollingInterest",
            f"{_PRETAX}MinorityInterestAndIncomeLossFromEquityMethodInvestments",
        ),
    ),
    LineItem("tax_expense", _one_of("tax expense", "IncomeTaxExpenseBenefit")),
    LineItem(
        "d_and_a",
        _one_of(
            "D&A",
            "DepreciationDepletionAndAmortization",
            "DepreciationAmortizationAndAccretionNet",
            "DepreciationAndAmortization",
            Tags(("Depreciation", "AmortizationOfIntangibleAssets")),
        ),
    ),
    LineItem(
        "capex",
        _one_of(
            "capex",
            "PaymentsToAcquirePropertyPlantAndEquipment",
            "PaymentsToAcquireProductiveAssets",
        ),
        excluded=("PaymentsToAcquireEquipmentOnLease", "equipment bought to lease out"),
    ),
    LineItem("current_assets", _one_of("current assets", "AssetsCurrent"), instant=True),
    LineItem(
        "current_liabilities", _one_of("current liabilities", "LiabilitiesCurrent"), instant=True
    ),
    LineItem("cash", _one_of("cash", "CashAndCashEquivalentsAtCarryingValue"), instant=True),
    LineItem(
        "total_debt",  # finance leases are left out
        (
            Part(
                "long-term debt",
                (
                    Tags(("LongTermDebtNoncurrent",)),
                    Tags(("LongTermDebtAndCapitalLeaseObligations",)),
                ),
            ),
            *_SHORT_TERM_DEBT,
        ),
        instant=True,
    ),
    LineItem("short_term_debt", _SHORT_TERM_DEBT, instant=True),  # also part of total_debt
    LineItem(
        "diluted_shares",
        _one_of("diluted shares", "WeightedAverageNumberOfDilutedSharesOutstanding"),
        unit="shares",
    ),
)
