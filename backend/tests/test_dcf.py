import subprocess
import sys
from dataclasses import fields, replace
from decimal import Decimal

import pytest

from app.dcf import Assumptions, DcfError, MissingInputError, scenarios, sensitivity, value

D = Decimal
CENT = D("0.01")


def assumptions(**overrides):
    # Each year: EBIT 200, tax 50, D&A 30, capex 40, so FCFF is 140 with no growth.
    fields = {
        "revenue": "1000",
        "year1_growth": "0",
        "ebit_margin": "0.20",
        "tax_rate": "0.25",
        "d_and_a_rate": "0.03",
        "capex_rate": "0.04",
        "working_capital_rate": "0.10",
        "wacc": "0.10",
        "terminal_growth": "0",
        "debt": "300",
        "cash": "100",
        "diluted_shares": "10",
    }
    return Assumptions(**{k: D(v) for k, v in (fields | overrides).items()})


GROWING = assumptions(year1_growth="0.10", terminal_growth="0.02")


# Normal cases, checked against results worked out by hand


def test_flat_company_is_a_perpetuity():
    result = value(assumptions())
    assert [y.fcff for y in result.forecast] == [140] * 5
    assert result.enterprise_value.quantize(CENT) == 1400  # 140 / 10%
    assert result.equity_value.quantize(CENT) == 1200  # less debt 300, plus cash 100
    assert result.value_per_share.quantize(CENT) == 120
    assert result.warnings == ()


def test_steady_growth_matches_the_gordon_formula():
    result = value(assumptions(year1_growth="0.02", terminal_growth="0.02"))
    first_year = D(1020) * D("0.14") - D(20) * D("0.10")
    assert result.forecast[0].fcff == first_year
    expected = first_year / (D("0.10") - D("0.02"))
    assert result.enterprise_value.quantize(CENT) == expected.quantize(CENT)


def test_growth_steps_evenly_to_the_terminal_rate():
    forecast = value(GROWING).forecast
    assert [y.growth for y in forecast] == [D(g) for g in ("0.10", "0.08", "0.06", "0.04", "0.02")]
    assert [y.revenue for y in forecast[:3]] == [1100, 1188, D("1259.28")]


def test_fcff_lines_in_the_first_year():
    year = value(GROWING).forecast[0]
    assert (year.ebit, year.tax, year.d_and_a, year.capex) == (220, 55, 33, 44)
    assert year.working_capital_change == 10
    assert year.fcff == 220 - 55 + 33 - 44 - 10
    assert year.present_value.quantize(CENT) == D("130.91")  # 144 / 1.10


def test_negative_working_capital_releases_cash_when_growing():
    result = value(replace(GROWING, working_capital_rate=D("-0.10")))
    assert result.forecast[0].working_capital_change == -10


# Direction of each assumption when cash flows are positive


@pytest.mark.parametrize(
    ("name", "change", "raises_value"),
    [
        ("wacc", "0.01", False),
        ("terminal_growth", "0.01", True),
        ("year1_growth", "0.01", True),
        ("revenue", "100", True),
        ("ebit_margin", "0.01", True),
        ("tax_rate", "0.01", False),
        ("d_and_a_rate", "0.01", True),
        ("capex_rate", "0.01", False),
        ("working_capital_rate", "0.01", False),
        ("debt", "1", False),
        ("cash", "1", True),
        ("diluted_shares", "1", False),
    ],
)
def test_direction(name, change, raises_value):
    base = value(GROWING)
    assert all(y.fcff > 0 for y in base.forecast)
    changed = value(replace(GROWING, **{name: getattr(GROWING, name) + D(change)}))
    assert (changed.value_per_share > base.value_per_share) == raises_value
    assert changed.value_per_share != base.value_per_share


def test_higher_wacc_shrinks_a_loss_when_cash_flows_are_negative():
    losing = assumptions(ebit_margin="-0.20")
    higher = value(replace(losing, wacc=D("0.12")))
    assert value(losing).enterprise_value < higher.enterprise_value < 0


# Scenarios and sensitivity grid


def test_scenarios_change_only_growth_and_margin():
    cases = scenarios(GROWING)
    assert list(cases) == ["bear", "base", "bull"]
    assert cases["base"] == GROWING
    assert (cases["bear"].year1_growth, cases["bear"].ebit_margin) == (D("0.08"), D("0.18"))
    assert (cases["bull"].year1_growth, cases["bull"].ebit_margin) == (D("0.12"), D("0.22"))
    for case in cases.values():
        same = {"year1_growth": GROWING.year1_growth, "ebit_margin": GROWING.ebit_margin}
        assert replace(case, **same) == GROWING


