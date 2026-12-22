import csv
import json
from dataclasses import replace
from decimal import Decimal

import anthropic
import httpx2
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import evaluate as ev
from app import llm
from app.config import llm_spend_cap
from app.extraction import ExtractedFigure
from app.llm import LlmError, SpendCapError, cost, total_spent
from app.models import LlmExtraction

MODEL = "claude-haiku-5-5"
CAP = Decimal(3)
ROWS = {
    "revenue": ("Total revenue $ 480 $ 500 $ 450", ["480", "500", "450"]),
    "operating_income": ("Operating income 90 80 (70 )", ["90", "80", "(70)"]),
    "capex": ("Capital expenditures (41 ) (1,040 ) (39 )", ["(41)", "(1,040)", "(39)"]),
}
TRUTH = {
    (metric, year): Decimal(value) * 1_000_000
    for metric, values in {
        "revenue": (480, 500, 450),
        "operating_income": (90, 80, -70),
        "capex": (41, 1040, 39),
    }.items()
    for year, value in zip(ev.Year, values, strict=True)
}
INSIGHTS = [
    {
        "category": "revenue_driver",
        "quote": "Net sales rose 8% because we opened new stores",
        "summary": "New stores raised sales.",
    },
    {
        "category": "capex_commentary",
        "quote": "We spent $41 billion on capital expenditures",
        "summary": "Made up.",
    },
]


def figures():
    return [
        {
            "metric": metric,
            "year": year,
            "quote": quote,
            "value_as_printed": value,
            "unit": "millions",
        }
        for metric, (quote, values) in ROWS.items()
        for year, value in zip(ev.Year, values, strict=True)
    ]


class FakeClaude:
    """Stands in for the API behind the real SDK, so requests are built and parsed for real."""

    def __init__(self):
        self.calls = []
        self.input_tokens = 1000
        self.overrides = {}
        self.status = 200

    def handle(self, request):
        body = json.loads(request.content)
        if request.url.path.endswith("count_tokens"):
            return httpx2.Response(200, json={"input_tokens": self.input_tokens})
        self.calls.append(body)
        if self.status != 200:
            error = {"type": "error", "error": {"type": "api_error", "message": "broken"}}
            return httpx2.Response(self.status, json=error)
        is_figures = "figures" in body["output_config"]["format"]["schema"]["properties"]
        output = {"figures": figures()} if is_figures else {"items": INSIGHTS}
        message = {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": body["model"],
            "content": [
                {"type": "thinking", "thinking": "", "signature": "x"},
                {"type": "text", "text": json.dumps(output)},
            ],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": self.input_tokens, "output_tokens": 200},
        }
        return httpx2.Response(200, json=message | self.overrides)

    def client(self):
        transport = httpx2.MockTransport(self.handle)
        return anthropic.Anthropic(
            api_key="test", max_retries=0, http_client=httpx2.Client(transport=transport)
        )


@pytest.fixture
def claude():
    return FakeClaude()


@pytest.fixture
def session(migrated_db):
    with Session(migrated_db) as s:
        yield s


@pytest.fixture
def case(session, sec):
    # The company is not loaded yet, so this also ingests it from the fixtures.
    loaded = ev.load_case(session, sec.client(), "EXMP")
    return replace(loaded, truth=TRUTH)


def run(session, claude, case, *, versions=("v1",), runs=1, cap=CAP):
    return ev.evaluate(session, claude.client(), MODEL, cap, [case], versions, runs)


def test_case_uses_values_from_the_same_filing_only(session, sec):
    case = ev.load_case(session, sec.client(), "EXMP")
    assert case.accession_number == "0000000001-25-000002"
    # 480 is what this filing says for 2023; the earlier filing said 500.
    assert case.truth == {("revenue", "prior"): 480}


