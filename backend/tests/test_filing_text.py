import pytest

from app.filing_text import SectionNotFoundError, html_to_text, select_sections
from tests.conftest import SEC_FIXTURES

FILING = SEC_FIXTURES / "Archives/edgar/data/1/000000000125000002/exmp-2024.htm"


@pytest.fixture(scope="module")
def text():
    return html_to_text(FILING.read_text(encoding="utf-8"))


def test_table_rows_stay_on_one_line_and_hidden_data_is_dropped(text):
    assert "Total revenue $ 480 $ 500 $ 450" in text.split("\n")
    assert "HIDDEN" not in text


def test_selects_only_the_relevant_sections(text):
    sections = select_sections(text)
    assert sections.risk_factors.startswith("Item 1A. Risk Factors\nRisk 0:")
    assert "Unresolved" not in sections.narrative
    assert sections.mdna.endswith("new plant in Ohio.")
    assert "Total revenue" not in sections.narrative
    assert "Operating income 90 80" in sections.income_statement
    assert "Capital expenditures (41 )" in sections.cash_flow_statement


def test_contents_entries_are_not_mistaken_for_statements(text):
    assert select_sections(text).income_statement.startswith("Consolidated Statements of Income\n")


@pytest.mark.parametrize(
    ("heading", "name"),
    [
        ("Item 1A. Risk Factors", "risk factors"),
        ("Item 7. Management", "MD&A"),
        ("Consolidated Statements of Income", "income statement"),
        ("Consolidated Statements of Cash Flows", "cash flow statement"),
    ],
)
def test_missing_section_is_an_error_that_names_it(text, heading, name):
    with pytest.raises(SectionNotFoundError, match=name):
        select_sections(text.replace(heading, "Something else"))


def test_risks_inside_mdna_are_sent_once(text):
    sections = select_sections(text)
    nested = type(sections)(sections.risk_factors, sections.narrative, "", "")
    assert nested.narrative == nested.mdna


def test_page_numbers_do_not_split_sentences():
    assert html_to_text("<p>We may</p><div>13</div><p>lose sales in 2024.</p>") == (
        "We may\nlose sales in 2024."
    )
