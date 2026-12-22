"""JSON API for the company page. Reads stored data only: no downloads and no paid LLM calls.

Amounts are sent as strings, so no digits are lost on the way to the browser.
"""

import gzip
from collections.abc import Iterator
from dataclasses import fields, replace
from datetime import date
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AfterValidator, BaseModel, ConfigDict
from sqlalchemy import case, create_engine, or_, select
from sqlalchemy.orm import Session

from app.config import DATA_DIR, SEC_CACHE_DIR
from app.db import database_url
from app.dcf import Assumptions, DcfError, MissingInputError, scenarios, sensitivity, value
from app.dcf_defaults import DERIVATIONS, Defaults, derive_available
from app.extraction import PROMPT_VERSION, Category, Insights, insight_problem
from app.filing_text import SectionNotFoundError, html_to_text, select_sections
from app.models import Company, Filing, LlmExtraction
from app.sec_client import cache_path
from app.seed import filing_text_path
from app.statements import load_statements

SEARCH_LIMIT = 20
LARGEST_EDIT = Decimal(10**18)
SMALLEST_EDIT = Decimal("1e-12")
ITEM_LABELS = {
    "revenue": "Revenue",
    "ebit": "EBIT",
    "pretax_income": "Pretax income",
    "tax_expense": "Tax expense",
    "d_and_a": "D&A",
    "capex": "Capex",
    "current_assets": "Current assets",
    "current_liabilities": "Current liabilities",
    "cash": "Cash",
    "total_debt": "Total debt",
    "diluted_shares": "Diluted shares",
}
ASSUMPTION_LABELS = {
    "year1_growth": "Year 1 growth",
    "ebit_margin": "EBIT margin",
    "tax_rate": "Tax rate",
    "d_and_a_rate": "D&A, % of revenue",
    "capex_rate": "Capex, % of revenue",
    "working_capital_rate": "Working capital, % of revenue increase",
    "wacc": "WACC",
    "terminal_growth": "Terminal growth",
}
REPORTED_LABELS = {
    "revenue": "Revenue",
    "debt": "Total debt",
    "cash": "Cash",
    "diluted_shares": "Diluted shares",
}


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class CompanyOut(Out):
    ticker: str
    name: str
    cik: str


class SourceOut(Out):
    tag: str
    unit: str
    value: Decimal
    period_start: date | None
    period_end: date
    accession_number: str
    filing_date: date
    filing_url: str


class FigureOut(Out):
    value: Decimal
    derived: bool
    note: str | None
    sources: list[SourceOut]


class CellOut(Out):
    latest: FigureOut | None
    original: FigureOut | None
    restated: bool
    missing_reason: str | None


class RowOut(Out):
    item: str
    label: str
    unit: Literal["USD", "shares"]
    cells: list[CellOut]


class FinancialsOut(Out):
    company: CompanyOut
    period_ends: list[date]
    rows: list[RowOut]


def _check_size(number: Decimal) -> Decimal:
    # Without this, a tiny request like 1e99999999 could tie up the server.
    # copy_abs, because abs() does math and fails on exactly the numbers to refuse.
    if number and not SMALLEST_EDIT <= number.copy_abs() <= LARGEST_EDIT:
        raise ValueError("The number is too large or too small")
    return number


Edit = Annotated[Decimal, AfterValidator(_check_size)]


class Overrides(BaseModel):
    """The user's own values. Anything left out keeps its default."""

    model_config = ConfigDict(extra="forbid")

    revenue: Edit | None = None
    year1_growth: Edit | None = None
    ebit_margin: Edit | None = None
    tax_rate: Edit | None = None
    d_and_a_rate: Edit | None = None
    capex_rate: Edit | None = None
    working_capital_rate: Edit | None = None
    wacc: Edit | None = None
    terminal_growth: Edit | None = None
    debt: Edit | None = None
    cash: Edit | None = None
    diluted_shares: Edit | None = None


class InputOut(Out):
    name: str
    label: str
    kind: Literal["assumption", "reported"]
    unit: Literal["fraction", "USD", "shares"]
    value: Decimal | None
    default: Decimal | None
    edited: bool
    how: str
    missing_reasons: list[str]


class ForecastOut(Out):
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


class ValuationOut(Out):
    forecast: list[ForecastOut]
    terminal_value: Decimal
    terminal_present_value: Decimal
    enterprise_value: Decimal
    equity_value: Decimal
    value_per_share: Decimal
    warnings: list[str]


class GridCellOut(Out):
    wacc: Decimal
    terminal_growth: Decimal
    value_per_share: Decimal | None
    error: str | None


class ResultOut(Out):
    valuation: ValuationOut
    scenarios: dict[str, Decimal | None]
    grid: list[list[GridCellOut]]


class DcfOut(Out):
    inputs: list[InputOut]
    result: ResultOut | None
    error: str | None  # why there is no result
    notes: list[str]


class InsightOut(Out):
    category: Category
    summary: str
    quote: str


class ExtractionsOut(Out):
    status: Literal["ready", "not_extracted"]
    filing_url: str | None = None
    period_end: date | None = None
    model: str | None = None
    prompt_version: str | None = None
    insights: list[InsightOut] = []
    rejected: int = 0


@lru_cache
def _engine(url: str):
    return create_engine(url, pool_pre_ping=True)


def get_session() -> Iterator[Session]:
    with Session(_engine(database_url())) as session:
        yield session


DbSession = Annotated[Session, Depends(get_session)]


def get_company(ticker: str, session: DbSession) -> Company:
    ticker = ticker.upper().replace(".", "-")
    company = session.scalar(select(Company).where(Company.ticker == ticker))
    if company is None:
        raise HTTPException(404, f"{ticker} is not available yet")
    return company


