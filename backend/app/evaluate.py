"""Score LLM extraction against XBRL values and write docs/eval_results.md."""

import argparse
import csv
import hashlib
import random
import sys
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import anthropic
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.config import (
    DOCS_DIR,
    PROMPTS_DIR,
    SEC_CACHE_DIR,
    anthropic_api_key,
    llm_model,
    llm_spend_cap,
    load_env,
    sec_user_agent,
)
from app.db import database_url
from app.extraction import (
    ExtractedFigure,
    Financials,
    Insight,
    Insights,
    Metric,
    Year,
    figure_problem,
    insight_problem,
    parse_amount,
)
from app.filing_text import SectionNotFoundError, Sections, html_to_text, select_sections
from app.ingest import ingest
from app.llm import EFFORT, LlmError, Request, run_all, total_spent
from app.models import Company, Filing, LlmExtraction
from app.sec_client import SecClient, SecError
from app.statements import load_statements

TUNING = ("AAPL", "MSFT", "WMT", "KO", "CAT")
FINAL = ("NVDA", "HD", "PG", "UPS", "MCD")
VERSIONS = ("v1", "v2")
RUNS = 3
REVIEW_PER_COMPANY = 4
REVIEW_SEED = 5
STATEMENT_ITEMS = {
    Metric.REVENUE: "revenue",
    Metric.OPERATING_INCOME: "ebit",
    Metric.CAPEX: "capex",
}
OUTCOMES = ("correct", "wrong", "rejected", "missing", "failed")

Target = tuple[Metric, Year]


@dataclass(frozen=True)
class Case:
    """One company's latest 10-K, with the XBRL values from that same filing."""

    ticker: str
    cik: str
    accession_number: str
    filing_url: str
    sections: Sections | None
    section_error: str | None
    truth: dict[Target, Decimal]


@dataclass(frozen=True)
class Score:
    ticker: str
    run: int
    target: Target
    outcome: str
    detail: str = ""


@dataclass
class Results:
    """Everything measured for one prompt version on one set of companies."""

    scores: list[Score] = field(default_factory=list)
    accepted: list[tuple[Case, int, Insight]] = field(default_factory=list)
    rejected: list[tuple[Case, int, Insight, str]] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    figures_returned: int = 0
    figures_rejected: int = 0
    filing_runs: int = 0  # filings times runs, the base for every per-filing number
    cost: Decimal = Decimal(0)
    input_tokens: int = 0
    output_tokens: int = 0

    def count(self, outcome: str, run: int | None = None) -> int:
        return sum(s.outcome == outcome and run in (None, s.run) for s in self.scores)

    def accuracy(self, run: int | None = None) -> float:
        total = sum(run in (None, s.run) for s in self.scores)
        return self.count("correct", run) / total if total else 0.0


def score_figures(
    case: Case, run: int, figures: Iterable[ExtractedFigure]
) -> tuple[list[Score], int]:
    """Score each expected value once. Returns the scores and how many figures were rejected."""
    source = case.sections.statements
    answers: dict[Target, ExtractedFigure] = {}
    problems: dict[Target, str] = {}
    rejected = 0
    for figure in figures:
        target = (figure.metric, figure.year)
        if problem := figure_problem(figure, source):
            rejected += 1
            problems.setdefault(target, f"{problem}: {figure.quote!r}")
        else:
            answers.setdefault(target, figure)  # the first valid answer counts
    scores = []
    for target, expected in case.truth.items():
        if target in answers:
            amount = parse_amount(answers[target])
            if abs(amount.value - expected) <= amount.rounding / 2:
                scores.append(Score(case.ticker, run, target, "correct"))
                continue
            detail = f"got {amount.value:,}, XBRL has {expected:,}"
            if _is_wrong_unit(amount.value, expected):
                detail += " (wrong unit)"
            detail += f". Quote: {answers[target].quote!r}"
            scores.append(Score(case.ticker, run, target, "wrong", detail))
        elif target in problems:
            scores.append(Score(case.ticker, run, target, "rejected", problems[target]))
        else:
            scores.append(Score(case.ticker, run, target, "missing"))
    return scores, rejected