@pytest.mark.parametrize("margin", ["0.20", "-0.20"])
def test_bear_is_below_base_and_bull_above(margin):
    cases = scenarios(replace(GROWING, ebit_margin=D(margin)))
    margins = [case.ebit_margin for case in cases.values()]
    assert margins == sorted(margins)
    if D(margin) > 0:
        values = [value(case).value_per_share for case in cases.values()]
        assert values == sorted(values)


def test_grid_is_centered_on_the_base_and_moves_the_right_way():
    grid = sensitivity(GROWING)
    assert [row[0].wacc for row in grid] == [
        D(w) for w in ("0.09", "0.095", "0.10", "0.105", "0.11")
    ]
    assert [c.terminal_growth for c in grid[0]] == [
        D(g) for g in ("0.015", "0.0175", "0.02", "0.0225", "0.025")
    ]
    assert grid[2][2].value_per_share == value(GROWING).value_per_share
    for row in grid:
        values = [cell.value_per_share for cell in row]
        assert values == sorted(values)
    for column in zip(*grid, strict=True):
        values = [cell.value_per_share for cell in column]
        assert values == sorted(values, reverse=True)


def test_grid_blanks_only_the_cells_that_cannot_be_valued():
    grid = sensitivity(replace(GROWING, wacc=D("0.03"), terminal_growth=D("0.02")))
    blank = {(c.wacc, c.terminal_growth) for row in grid for c in row if c.value_per_share is None}
    assert blank == {
        (D("0.02"), D("0.02")),
        (D("0.02"), D("0.0225")),
        (D("0.02"), D("0.025")),
        (D("0.025"), D("0.025")),
    }
    assert all("WACC" in c.error for row in grid for c in row if c.value_per_share is None)


# Errors and warnings


@pytest.mark.parametrize("wacc", ["0.02", "0.01"])
def test_wacc_must_exceed_terminal_growth(wacc):
    with pytest.raises(DcfError, match=r"WACC \(.*\) must be higher than terminal growth \(2.00%"):
        value(replace(GROWING, wacc=D(wacc)))


@pytest.mark.parametrize("name", [f.name for f in fields(Assumptions)])
@pytest.mark.parametrize("calculate", [value, scenarios, sensitivity])
def test_missing_input_stops_and_is_named(name, calculate):
    with pytest.raises(MissingInputError, match=name) as error:
        calculate(replace(GROWING, **{name: None}))
    assert error.value.items == (name,)


def test_every_missing_input_is_named():
    with pytest.raises(MissingInputError) as error:
        value(replace(GROWING, debt=None, tax_rate=None))
    assert error.value.items == ("tax_rate", "debt")


@pytest.mark.parametrize(
    ("name", "bad"),
    [
        ("diluted_shares", D(0)),
        ("revenue", D(0)),
        ("wacc", D(0)),
        ("year1_growth", D(-1)),
        ("ebit_margin", D("NaN")),
        ("cash", D("Infinity")),
        ("debt", 1.5),
    ],
)
def test_impossible_inputs_are_rejected_by_name(name, bad):
    with pytest.raises(DcfError, match=name):
        value(replace(GROWING, terminal_growth=D("-0.01"), **{name: bad}))


def test_zero_debt_and_cash_are_not_missing():
    result = value(replace(GROWING, debt=D(0), cash=D(0)))
    assert result.equity_value == result.enterprise_value


@pytest.mark.parametrize(
    ("overrides", "warning"),
    [
        ({"debt": "5000"}, "Equity value is negative"),
        ({"ebit_margin": "0"}, "Final-year cash flow"),
        ({"capex_rate": "0.046"}, "Capex"),
        ({"tax_rate": "-0.05"}, "Tax rate"),
    ],
)
def test_warnings(overrides, warning):
    assert any(warning in w for w in value(assumptions(**overrides)).warnings)


def test_engine_loads_without_database_or_network_libraries():
    code = (
        "import sys, app.dcf; "
        "sys.exit(any(m in sys.modules for m in ('sqlalchemy', 'psycopg', 'httpx', 'socket')))"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