def test_correct_answers_score_and_fake_quotes_are_rejected(session, claude, case):
    result = run(session, claude, case)["v1"]
    assert (result.count("correct"), len(result.scores), result.accuracy()) == (9, 9, 1.0)
    assert [insight.summary for _, _, insight in result.accepted] == ["New stores raised sales."]
    assert [insight.summary for _, _, insight, _ in result.rejected] == ["Made up."]
    assert result.cost == 2 * (1000 * Decimal("0.10") + 200 * Decimal("0.50")) / 1_000_000


def test_request_sends_the_prompt_file_and_only_selected_text(session, claude, case):
    run(session, claude, case, versions=("v2",))
    assert len(claude.calls) == 2
    prompts = {(ev.PROMPTS_DIR / "v2" / f"{k}.md").read_text() for k in ("insights", "financials")}
    assert {call["system"] for call in claude.calls} == prompts
    for call in claude.calls:
        assert call["model"] == MODEL
        assert "Unresolved" not in call["messages"][0]["content"]


def test_cache_is_by_filing_version_model_run_and_input(session, claude, case, monkeypatch):
    run(session, claude, case)
    first = run(session, claude, case)["v1"]
    assert len(claude.calls) == 2
    assert first.accuracy() == 1.0
    run(session, claude, case, versions=("v1", "v2"))
    assert len(claude.calls) == 4
    run(session, claude, case, runs=2)
    assert len(claude.calls) == 6
    monkeypatch.setattr(llm, "EFFORT", "low")
    run(session, claude, case)
    assert len(claude.calls) == 8


def test_tokens_and_cost_are_logged(session, claude, case):
    run(session, claude, case)
    rows = session.scalars(select(LlmExtraction)).all()
    assert {(r.input_tokens, r.output_tokens, r.cost_usd) for r in rows} == {
        (1000, 200, Decimal("0.0002"))
    }
    assert total_spent(session) == Decimal("0.0004")


def test_spend_cap_stops_before_the_call(session, claude, case):
    # One call can cost at most 1,000 in and 16,000 out: $0.0081.
    with pytest.raises(SpendCapError, match="LLM_SPEND_CAP_USD"):
        run(session, claude, case, cap=Decimal("0.0080"))
    assert claude.calls == []


def test_spend_cap_counts_earlier_runs_and_keeps_finished_work(session, claude, case):
    run(session, claude, case)
    with pytest.raises(SpendCapError):
        run(session, claude, case, versions=("v2",), cap=Decimal("0.0084"))
    assert len(claude.calls) == 2
    assert run(session, claude, case, cap=Decimal(0))["v1"].accuracy() == 1.0  # all cached


def test_parallel_calls_cannot_reserve_past_the_cap():
    budget = llm.Budget(Decimal(1), Decimal("0.5"))
    budget.reserve(Decimal("0.4"))
    with pytest.raises(SpendCapError):
        budget.reserve(Decimal("0.2"))
    budget.settle(Decimal("0.4"), Decimal("0.1"))
    budget.reserve(Decimal("0.4"))


def test_calls_are_spaced_to_stay_under_the_token_rate_limit():
    waits = []
    pacer = llm.Pacer(clock=lambda: 0.0, sleep=waits.append)
    for _ in range(3):
        pacer.wait(100_000)  # a quarter of a minute's allowance each
    assert waits == [0, 15, 30]


@pytest.mark.parametrize(
    ("overrides", "error"),
    [
        ({"stop_reason": "refusal", "content": []}, "stopped early: refusal"),
        ({"stop_reason": "max_tokens"}, "stopped early: max_tokens"),
        ({"content": [{"type": "text", "text": "{}"}]}, "did not match the schema"),
        ({"model": "claude-other"}, "served by claude-other"),
    ],
)
def test_failed_calls_are_paid_for_logged_and_scored(session, claude, case, overrides, error):
    claude.overrides = overrides
    result = run(session, claude, case)["v1"]
    assert (result.count("failed"), result.accuracy()) == (9, 0.0)
    assert len(result.failures) == 2
    assert error in result.failures[0]
    assert total_spent(session) == result.cost > 0


