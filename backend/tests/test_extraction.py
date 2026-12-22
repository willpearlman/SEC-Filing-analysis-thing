from decimal import Decimal

import pytest

from app.extraction import (
    ExtractedFigure,
    Insight,
    figure_problem,
    insight_problem,
    parse_amount,
    quote_problem,
)

SOURCE = (
    "Net sales rose 8% \u2013 driven by\nthe \u201cPro\u201d line.\n"
    "Capital expenditures (9,041) (12,715)"
)


def figure(
    value, *, metric="capex", unit="millions", quote="Capital expenditures (9,041) (12,715)"
):
    return ExtractedFigure(
        metric=metric, year="latest", quote=quote, value_as_printed=value, unit=unit
    )


@pytest.mark.parametrize(
    "quote",
    [
        "Net sales rose 8% \u2013 driven by\nthe \u201cPro\u201d line.",
        'Net sales rose 8% - driven by the "Pro" line.',  # only spacing and punctuation style
    ],
)
def test_verbatim_quote_is_accepted(quote):
    assert quote_problem(quote, SOURCE) is None


@pytest.mark.parametrize(
    "quote",
    [
        "Net sales rose 9% - driven by",
        "net sales rose 8%",
        "Net sales rose 8% ... line.",
        "Sales rose 8%",
        "",
        "   ",
    ],
)
def test_altered_or_empty_quote_is_rejected(quote):
    assert quote_problem(quote, SOURCE)


def test_insight_quote_needs_five_words():
    def insight(quote):
        return Insight(category="revenue_driver", quote=quote, summary="s")

    assert insight_problem(insight("Net sales rose 8%"), SOURCE) == "quote is under 5 words"
    assert insight_problem(insight("Net sales rose 8% \u2013"), SOURCE) is None


def test_figure_must_appear_in_its_quote_as_a_whole_number():
    assert figure_problem(figure("(9,041)"), SOURCE) is None
    for wrong in ("41", "9,042", "9041", "041"):
        assert figure_problem(figure(wrong), SOURCE) == "number is not in the quote"
    assert figure_problem(figure("n/a"), SOURCE) == "value is not a number"
    assert "not in the source" in figure_problem(figure("5", quote="Capex 5"), SOURCE)


@pytest.mark.parametrize(
    ("value", "metric", "unit", "expected"),
    [
        ("(9,041)", "capex", "millions", "9041000000"),
        ("$ (9,041 )", "capex", "millions", "9041000000"),
        ("9,041", "revenue", "thousands", "9041000"),
        ("(70)", "operating_income", "millions", "-70000000"),
        ("-70", "operating_income", "dollars", "-70"),
        ("\u221270", "operating_income", "dollars", "-70"),
        ("$1.25", "revenue", "billions", "1250000000"),
    ],
)
def test_units_and_signs_are_converted_in_python(value, metric, unit, expected):
    assert parse_amount(figure(value, metric=metric, unit=unit)).value == Decimal(expected)


def test_rounding_follows_the_last_printed_digit():
    assert parse_amount(figure("9,041")).rounding == 1_000_000
    assert parse_amount(figure("1.25", unit="billions")).rounding == 10_000_000