def _is_wrong_unit(value: Decimal, expected: Decimal) -> bool:
    return expected != 0 and any(
        value == expected * Decimal(1000) ** n for n in (-3, -2, -1, 1, 2, 3)
    )


def load_case(session: Session, sec: SecClient, ticker: str) -> Case:
    if session.scalar(select(Company.cik).where(Company.ticker == ticker)) is None:
        ingest(ticker, sec, session.get_bind())
    filing = session.scalars(
        select(Filing)
        .join(Company, Company.cik == Filing.cik)
        .where(Company.ticker == ticker, Filing.form == "10-K")
        .order_by(Filing.filing_date.desc())
        .limit(1)
    ).one()
    statements = load_statements(session, ticker, len(Year), filing.accession_number)
    truth = {
        (metric, year): figure.value
        for metric, item in STATEMENT_ITEMS.items()
        for year, statement in zip(Year, statements, strict=False)
        if (figure := statement.items[item].latest)
    }
    try:
        sections = select_sections(html_to_text(sec.filing_html(filing.filing_url)))
        error = None
    except SectionNotFoundError as problem:
        sections, error = None, str(problem)
    return Case(
        ticker, filing.cik, filing.accession_number, filing.filing_url, sections, error, truth
    )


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


def evaluate(
    session: Session,
    client: anthropic.Anthropic,
    model: str,
    cap: Decimal,
    cases: list[Case],
    versions: Iterable[str],
    runs: int,
) -> dict[str, Results]:
    results = {version: Results() for version in versions}
    jobs = {}
    for version in results:
        for case in cases:
            for run in range(1, runs + 1):
                results[version].filing_runs += 1
                if case.sections is None:
                    message = f"{case.ticker} run {run}: {case.section_error}"
                    _record_failure(results[version], case, run, message, "financials")
                    continue
                for request in make_requests(
                    case.cik, case.accession_number, case.sections, version, run
                ):
                    jobs[request] = case
    for request, row in run_all(session, client, model, cap, jobs):
        _record(results[request.prompt_version], jobs[request], request.run, row)
    for result in results.values():
        # Calls finish in any order; sort so the report is the same every time.
        result.scores.sort(key=lambda s: (s.ticker, s.run, s.target))
        result.accepted.sort(key=lambda a: (a[0].ticker, a[1], a[2].category, a[2].quote))
        result.rejected.sort(key=lambda r: (r[0].ticker, r[1], r[2].category, r[2].quote))
        result.failures.sort()
    return results


def _record(result: Results, case: Case, run: int, row: LlmExtraction) -> None:
    result.cost += row.cost_usd
    result.input_tokens += row.input_tokens
    result.output_tokens += row.output_tokens
    if row.error:
        message = f"{case.ticker} run {run} {row.kind}: {row.error}"
        _record_failure(result, case, run, message, row.kind)
    elif row.kind == "financials":
        figures = Financials.model_validate(row.output).figures
        scores, rejected = score_figures(case, run, figures)
        result.scores += scores
        result.figures_returned += len(figures)
        result.figures_rejected += rejected
    else:
        for insight in Insights.model_validate(row.output).items:
            if problem := insight_problem(insight, case.sections.narrative):
                result.rejected.append((case, run, insight, problem))
            else:
                result.accepted.append((case, run, insight))


def _record_failure(result: Results, case: Case, run: int, message: str, kind: str) -> None:
    result.failures.append(message)
    if kind == "financials":
        result.scores += [Score(case.ticker, run, t, "failed", message) for t in case.truth]


