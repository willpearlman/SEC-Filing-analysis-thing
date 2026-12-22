from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from app.coverage import format_coverage
from app.ingest import NULL_REASON, ingest
from app.statements import SourceFact, build_statement, load_statements

YEAR_END = date(2024, 12, 31)
YEAR_START = date(2024, 1, 1)
INSTANT = {"start": None}
LONG_TERM = ("LongTermDebtNoncurrent", 100)
CURRENT = ("LongTermDebtCurrent", 20)


def fact(tag, value, *, filed=2025, start=YEAR_START, end=YEAR_END, unit="USD", reason=None):
    return SourceFact(
        tag=f"us-gaap:{tag}",
        unit=unit,
        period_start=start,
        period_end=end,
        value=None if value is None else Decimal(value),
        missing_reason=reason,
        accession_number=f"filing-{filed}",
        filing_date=date(filed, 2, 1),
        filing_url=f"https://example.test/{filed}",
    )


def select(name, *facts, year_end=YEAR_END):
    return build_statement(facts, year_end).items[name]


def tags(figure):
    return [source.tag.removeprefix("us-gaap:") for source in figure.sources]


# Different tags for the same item


def test_first_listed_tag_wins():
    contract = fact("RevenueFromContractWithCustomerExcludingAssessedTax", 90)
    item = select("revenue", contract, fact("Revenues", 100))
    assert item.latest.value == 100
    assert not item.latest.derived


@pytest.mark.parametrize(
    ("name", "tag"),
    [
        ("revenue", "RevenueFromContractWithCustomerExcludingAssessedTax"),
        ("revenue", "SalesRevenueNet"),
        ("d_and_a", "DepreciationAmortizationAndAccretionNet"),
        ("capex", "PaymentsToAcquireProductiveAssets"),
        (
            "pretax_income",
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxes"
            "MinorityInterestAndIncomeLossFromEquityMethodInvestments",
        ),
    ],
)
def test_falls_back_to_later_tags(name, tag):
    assert select(name, fact(tag, 7)).latest.value == 7


def test_d_and_a_is_derived_only_when_both_parts_exist():
    depreciation = fact("Depreciation", 30)
    both = select("d_and_a", depreciation, fact("AmortizationOfIntangibleAssets", 5))
    assert both.latest.value == 35
    assert both.latest.derived
    assert "Derived" in both.latest.note
    assert select("d_and_a", depreciation).latest is None


def test_capex_notes_equipment_bought_to_lease_out():
    item = select(
        "capex",
        fact("PaymentsToAcquirePropertyPlantAndEquipment", 50),
        fact("PaymentsToAcquireEquipmentOnLease", 1465),
    )
    assert item.latest.value == 50
    assert item.latest.note == "Excludes 1,465 USD of equipment bought to lease out"


# Annual periods identified by dates


@pytest.mark.parametrize("start", [date(2024, 10, 1), date(2024, 4, 1), date(2023, 1, 1), None])
def test_ignores_periods_that_are_not_one_year(start):
    assert select("revenue", fact("Revenues", 25, start=start)).latest is None


@pytest.mark.parametrize("weeks", [52, 53])
def test_accepts_52_and_53_week_years(weeks):
    start = date.fromordinal(YEAR_END.toordinal() - weeks * 7 + 1)
    assert select("revenue", fact("Revenues", 100, start=start)).latest.value == 100


def test_prior_year_figure_is_not_used_for_this_year():
    prior = fact("Revenues", 80, start=date(2023, 1, 1), end=date(2023, 12, 31))
    assert select("revenue", prior).latest is None
    assert select("revenue", prior, year_end=date(2023, 12, 31)).latest.value == 80


def test_balance_sheet_item_must_be_point_in_time():
    assert select("cash", fact("CashAndCashEquivalentsAtCarryingValue", 5)).latest is None
    assert select("cash", fact("CashAndCashEquivalentsAtCarryingValue", 5, **INSTANT)).latest


def test_other_units_are_ignored():
    assert select("revenue", fact("Revenues", 100, unit="EUR")).latest is None