def test_api_error_stops_with_a_clear_message(session, claude, case):
    claude.status = 500
    with pytest.raises(LlmError, match="Claude API error"):
        run(session, claude, case)
    assert total_spent(session) == 0


def test_text_over_the_cheap_price_limit_is_not_sent(session, claude, case):
    claude.input_tokens = 99_000
    with pytest.raises(LlmError, match="over the 98,000 limit"):
        run(session, claude, case)
    assert claude.calls == []


def test_missing_section_counts_as_a_failure(session, claude, case):
    broken = replace(case, sections=None, section_error="Could not find MD&A")
    result = run(session, claude, broken)["v1"]
    assert result.count("failed") == 9
    assert claude.calls == []


def test_each_kind_of_wrong_answer_is_told_apart(case):
    answers = figures()
    answers[0]["unit"] = "thousands"
    answers[1]["value_as_printed"] = "450"
    answers[2]["quote"] = "Total revenue $ 450"
    del answers[3]
    scores, rejected = ev.score_figures(case, 1, [ExtractedFigure(**a) for a in answers])
    assert [s.outcome for s in scores] == ["wrong", "wrong", "rejected", "missing"] + [
        "correct"
    ] * 5
    assert "(wrong unit)" in scores[0].detail
    assert "(wrong unit)" not in scores[1].detail
    assert rejected == 1


def test_long_prompts_cost_five_times_more():
    assert cost(MODEL, 100_000, 1000) == Decimal("0.0105")
    assert cost(MODEL, 100_001, 1000) == Decimal("0.0525005")
    with pytest.raises(LlmError, match="No price"):
        cost("claude-unknown", 1, 1)


@pytest.mark.parametrize("raw", [None, "", "three", "-1", "NaN"])
def test_spend_cap_must_be_set(monkeypatch, raw):
    monkeypatch.delenv("LLM_SPEND_CAP_USD", raising=False)
    if raw is not None:
        monkeypatch.setenv("LLM_SPEND_CAP_USD", raw)
    with pytest.raises(RuntimeError, match="LLM_SPEND_CAP_USD"):
        llm_spend_cap()


def test_report_shows_scores_costs_and_every_error(session, claude, case):
    results = run(session, claude, case, versions=ev.VERSIONS, runs=2)
    text = ev.report(MODEL, results, results, 2, total_spent(session))
    assert "| **Accuracy** | **100.0% (18 of 18)** | **100.0% (18 of 18)** |" in text
    assert "| **Insight quotes rejected** | **50.0% (2 of 4)**" in text
    assert "| **Cost per filing** | **$0.0004**" in text
    assert text.count("- Rejected insight: EXMP run") == 4
    assert "Too easy to compare on accuracy" in text
    results["v1"].scores[0] = replace(results["v1"].scores[0], outcome="wrong")
    text = ev.report(MODEL, results, results, 2, total_spent(session))
    assert "Too easy to compare on accuracy" not in text


def test_review_sheet_is_repeatable_blank_and_never_overwrites_ratings(
    session, claude, case, tmp_path, monkeypatch
):
    monkeypatch.setattr(ev, "FINAL", ("EXMP",))
    result = run(session, claude, case)["v1"]
    rows = ev.review_rows(result)
    assert rows == ev.review_rows(result)
    path = tmp_path / "review.csv"
    assert ev.write_review(path, rows)
    assert ev.write_review(path, rows)
    [row] = csv.DictReader(path.open(encoding="utf-8-sig"))
    assert (row["ticker"], row["rating"], row["notes"]) == ("EXMP", "", "")
    path.write_text(path.read_text(encoding="utf-8-sig").rstrip()[:-1] + "4,good\n", "utf-8-sig")
    before = path.read_bytes()
    assert not ev.write_review(path, rows)
    assert path.read_bytes() == before
