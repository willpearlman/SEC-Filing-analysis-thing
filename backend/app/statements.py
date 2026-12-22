"""Turn stored XBRL facts into annual statements, keeping the source of every number."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Company, Fact, Filing
from app.tag_map import LINE_ITEMS, LineItem, Part

# A fiscal year is 52 or 53 weeks, or a calendar year. The filing's fy field is never used:
# it describes the filing, so prior-year figures in the same filing carry the wrong year.
MIN_YEAR_DAYS = 350
MAX_YEAR_DAYS = 380


@dataclass(frozen=True)
class SourceFact:
    tag: str
    unit: str
    period_start: date | None
    period_end: date
    value: Decimal | None
    missing_reason: str | None
    accession_number: str
    filing_date: date
    filing_url: str


@dataclass(frozen=True)
class Figure:
    value: Decimal
    sources: tuple[SourceFact, ...]
    note: str | None = None

    @property
    def derived(self) -> bool:
        return len(self.sources) > 1


@dataclass(frozen=True)
class StatementItem:
    """The latest filed figure and the first filed one, or neither and a reason."""

    latest: Figure | None
    original: Figure | None
    missing_reason: str | None = None

    @property
    def restated(self) -> bool:
        return (
            self.latest is not None
            and self.original is not None
            and self.latest.value != self.original.value
        )


@dataclass(frozen=True)
class AnnualStatement:
    period_end: date
    items: dict[str, StatementItem]


def load_statements(
    session: Session, ticker: str, years: int = 5, accession_number: str | None = None
) -> list[AnnualStatement]:
    """Return the latest annual statements, newest first.

    Pass an accession number to use only what that one filing reported.
    """
    cik = session.scalar(select(Company.cik).where(Company.ticker == ticker))
    if cik is None:
        raise LookupError(f"{ticker} is not loaded; run: ingest {ticker}")
    year_ends = session.scalars(
        select(Filing.period_end)
        .where(Filing.cik == cik, Filing.form == "10-K")
        .distinct()
        .order_by(Filing.period_end.desc())
        .limit(years)
    ).all()
    query = (
        select(Fact, Filing)
        .join(
            Filing,
            (Filing.cik == Fact.cik) & (Filing.accession_number == Fact.accession_number),
        )
        .where(Fact.cik == cik, Fact.period_end.in_(year_ends), Fact.tag.in_(_all_tags()))
    )
    if accession_number:
        query = query.where(Fact.accession_number == accession_number)
    facts = [
        SourceFact(
            tag=fact.tag,
            unit=fact.unit,
            period_start=fact.period_start,
            period_end=fact.period_end,
            value=fact.value,
            missing_reason=fact.missing_reason,
            accession_number=fact.accession_number,
            filing_date=filing.filing_date,
            filing_url=filing.filing_url,
        )
        for fact, filing in session.execute(query)
    ]
    return [build_statement(facts, year_end) for year_end in year_ends]


def build_statement(facts: Iterable[SourceFact], year_end: date) -> AnnualStatement:
    facts = [fact for fact in facts if fact.period_end == year_end]
    return AnnualStatement(year_end, {item.name: _select(item, facts) for item in LINE_ITEMS})


def _select(item: LineItem, facts: list[SourceFact]) -> StatementItem:
    filings: dict[tuple[date, str], dict[str, SourceFact]] = defaultdict(dict)
    nulls = []
    wanted = _item_tags(item)
    # The sort puts periods closest to a year last, so they win if a filing has two.
    for fact in sorted(facts, key=_distance_from_year, reverse=True):
        if fact.tag not in wanted or fact.unit != item.unit or not _is_annual(fact, item):
            continue
        if fact.value is None:
            nulls.append(fact)
        else:
            filings[fact.filing_date, fact.accession_number][fact.tag] = fact

    # Each figure comes from a single filing, so restated and original values never mix.
    figures = [
        figure for key in sorted(filings) if (figure := _figure(item, filings[key])) is not None
    ]
    if figures:
        return StatementItem(latest=figures[-1], original=figures[0])
    return StatementItem(None, None, _missing_reason(item, filings.values(), nulls))


def _is_annual(fact: SourceFact, item: LineItem) -> bool:
    if item.instant or fact.period_start is None:
        return item.instant and fact.period_start is None
    return MIN_YEAR_DAYS <= (fact.period_end - fact.period_start).days <= MAX_YEAR_DAYS


def _distance_from_year(fact: SourceFact) -> int:
    if fact.period_start is None:
        return 0
    return abs((fact.period_end - fact.period_start).days - 365)


def _figure(item: LineItem, filing: dict[str, SourceFact]) -> Figure | None:
    sources: list[SourceFact] = []
    notes = []
    for part in item.parts:
        found = _part_sources(part, filing)
        if found:
            sources += found
        elif part.required:
            return None
        else:
            notes.append(f"Excludes {part.name}: not reported")
    if item.excluded and (left_out := filing.get(_qualified(item.excluded[0]))):
        notes.append(f"Excludes {left_out.value:,} {left_out.unit} of {item.excluded[1]}")
    if len(item.parts) == 1 and len(sources) > 1:
        notes.append("Derived: " + " + ".join(source.tag for source in sources))
    value = sum((source.value for source in sources), Decimal(0))
    return Figure(value, tuple(sources), "; ".join(notes) or None)


def _part_sources(part: Part, filing: dict[str, SourceFact]) -> list[SourceFact]:
    for option in part.options:
        found = [filing[tag] for name in option.names if (tag := _qualified(name)) in filing]
        if len(found) == len(option.names) or (found and not option.need_all):
            return found
    return []


def _missing_reason(
    item: LineItem, filings: Iterable[dict[str, SourceFact]], nulls: list[SourceFact]
) -> str:
    filings = list(filings)
    missing = [
        part
        for part in item.parts
        if part.required and not any(_part_sources(part, filing) for filing in filings)
    ]
    if not missing:
        return "The parts of this total are never reported in the same filing"
    reason = "; ".join(
        f"No annual {part.name} reported. Tried: "
        + ", ".join(" + ".join(option.names) for option in part.options)
        for part in missing
    )
    stored = sorted({f"{fact.tag}: {fact.missing_reason}" for fact in nulls})
    return ". ".join([reason, *stored])


def _item_tags(item: LineItem) -> set[str]:
    tags = {_qualified(n) for part in item.parts for option in part.options for n in option.names}
    if item.excluded:
        tags.add(_qualified(item.excluded[0]))
    return tags


def _all_tags() -> set[str]:
    return set().union(*(_item_tags(item) for item in LINE_ITEMS))


def _qualified(name: str) -> str:
    return f"us-gaap:{name}"