def report(
    model: str, tuning: dict[str, Results], final: dict[str, Results], runs: int, spent: Decimal
) -> str:
    lines = [
        "# LLM extraction: evaluation results",
        "",
        f"Written by `evaluate` on {datetime.now(UTC):%Y-%m-%d}. "
        "Results are reported as they came out, including failures.",
        "",
        f"- Model: `{model}`, effort `{EFFORT}`, {runs} runs per filing",
        *(f"- Prompt {v}: `{prompt_hash(v)}` (hash of the files in `prompts/{v}/`)" for v in final),
        f"- Total API spending so far, tuning included: ${spent:.4f}",
        "",
        "## Final scores: companies not used for tuning",
        "",
        f"Companies: {', '.join(FINAL)}. This is the result to rely on.",
        "",
        *_summary(final, runs),
        "",
        "### Accuracy by figure",
        "",
        *_breakdown(final),
        "",
        "## Tuning scores",
        "",
        f"Companies: {', '.join(TUNING)}. v2 was adjusted on these, so expect them to flatter v2.",
        "",
        *_summary(tuning, runs),
        "",
        "## How to read this",
        "",
        "- **Accuracy:** correct figures out of all expected figures: revenue, operating income "
        "and capex for 3 years per filing. Rejected, missing and failed figures count against it.",
        "- **Correct:** matches the XBRL value from the same filing, to the filing's own rounding.",
        "- **Rejected:** the quote was not in the text sent, or did not contain the number.",
        "- **Small sample:** 5 companies per set. Repeat runs show how much answers vary, but they "
        "are not new evidence, so a gap of a few points between v1 and v2 may be chance.",
        "- **Insights:** a kept quote proves the text exists, not that the insight is useful or "
        "that the summary is right. That needs human review: see `docs/insight_review.csv`.",
        *_ceiling_note(final),
        "- **Memory:** the model may have seen some of these filings in training.",
        "",
        "## Every error on the final companies",
        "",
    ]
    for version, result in final.items():
        lines += [f"### {version}", "", *_errors(result), ""]
    return "\n".join(lines).rstrip() + "\n"


def _ceiling_note(results: dict[str, Results]) -> list[str]:
    if any(r.accuracy() < 1 for r in results.values()):
        return []
    return [
        "- **Too easy to compare on accuracy:** every version got every figure right, so this test "
        "cannot show which is more accurate. The model is sent only the two statements that hold "
        "the figures, from large companies with clear labels. Expect lower scores on messier "
        "filings."
    ]


def prompt_hash(version: str) -> str:
    text = "".join(
        path.read_text(encoding="utf-8") for path in sorted((PROMPTS_DIR / version).glob("*.md"))
    )
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def _summary(results: dict[str, Results], runs: int) -> list[str]:
    def row(label: str, cell) -> str:
        return f"| {label} | " + " | ".join(cell(r) for r in results.values()) + " |"

    def insight_rate(r: Results) -> str:
        return _rate(len(r.rejected), len(r.rejected) + len(r.accepted))

    return [
        "| | " + " | ".join(results) + " |",
        "|---|" + "---|" * len(results),
        row("**Accuracy**", lambda r: f"**{_rate(r.count('correct'), len(r.scores))}**"),
        row(
            "Accuracy in each run",
            lambda r: ", ".join(f"{r.accuracy(n):.1%}" for n in range(1, runs + 1)),
        ),
        *(row(o.capitalize(), lambda r, o=o: str(r.count(o))) for o in OUTCOMES[1:]),
        row("**Insight quotes rejected**", lambda r: f"**{insight_rate(r)}**"),
        row("Figure quotes rejected", lambda r: _rate(r.figures_rejected, r.figures_returned)),
        row("Insights kept per filing", lambda r: f"{len(r.accepted) / r.filing_runs:.1f}"),
        row("Failed calls", lambda r: str(len(r.failures))),
        row("**Cost per filing**", lambda r: f"**${r.cost / r.filing_runs:.4f}**"),
        row(
            "Tokens per filing (in / out)",
            lambda r: f"{r.input_tokens // r.filing_runs:,} / {r.output_tokens // r.filing_runs:,}",
        ),
    ]


def _breakdown(results: dict[str, Results]) -> list[str]:
    lines = ["| | " + " | ".join(results) + " |", "|---|" + "---|" * len(results)]
    for metric in Metric:
        cells = []
        for result in results.values():
            outcomes = Counter(s.outcome for s in result.scores if s.target[0] == metric)
            cells.append(_rate(outcomes["correct"], outcomes.total()))
        lines.append(f"| {metric.replace('_', ' ')} | " + " | ".join(cells) + " |")
    return lines


