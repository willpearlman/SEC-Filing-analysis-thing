"""What the LLM extracts from a 10-K, and the checks each item must pass."""

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from app.config import PROMPTS_DIR
from app.filing_text import Sections
from app.llm import Request

MIN_QUOTE_WORDS = 5


class Category(StrEnum):
    REVENUE_DRIVER = "revenue_driver"
    MAJOR_RISK = "major_risk"
    CAPEX_COMMENTARY = "capex_commentary"


class Metric(StrEnum):
    REVENUE = "revenue"
    OPERATING_INCOME = "operating_income"
    CAPEX = "capex"


class Year(StrEnum):
    LATEST = "latest"
    PRIOR = "prior"
    TWO_YEARS_PRIOR = "two_years_prior"


class Unit(StrEnum):
    DOLLARS = "dollars"
    THOUSANDS = "thousands"
    MILLIONS = "millions"
    BILLIONS = "billions"


SCALE = {
    Unit.DOLLARS: Decimal(1),
    Unit.THOUSANDS: Decimal(10**3),
    Unit.MILLIONS: Decimal(10**6),
    Unit.BILLIONS: Decimal(10**9),
}


class Insight(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: Category
    quote: str
    summary: str


class Insights(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[Insight]


class ExtractedFigure(BaseModel):
    model_config = ConfigDict(extra="forbid")
    metric: Metric
    year: Year
    quote: str
    value_as_printed: str
    unit: Unit


class Financials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    figures: list[ExtractedFigure]


@dataclass(frozen=True)
class Amount:
    value: Decimal
    rounding: Decimal  # the size of one unit in the last printed digit


def make_requests(
    cik: str, accession_number: str, sections: Sections, version: str, run: int
) -> list[Request]:
    return [
        Request(
            cik=cik,
            accession_number=accession_number,
            kind=kind,
            prompt_version=version,
            run=run,
            prompt=(PROMPTS_DIR / version / f"{kind}.md").read_text(encoding="utf-8"),
            text=text,
            schema=schema,
        )
        for kind, text, schema in (
            ("insights", sections.narrative, Insights),
            ("financials", sections.statements, Financials),
        )
    ]


def quote_problem(quote: str, source: str) -> str | None:
    """Return why a quote is rejected, or None if it is really in the source."""
    if not _normalize(quote):
        return "empty quote"
    if _normalize(quote) not in _normalize(source):
        return "quote is not in the source text"
    return None


def insight_problem(insight: Insight, source: str) -> str | None:
    if problem := quote_problem(insight.quote, source):
        return problem
    if len(insight.quote.split()) < MIN_QUOTE_WORDS:
        return f"quote is under {MIN_QUOTE_WORDS} words"
    return None


def figure_problem(figure: ExtractedFigure, source: str) -> str | None:
    if problem := quote_problem(figure.quote, source):
        return problem
    digits = re.search(r"\d[\d,.]*\d|\d", figure.value_as_printed)
    if digits is None or parse_amount(figure) is None:
        return "value is not a number"
    # Compare whole numbers, so 41 does not match inside 9,041.
    if digits[0] not in re.findall(r"\d[\d,.]*\d|\d", figure.quote):
        return "number is not in the quote"
    return None


def parse_amount(figure: ExtractedFigure) -> Amount | None:
    """Turn the printed number and its unit into dollars."""
    printed = _normalize(figure.value_as_printed).replace(" ", "")
    match = re.fullmatch(r"(\(|-)?\$?(\(|-)?([\d,]*\.?\d+)\)?", printed)
    if match is None:
        return None
    number = Decimal(match[3].replace(",", ""))
    scale = SCALE[figure.unit]
    if (match[1] or match[2]) and figure.metric != Metric.CAPEX:
        number = -number  # capex is a cash outflow, reported to the SEC as a positive number
    return Amount(number * scale, scale.scaleb(number.as_tuple().exponent))


def _normalize(text: str) -> str:
    """Ignore only spacing and the style of quote marks and dashes."""
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"[\u2018\u2019\u201b]", "'", text)
    text = re.sub(r"[\u201c\u201d]", '"', text)
    text = re.sub(r"[\u2010-\u2015\u2212]", "-", text)
    return re.sub(r"\s+", " ", text).strip()