# Restated values


def test_latest_filed_is_used_and_original_kept():
    item = select(
        "revenue",
        fact("Revenues", 95, filed=2026),
        fact("Revenues", 90, filed=2027),
        fact("Revenues", 100, filed=2025),
    )
    assert (item.latest.value, item.original.value, item.restated) == (90, 100, True)
    assert item.latest.sources[0].accession_number == "filing-2027"
    assert item.original.sources[0].accession_number == "filing-2025"


def test_restatement_under_a_different_tag_still_wins():
    item = select(
        "revenue",
        fact("Revenues", 100, filed=2025),
        fact("RevenueFromContractWithCustomerExcludingAssessedTax", 90, filed=2026),
    )
    assert (item.latest.value, item.original.value) == (90, 100)


def test_repeated_value_is_not_restated():
    item = select("revenue", fact("Revenues", 100), fact("Revenues", 100, filed=2026))
    assert not item.restated


# Missing items


def test_missing_item_is_null_with_the_tags_tried():
    item = select("ebit")
    assert (item.latest, item.original) == (None, None)
    assert item.missing_reason == "No annual operating income reported. Tried: OperatingIncomeLoss"


def test_missing_reason_includes_why_a_stored_fact_is_null():
    item = select("ebit", fact("OperatingIncomeLoss", None, reason=NULL_REASON))
    assert item.latest is None
    assert NULL_REASON in item.missing_reason


# Total debt


def debt(*pairs, filed=2025):
    return [fact(tag, value, filed=filed, **INSTANT) for tag, value in pairs]


@pytest.mark.parametrize(
    ("facts", "total"),
    [
        ([LONG_TERM, CURRENT, ("ShortTermBorrowings", 3), ("CommercialPaper", 2)], 123),
        ([LONG_TERM, CURRENT, ("CommercialPaper", 2)], 122),
        ([LONG_TERM, CURRENT, ("CommercialPaper", 2), ("OtherShortTermBorrowings", 1)], 123),
        (
            [
                ("LongTermDebtAndCapitalLeaseObligations", 200),
                ("LongTermDebtAndCapitalLeaseObligationsCurrent", 10),
                ("ShortTermBorrowings", 0),
            ],
            210,
        ),
        (
            [
                LONG_TERM,
                ("LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths", 30),
                ("ShortTermBorrowings", 1),
            ],
            131,
        ),
    ],
)
def test_total_debt(facts, total):
    item = select("total_debt", *debt(*facts))
    assert item.latest.value == total
    assert item.latest.note is None


def test_total_debt_notes_unreported_short_term_debt():
    item = select("total_debt", *debt(LONG_TERM, CURRENT))
    assert item.latest.value == 120
    assert item.latest.note == "Excludes short-term debt: not reported"


def test_total_debt_is_null_when_a_required_part_is_missing():
    item = select("total_debt", *debt(LONG_TERM))
    assert item.latest is None
    assert "current portion" in item.missing_reason


def test_total_debt_never_mixes_filings():
    item = select("total_debt", *debt(LONG_TERM), *debt(CURRENT, filed=2026))
    assert item.latest is None
    assert "same filing" in item.missing_reason


# From SEC fixture to printed table


def test_ingested_company(sec, migrated_db):
    ingest("EXMP", sec.client(), migrated_db)
    with Session(migrated_db) as session:
        statements = load_statements(session, "EXMP")
        with pytest.raises(LookupError, match="run: ingest NOPE"):
            load_statements(session, "NOPE")

    assert [s.period_end for s in statements] == [YEAR_END, date(2023, 12, 31)]
    # The fixture labels the restated 2023 figure fy 2024, as the SEC does.
    assert statements[0].items["revenue"].latest is None
    revenue = statements[1].items["revenue"]
    assert (revenue.latest.value, revenue.original.value) == (480, 500)
    assert revenue.latest.sources[0].filing_url.endswith("exmp-2024.htm")

    table = format_coverage("EXMP", statements)
    assert "restated, originally" in table
    assert "null" in table