def _errors(result: Results) -> list[str]:
    lines = [f"- Failed call: {failure}" for failure in result.failures]
    lines += [
        f"- {s.outcome.capitalize()}: {s.ticker} run {s.run}, {s.target[0]} ({s.target[1]})"
        + (f": {s.detail}" if s.detail else "")
        for s in result.scores
        if s.outcome in ("wrong", "rejected", "missing")
    ]
    lines += [
        f"- Rejected insight: {case.ticker} run {run}, {insight.category}, {problem}: "
        f"{insight.quote!r}"
        for case, run, insight, problem in result.rejected
    ]
    return [" ".join(line.split()) for line in lines] or ["None."]


def _rate(part: int, whole: int) -> str:
    return f"{part / whole:.1%} ({part} of {whole})" if whole else "n/a"


def review_rows(result: Results) -> list[list[str]]:
    """Pick insights at random with a fixed seed, so nobody chooses the flattering ones."""
    picker = random.Random(REVIEW_SEED)
    rows = [["id", "ticker", "category", "insight", "quote", "filing_url", "rating", "notes"]]
    for ticker in FINAL:
        pool = [(c, i) for c, run, i in result.accepted if c.ticker == ticker and run == 1]
        for case, insight in picker.sample(pool, min(REVIEW_PER_COMPANY, len(pool))):
            rows.append(
                [
                    str(len(rows)),
                    ticker,
                    insight.category,
                    insight.summary,
                    insight.quote,
                    case.filing_url,
                    "",
                    "",
                ]
            )
    return rows


def write_review(path: Path, rows: list[list[str]]) -> bool:
    """Write the review sheet unless it already holds someone's ratings or notes."""
    if path.exists():
        with path.open(newline="", encoding="utf-8-sig") as file:
            if any(row.get("rating") or row.get("notes") for row in csv.DictReader(file)):
                return False
    # The byte order mark makes Excel read curly quotes and dashes correctly.
    with path.open("w", newline="", encoding="utf-8-sig") as file:
        csv.writer(file, lineterminator="\n").writerows(rows)
    return True


def main() -> None:
    parser = argparse.ArgumentParser(prog="evaluate", description=__doc__)
    parser.add_argument(
        "--tune",
        nargs="+",
        choices=VERSIONS,
        metavar="VERSION",
        help="run once on the tuning companies only, and print the errors",
    )
    args = parser.parse_args()
    load_env()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        model, cap = llm_model(), llm_spend_cap()
        client = anthropic.Anthropic(api_key=anthropic_api_key(), max_retries=5)
        with (
            Session(create_engine(database_url())) as session,
            SecClient(sec_user_agent(), SEC_CACHE_DIR) as sec,
        ):
            tuning_cases = [load_case(session, sec, ticker) for ticker in TUNING]
            if args.tune:
                results = evaluate(session, client, model, cap, tuning_cases, args.tune, 1)
                print("\n".join(_summary(results, 1)))
                for version, result in results.items():
                    print(f"\n{version}", *_errors(result), sep="\n")
                print(f"\nTotal spent: ${total_spent(session):.4f} of ${cap}")
                return
            final_cases = [load_case(session, sec, ticker) for ticker in FINAL]
            tuning = evaluate(session, client, model, cap, tuning_cases, VERSIONS, RUNS)
            final = evaluate(session, client, model, cap, final_cases, VERSIONS, RUNS)
            text = report(model, tuning, final, RUNS, total_spent(session))
    except (LlmError, LookupError, RuntimeError, SecError) as error:
        sys.exit(f"Error: {error}")
    (DOCS_DIR / "eval_results.md").write_text(text, encoding="utf-8", newline="\n")
    print(f"Wrote {DOCS_DIR / 'eval_results.md'}")
    review = DOCS_DIR / "insight_review.csv"
    if write_review(review, review_rows(final["v2"])):
        print(f"Wrote {review}")
    else:
        print(f"Kept {review}: it already has ratings or notes")
