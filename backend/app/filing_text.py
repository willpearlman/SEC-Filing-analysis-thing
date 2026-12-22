"""Turn a 10-K's HTML into plain text and pick out the sections worth sending to the LLM."""

import re
from dataclasses import dataclass
from html.parser import HTMLParser

BLOCK_TAGS = {"p", "div", "tr", "br", "li", "table", "h1", "h2", "h3", "h4", "h5", "h6"}
HIDDEN_TAGS = {"script", "style", "ix:header"}
MIN_SECTION_CHARS = 5000  # shorter matches are contents lists or cross-references
STATEMENT_CHARS = 9000
PAGE_NUMBER = re.compile(r"\D \d{1,3}$")  # how a line in a contents list ends


class SectionNotFoundError(ValueError):
    pass


@dataclass(frozen=True)
class Sections:
    risk_factors: str
    mdna: str
    income_statement: str
    cash_flow_statement: str

    @property
    def narrative(self) -> str:
        if self.risk_factors in self.mdna:
            return self.mdna  # some filings put the risks inside the same stretch of text
        return f"{self.risk_factors}\n\n{self.mdna}"

    @property
    def statements(self) -> str:
        return f"{self.income_statement}\n\n{self.cash_flow_statement}"


class _TextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden = 0
        self.row_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._break(tag)
        self.hidden += tag in HIDDEN_TAGS
        self.row_depth += tag == "tr"
        if tag in ("td", "th"):
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        self.hidden -= tag in HIDDEN_TAGS
        self.row_depth -= tag == "tr"
        self._break(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._break(tag)

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(re.sub(r"\s", " ", data))

    def _break(self, tag: str) -> None:
        # Inside a table row, keep every cell on one line so numbers stay with their label.
        if tag in BLOCK_TAGS:
            self.parts.append(" " if self.row_depth else "\n")


def html_to_text(html: str) -> str:
    parser = _TextParser()
    parser.feed(html)
    parser.close()
    lines = (re.sub(r" +", " ", line).strip() for line in "".join(parser.parts).split("\n"))
    # A line that is only a small number is a page number, which would split a sentence in two.
    return "\n".join(line for line in lines if line and not re.fullmatch(r"\d{1,3}", line))


def select_sections(text: str) -> Sections:
    return Sections(
        risk_factors=_narrative(
            text,
            "risk factors",
            start=r"(?:item\s*1a\b.{0,5})?\s*risk factors",
            end=r"item\s*(?:1b|1c|2)\b.*|unresolved staff comments|cybersecurity",
        ),
        mdna=_narrative(
            text,
            "MD&A",
            start=r"(?:item\s*7\b.{0,5})?\s*management['\u2019]s discussion and analysis.{0,80}",
            end=(
                r"item\s*(?:7a|8)\b.*|quantitative and qualitative disclosures? about market risks?"
                r"|(?:consolidated )?financial statements and supplementary data"
            ),
        ),
        income_statement=_statement(
            text,
            "income statement",
            title=r"statements? of (?:consolidated )?(?:net )?(?:income|earnings|operations)"
            r"|income statements?|consolidated results of operations",
            must_have=(r"income taxes", r"diluted"),
        ),
        cash_flow_statement=_statement(
            text,
            "cash flow statement",
            title=r"statements? of (?:consolidated )?cash flows?|cash flows? statements?",
            must_have=(
                r"\boperati(?:ng|ons)\b",
                r"\binvesting\b",
                r"\bfinancing\b",
                r"depreciation",
            ),
        ),
    )


def _narrative(text: str, name: str, start: str, end: str) -> str:
    """Return the longest stretch between a start heading and the next end heading."""
    ends = [m.start() for m in re.finditer(rf"(?im)^(?:{end})\.?$", text)]
    # Prefer headings that do not open a contents list. A few filings do put one inside a section.
    best = {True: "", False: ""}
    for match in re.finditer(rf"(?im)^(?:{start})\.?$", text):
        stop = next((e for e in ends if e > match.end()), None)
        contents = bool(PAGE_NUMBER.search(match[0])) or _is_contents_list(text, match.end())
        if stop is not None and stop - match.start() > len(best[contents]):
            best[contents] = text[match.start() : stop].strip()
    for section in (best[False], best[True]):
        if len(section) >= MIN_SECTION_CHARS:
            return section
    raise SectionNotFoundError(f"Could not find {name}")


def _is_contents_list(text: str, position: int) -> bool:
    lines = text[position : position + 1000].split("\n")[1:9]
    return sum(bool(PAGE_NUMBER.search(line)) for line in lines) >= 4


def _statement(text: str, name: str, title: str, must_have: tuple[str, ...]) -> str:
    """Return the text after the title that is followed by the most table rows."""
    best, best_rows = "", 0
    for match in re.finditer(rf"(?im)^.{{0,60}}(?:{title}).{{0,60}}$", text):
        if PAGE_NUMBER.search(match[0]):
            continue  # a contents entry
        window = text[match.start() : match.start() + STATEMENT_CHARS]
        if not all(re.search(pattern, window, re.IGNORECASE) for pattern in must_have):
            continue
        # A table row has a label followed by figures for at least two years.
        rows = len(re.findall(r"(?m)^[A-Za-z].*?[\d,.]+\)?\s+\D{0,4}\s*[\d,.]+\)?.*$", window))
        if rows > best_rows:
            best, best_rows = window, rows
    if not best:
        raise SectionNotFoundError(f"Could not find {name}")
    return best[: best.rfind("\n")]