LoadedCompany = Annotated[Company, Depends(get_company)]
router = APIRouter(prefix="/api/companies")


@router.get("")
def search(session: DbSession, q: Annotated[str, Query(max_length=100)] = "") -> list[CompanyOut]:
    q = q.strip()
    return session.scalars(
        select(Company)
        .where(
            Company.ticker.is_not(None),
            or_(
                Company.ticker.istartswith(q.replace(".", "-"), autoescape=True),
                Company.name.icontains(q, autoescape=True),
            ),
        )
        .order_by(case((Company.ticker == q.upper(), 0), else_=1), Company.ticker)
        .limit(SEARCH_LIMIT)
    ).all()


@router.get("/{ticker}/financials")
def financials(company: LoadedCompany, session: DbSession) -> FinancialsOut:
    statements = load_statements(session, company.ticker)
    return FinancialsOut(
        company=CompanyOut.model_validate(company),
        period_ends=[s.period_end for s in statements],
        rows=[
            RowOut(
                item=item,
                label=label,
                unit="shares" if item == "diluted_shares" else "USD",
                cells=[CellOut.model_validate(s.items[item]) for s in statements],
            )
            for item, label in ITEM_LABELS.items()
        ],
    )


@router.post("/{ticker}/dcf")
def dcf(company: LoadedCompany, session: DbSession, overrides: Overrides) -> DcfOut:
    try:
        defaults = derive_available(load_statements(session, company.ticker))
    except DcfError as error:
        return DcfOut(inputs=[], result=None, error=str(error), notes=[])
    edits = {k: v for k, v in overrides.model_dump().items() if v is not None}
    for name in REPORTED_LABELS:
        if name in edits and getattr(defaults.assumptions, name) is not None:
            raise HTTPException(422, f"{REPORTED_LABELS[name]} is reported and cannot be changed")
    assumptions = replace(defaults.assumptions, **edits)
    result, error = None, None
    try:
        result = _calculate(assumptions)
    except MissingInputError as problem:
        labels = ASSUMPTION_LABELS | REPORTED_LABELS
        error = "Missing: " + "; ".join(labels[name] for name in problem.items)
    except DcfError as problem:
        error = str(problem)
    return DcfOut(
        inputs=_inputs(defaults, assumptions, edits),
        result=result,
        error=error,
        notes=defaults.notes,
    )


def _calculate(assumptions: Assumptions) -> ResultOut:
    valuation = value(assumptions)
    cases = {}
    for name, scenario in scenarios(assumptions).items():
        try:
            cases[name] = value(scenario).value_per_share
        except DcfError:
            cases[name] = None  # an extreme edit can push only the bear or bull case out of range
    return ResultOut(
        valuation=ValuationOut.model_validate(valuation),
        scenarios=cases,
        grid=[[GridCellOut.model_validate(c) for c in row] for row in sensitivity(assumptions)],
    )


def _inputs(
    defaults: Defaults, assumptions: Assumptions, edits: dict[str, Decimal]
) -> list[InputOut]:
    amounts = {"diluted_shares": "shares"} | dict.fromkeys(("revenue", "debt", "cash"), "USD")
    return [
        InputOut(
            name=field.name,
            label=(ASSUMPTION_LABELS | REPORTED_LABELS)[field.name],
            kind="reported" if field.name in REPORTED_LABELS else "assumption",
            unit=amounts.get(field.name, "fraction"),
            value=getattr(assumptions, field.name),
            default=getattr(defaults.assumptions, field.name),
            edited=field.name in edits,
            how=DERIVATIONS[field.name],
            missing_reasons=defaults.missing.get(field.name, ()),
        )
        for field in fields(Assumptions)
    ]


@router.get("/{ticker}/extractions")
def extractions(company: LoadedCompany, session: DbSession) -> ExtractionsOut:
    filing = session.scalar(
        select(Filing)
        .where(Filing.cik == company.cik, Filing.form == "10-K")
        .order_by(Filing.filing_date.desc())
        .limit(1)
    )
    row = filing and session.scalar(
        select(LlmExtraction)
        .where(
            LlmExtraction.cik == company.cik,
            LlmExtraction.accession_number == filing.accession_number,
            LlmExtraction.kind == "insights",
            LlmExtraction.prompt_version == PROMPT_VERSION,
            LlmExtraction.run == 1,
            LlmExtraction.output.is_not(None),
        )
        .order_by(LlmExtraction.id.desc())
        .limit(1)
    )
    if not row:
        return ExtractionsOut(status="not_extracted")
    source = _narrative(filing)
    if source is None:
        raise HTTPException(503, "The filing text is not saved here, so quotes cannot be checked")
    items = Insights.model_validate(row.output).items
    kept = [item for item in items if insight_problem(item, source) is None]
    return ExtractionsOut(
        status="ready",
        filing_url=filing.filing_url,
        period_end=filing.period_end,
        model=row.model,
        prompt_version=row.prompt_version,
        insights=[InsightOut.model_validate(item) for item in kept],
        rejected=len(items) - len(kept),
    )


def _narrative(filing: Filing) -> str | None:
    saved = filing_text_path(filing.accession_number, DATA_DIR)
    if saved.exists():
        return _read_saved_text(saved)
    html = cache_path(SEC_CACHE_DIR, filing.filing_url)
    return _read_html(html) if html.exists() else None


# Filings never change, so each is read once.
@lru_cache(maxsize=16)
def _read_saved_text(path: Path) -> str:
    return gzip.decompress(path.read_bytes()).decode()


@lru_cache(maxsize=16)
def _read_html(path: Path) -> str | None:
    try:
        text = html_to_text(path.read_text(encoding="utf-8", errors="replace"))
        return select_sections(text).narrative
    except SectionNotFoundError:
        return None
