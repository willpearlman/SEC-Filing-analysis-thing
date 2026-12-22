# Interview questions

Fifteen hard questions about this project. Answers are left out on purpose: read the files, then answer in your own words.

## Prompt design

**1. What exactly changed between prompt v1 and v2, and which change do you think cut the rejected quotes from 6.6% to 0%? How would you prove it was that change and not another?**
Study: `prompts/v1/insights.md`, `prompts/v2/insights.md`, `docs/eval_results.md`

**2. The model must copy a number and its unit as printed, and Python does the conversion. Why not ask the model for the value in dollars? What kinds of error does this prevent, and which can still get through?**
Study: `prompts/v2/financials.md`, `backend/app/extraction.py`, `backend/tests/test_extraction.py`

**3. A filing is text from outside your control. What could happen if a 10-K contained instructions aimed at the model, and what in the design limits the damage?**
Study: `backend/app/llm.py`, `backend/app/extraction.py`, `backend/app/filing_text.py`

## Evaluation

**4. Both prompts scored 135 of 135. Is that a good result or a bad evaluation? Design a version of the test that could tell the two prompts apart.**
Study: `docs/eval_results.md`, `backend/app/evaluate.py`, `backend/app/filing_text.py`

**5. You ran each prompt three times on five companies. What do the repeats tell you, and what do they not? How many companies would you want before claiming v2 is better?**
Study: `docs/eval_results.md`, `docs/DECISIONS.md` (Phase 5)

**6. How did you keep the final five companies separate from tuning? Name every way information about them could still have leaked into the design.**
Study: `docs/DECISIONS.md` (Phase 5), `backend/app/evaluate.py`, `backend/app/filing_text.py`

**7. A quote can be real while the summary above it is wrong or useless. How would you measure that, and what does the project have today?**
Study: `docs/insight_review.csv`, `backend/app/evaluate.py`, `docs/REVIEW.md`

## Tradeoffs

**8. Restated values are chosen when the data is read, not flagged when it is stored. What does that cost, what does it protect against, and when would you switch?**
Study: `backend/app/statements.py`, `backend/app/models.py`, `docs/DECISIONS.md` (Phases 1 and 3)

**9. The default WACC is 9% for every company. Defend that to someone who values companies for a living, then explain what you would need to do better.**
Study: `backend/app/dcf_defaults.py`, `backend/app/dcf.py`, `docs/dcf_check.csv`

**10. Why does the page refuse to do any math, even for a live-updating DCF? What does that choice cost the user, and how is that cost kept small?**
Study: `backend/app/api.py`, `frontend/src/DcfPanel.tsx`, `frontend/src/api.ts`

## Failures

**11. P&G and McDonald's cannot be valued automatically. Trace exactly why, from the SEC data to what the user sees. How would you find the same problem across 500 companies?**
Study: `backend/app/tag_map.py`, `backend/app/statements.py`, `backend/app/dcf_defaults.py`

**12. The first full evaluation run stopped partway through. What happened, what was lost, and why was the fix pacing and not more retries?**
Study: `backend/app/llm.py`, `backend/tests/test_evaluate.py`

## Cost

**13. Walk through how the spend cap works when five calls run at once. How could spending still pass the cap, and what does the cache key need to contain to avoid paying twice or reusing a stale answer?**
Study: `backend/app/llm.py`, `backend/app/models.py`, `backend/tests/test_evaluate.py`

**14. The site is public. Show that a visitor cannot run up an API bill. Then explain what an attacker could still do, and what happens to the rate limits if you add a second server.**
Study: `backend/app/limits.py`, `backend/app/api.py`, `backend/tests/test_deploy.py`, `render.yaml`

## Limitations

**15. Claude Code wrote all of the code. How do you know it is correct, what did you check yourself, and which part would you trust least in production?**
Study: `docs/REVIEW.md`, `docs/DECISIONS.md`, `docs/dcf_check.csv`, `backend/tests/`, `README.md` (Known limitations)
