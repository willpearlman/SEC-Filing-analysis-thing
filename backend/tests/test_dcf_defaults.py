import csv
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app.dcf import DcfError, MissingInputError, value
from app.dcf_defaults import derive
from app.export_dcf import _write, input_rows, result_rows, summary
from app.statements import AnnualStatement, Figure, SourceFact, StatementItem

D = Decimal
# Newest first. Revenue grows 10% a year.
YEARS = {
    2024: {"revenue": "1464.1", "ebit": "300", "tax_expense": "50"},
    2023: {"revenue": "1331", "ebit": "200"},
    2022: {"revenue": "1210", "ebit": "100"},
    2021: {"revenue": "1100", "ebit": "999"},
    2020: {"revenue": "1000", "ebit": "999", "tax_expense": "30"},
}
COMMON = {
    "pretax_income": "200",
    "tax_expense": "40",
    "d_and_a": "30",
    "capex": "40",
    "current_assets": "500",
    "cash": "100",
    "current_liabilities": "350",
    "short_term_debt": "50",
    "total_debt": "250",
    "diluted_shares": "10",
}


def figure(item, amount, year_end, note=None):
    source = SourceFact(
        f"us-gaap:{item}", "USD", None, year_end, D(amount), None, "acc", year_end, "https://x.test"
    )
    return StatementItem(*[Figure(D(amount), (source,), note)] * 2)


@pytest.fixture
def statements():
    return [
        AnnualStatement(
            end := date(year, 12, 31),
            {item: figure(item, amount, end) for item, amount in (COMMON | values).items()},
        )
        for year, values in YEARS.items()
    ]


def test_derives_each_assumption(statements):
    a = derive(statements).assumptions
    three_years = D("1464.1") + 1331 + 1210
    assert a.revenue == D("1464.1")
    assert round(a.year1_growth, 12) == D("0.1")
    assert a.ebit_margin == 600 / three_years  # the 999s are outside the 3 years
    assert a.tax_rate == D(200) / 1000  # all 5 years
    assert a.d_and_a_rate == 90 / three_years
    assert a.capex_rate == 120 / three_years
    # Excludes cash and short-term debt: (500 - 100) - (350 - 50) = 100 a year
    assert a.working_capital_rate == 300 / three_years
    assert (a.wacc, a.terminal_growth) == (D("0.09"), D("0.025"))
    assert (a.debt, a.cash, a.diluted_shares) == (250, 100, 10)


def test_missing_line_item_is_named_with_its_year_and_reason(statements):
    statements[1].items["capex"] = StatementItem(None, None, "Not in filing")
    with pytest.raises(MissingInputError) as error:
        derive(statements)
    assert error.value.items == ("capex (2023-12-31): Not in filing",)


def test_items_missing_only_in_years_not_used_are_fine(statements):
    statements[4].items["capex"] = StatementItem(None, None, "Not in filing")
    assert derive(statements)


def test_needs_five_years(statements):
    with pytest.raises(MissingInputError, match="only 4 available"):
        derive(statements[:4])


def test_gap_between_years_is_an_error(statements):
    statements[4] = replace(statements[4], period_end=date(2019, 12, 31))
    with pytest.raises(MissingInputError, match="between 2019-12-31 and 2021-12-31"):
        derive(statements)


def test_losses_leave_no_tax_rate(statements):
    statements[0].items["pretax_income"] = figure("pretax_income", "-800", date(2024, 12, 31))
    with pytest.raises(DcfError, match="tax rate cannot be derived"):
        derive(statements)


def test_statement_notes_are_carried_over(statements):
    noted = figure("total_debt", "250", date(2024, 12, 31), "Excludes short-term debt")
    statements[0].items["total_debt"] = noted
    assert derive(statements).notes == ("total_debt (2024-12-31): Excludes short-term debt",)


def test_export_keeps_results_out_of_the_input_file(statements, tmp_path):
    defaults = derive(statements)
    result = value(defaults.assumptions)
    _write(tmp_path / "in.csv", input_rows("EXMP", statements, defaults))
    _write(tmp_path / "out.csv", result_rows(result))

    inputs = list(csv.DictReader((tmp_path / "in.csv").open(encoding="utf-8")))
    assert {row["section"] for row in inputs} == {"company", "reported", "assumption", "method"}
    values = {row["value"] for row in inputs}
    outputs = {row[0]: row[1:] for row in csv.reader((tmp_path / "out.csv").open()) if row}
    assert D(outputs["value_per_share"][0]) == result.value_per_share
    for name in ("fcff", "enterprise_value", "equity_value", "value_per_share"):
        assert values.isdisjoint(outputs[name])


def test_summary_shows_scenarios_and_grid(statements):
    text = summary("EXMP", derive(statements))
    assert all(name in text for name in ("bear", "base", "bull", "10.00%", "3.00%"))
