"""Discounted cash flow engine. Pure calculation: no database, network or file access."""

from collections.abc import Iterable
from dataclasses import dataclass, fields, replace
from decimal import Decimal

FORECAST_YEARS = 5
CAPEX_WARNING_RATIO = Decimal("1.5")
MAX_USUAL_TAX_RATE = Decimal("0.5")

SCENARIO_GROWTH_SHIFT = Decimal("0.02")
SCENARIO_MARGIN_SCALE = Decimal("0.1")
GRID_WACC_STEPS = tuple(Decimal(s) for s in ("-0.01", "-0.005", "0", "0.005", "0.01"))
GRID_GROWTH_STEPS = tuple(Decimal(s) for s in ("-0.005", "-0.0025", "0", "0.0025", "0.005"))


class DcfError(ValueError):
    """The calculation cannot run; the message says why."""


class MissingInputError(DcfError):
    def __init__(self, items: Iterable[str]) -> None:
        self.items = tuple(items)
        super().__init__("Missing DCF inputs: " + "; ".join(self.items))


@dataclass(frozen=True)
class Assumptions:
    """Rates are fractions (0.09 is 9%). None means missing and stops the calculation."""

    revenue: Decimal | None  # latest reported year
    year1_growth: Decimal | None  # moves in equal steps to terminal_growth by year 5
    ebit_margin: Decimal | None
    tax_rate: Decimal | None
    d_and_a_rate: Decimal | None  # share of revenue
    capex_rate: Decimal | None  # share of revenue
    working_capital_rate: Decimal | None  # share of each year's revenue increase
    wacc: Decimal | None
    terminal_growth: Decimal | None
    debt: Decimal | None
    cash: Decimal | None
    diluted_shares: Decimal | None


@dataclass(frozen=True)
class ForecastYear:
    year: int
    growth: Decimal
    revenue: Decimal
    ebit: Decimal
    tax: Decimal
    d_and_a: Decimal
    capex: Decimal
    working_capital_change: Decimal
    fcff: Decimal
    discount_factor: Decimal
    present_value: Decimal


@dataclass(frozen=True)
class Valuation:
    forecast: tuple[ForecastYear, ...]
    terminal_value: Decimal
    terminal_present_value: Decimal
    enterprise_value: Decimal
    equity_value: Decimal
    value_per_share: Decimal
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class GridCell:
    wacc: Decimal
    terminal_growth: Decimal
    value_per_share: Decimal | None
    error: str | None = None


def value(a: Assumptions) -> Valuation:
    """Value a company from cash flows received at each year-end."""
    _check(a)
    forecast = []
    revenue = a.revenue
    for year, growth in enumerate(_growth_path(a), start=1):
        previous, revenue = revenue, revenue * (1 + growth)
        ebit = revenue * a.ebit_margin
        tax = ebit * a.tax_rate
        d_and_a = revenue * a.d_and_a_rate
        capex = revenue * a.capex_rate
        working_capital_change = (revenue - previous) * a.working_capital_rate
        fcff = ebit - tax + d_and_a - capex - working_capital_change
        discount_factor = 1 / (1 + a.wacc) ** year
        forecast.append(
            ForecastYear(
                year=year,
                growth=growth,
                revenue=revenue,
                ebit=ebit,
                tax=tax,
                d_and_a=d_and_a,
                capex=capex,
                working_capital_change=working_capital_change,
                fcff=fcff,
                discount_factor=discount_factor,
                present_value=fcff * discount_factor,
            )
        )
    last = forecast[-1]
    terminal_value = last.fcff * (1 + a.terminal_growth) / (a.wacc - a.terminal_growth)
    terminal_present_value = terminal_value * last.discount_factor
    enterprise_value = sum(y.present_value for y in forecast) + terminal_present_value
    equity_value = enterprise_value - a.debt + a.cash
    return Valuation(
        forecast=tuple(forecast),
        terminal_value=terminal_value,
        terminal_present_value=terminal_present_value,
        enterprise_value=enterprise_value,
        equity_value=equity_value,
        value_per_share=equity_value / a.diluted_shares,
        warnings=tuple(_warnings(a, last.fcff, equity_value)),
    )


def scenarios(base: Assumptions) -> dict[str, Assumptions]:
    """Bear and bull change year 1 growth and EBIT margin only."""
    _check(base)

    def shifted(direction: int) -> Assumptions:
        # abs() keeps bear below base even when the margin is negative.
        margin_change = abs(base.ebit_margin) * SCENARIO_MARGIN_SCALE
        return replace(
            base,
            year1_growth=base.year1_growth + direction * SCENARIO_GROWTH_SHIFT,
            ebit_margin=base.ebit_margin + direction * margin_change,
        )

    return {"bear": shifted(-1), "base": base, "bull": shifted(1)}


def sensitivity(base: Assumptions) -> list[list[GridCell]]:
    """Value per share by WACC (rows) and terminal growth (columns), centered on the base."""
    _check(base)
    return [
        [_cell(base, base.wacc + w, base.terminal_growth + g) for g in GRID_GROWTH_STEPS]
        for w in GRID_WACC_STEPS
    ]


def _cell(base: Assumptions, wacc: Decimal, terminal_growth: Decimal) -> GridCell:
    try:
        result = value(replace(base, wacc=wacc, terminal_growth=terminal_growth))
    except DcfError as error:
        return GridCell(wacc, terminal_growth, None, str(error))
    return GridCell(wacc, terminal_growth, result.value_per_share)


def _growth_path(a: Assumptions) -> list[Decimal]:
    step = (a.terminal_growth - a.year1_growth) / (FORECAST_YEARS - 1)
    return [a.year1_growth + step * i for i in range(FORECAST_YEARS)]


def _check(a: Assumptions) -> None:
    missing = [f.name for f in fields(a) if getattr(a, f.name) is None]
    if missing:
        raise MissingInputError(missing)
    for field in fields(a):
        number = getattr(a, field.name)
        if not isinstance(number, Decimal) or not number.is_finite():
            raise DcfError(f"{field.name} must be a finite Decimal, got {number!r}")
    for name in ("revenue", "diluted_shares", "wacc"):
        if getattr(a, name) <= 0:
            raise DcfError(f"{name} must be above zero, got {getattr(a, name)}")
    for name in ("year1_growth", "terminal_growth"):
        if getattr(a, name) <= -1:
            raise DcfError(f"{name} must be above -100%, got {getattr(a, name):.2%}")
    if a.wacc <= a.terminal_growth:
        raise DcfError(
            f"WACC ({a.wacc:.2%}) must be higher than terminal growth ({a.terminal_growth:.2%})"
        )


def _warnings(a: Assumptions, final_fcff: Decimal, equity_value: Decimal) -> list[str]:
    warnings = []
    if final_fcff <= 0:
        warnings.append("Final-year cash flow is not positive, so the terminal value is not either")
    if equity_value < 0:
        warnings.append("Equity value is negative")
    if a.capex_rate > a.d_and_a_rate * CAPEX_WARNING_RATIO:
        warnings.append(
            f"Capex ({a.capex_rate:.1%} of revenue) is over {CAPEX_WARNING_RATIO} times "
            f"D&A ({a.d_and_a_rate:.1%}) and is assumed to stay that high forever"
        )
    if not 0 <= a.tax_rate <= MAX_USUAL_TAX_RATE:
        warnings.append(f"Tax rate of {a.tax_rate:.1%} is unusual")
    return warnings
