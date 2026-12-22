# SEC Filing Analysis Engine

## Goal
Enter a ticker. Get 5 years of 10-K financials, an editable DCF, and a source for every reported number.

## Stack
Python 3.12, FastAPI, SQLAlchemy, Alembic, Postgres (Docker), pytest, ruff.
React, TypeScript, Vite. Anthropic Python SDK.

## Scope
- US 10-K filers only. Exclude banks, insurers, and REITs.
- No user accounts, live prices, or trading advice.

## Hard rules
- Never invent financial data. Missing values are null with a reason.
- Every reported number stores its accession number, XBRL tag, unit, period dates, and filing URL.
- All math is plain Python. The LLM never calculates.
- Tests never call live APIs. Use saved fixtures.
- Secrets live in .env. Commit only .env.example.

## Workflow
- Read docs/PROGRESS.md first. Do only the phase I give you.
- Open only the files you need. Do not print whole files in chat.
- Run targeted tests while working and the full suite once at the end.
- If the same fix fails twice, stop and explain the cause.
- Ask before adding a dependency not listed here.
- At the end, update docs/PROGRESS.md in under 40 lines: done, decisions, known issues, next.
- Final message: under 10 lines, with test results and anything unverified.
## Roles
- Claude writes all code, tests, and docs. Will directs, sets requirements, and reviews.
- Log each major decision in docs/DECISIONS.md: options, choice, reason, who decided.
- End each phase with a review checklist: what to check, how, and the expected result. No code reading required.
- Only Will writes in docs/REVIEW.md. Never fill it in or claim he checked something.
