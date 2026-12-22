# Progress

## Done
- **Phase 1, scaffold:** FastAPI `GET /health`, Postgres 17, four tables (migration `0001`), CI running ruff, the migration and pytest.
- **Phase 2, ingestion:** `ingest <ticker>` loads 10-K and 10-K/A filings and XBRL facts. 8 requests per second, 5 attempts with backoff, raw responses cached 24 hours in `backend/.cache/sec` (`--refresh` skips the cache).
- **Phase 3, statements:** `app/tag_map.py` lists the tags per line item; `app/statements.py` picks the values when read. AAPL, MSFT, WMT, KO and CAT are fully covered for 5 years, and every number used matches its 10-K document.
- **Phase 4, DCF:** `app/dcf.py` is the pure engine; `app/dcf_defaults.py` derives the assumptions. AAPL base case: inputs in `docs/dcf_check.csv`, results in `docs/dcf_results.csv`.
- **Phase 5, LLM extraction:** `evaluate` extracts insights and figures from 10-K text and writes `docs/eval_results.md` and `docs/insight_review.csv`. On 5 unseen companies, v1 and v2 both got 135 of 135 figures right; v2 had 0% of insight quotes rejected against 6.6%, at $0.0074 per filing against $0.0062. Total spent: $0.49.

## Run it (PowerShell, from `backend/`)
1. Copy `.env.example` to `.env` in the repo root. Set a password in both places and `SEC_USER_AGENT`.
2. `docker compose up -d --wait`
3. `py -3.12 -m venv .venv; .venv\Scripts\pip install -e ".[dev]"`
4. Set `$env:DATABASE_URL` to the value in `.env`. Alembic, pytest and uvicorn do not load `.env`.
5. `.venv\Scripts\alembic upgrade head`, then `.venv\Scripts\pytest`
6. `.venv\Scripts\ingest AAPL`, then `.venv\Scripts\statement-coverage AAPL` or `.venv\Scripts\dcf AAPL`. All read `.env`.
7. For LLM extraction, set `ANTHROPIC_API_KEY` and `LLM_SPEND_CAP_USD` in `.env`, then `.venv\Scripts\evaluate`. Finished calls are cached, so a repeat is free.

## Decisions
- All major decisions, with options and who decided, are in `docs/DECISIONS.md`.
- Only Will writes in `docs/REVIEW.md`.

## Known issues
- The figure test is too easy to separate the prompts, and insight quality has no score until Will rates `docs/insight_review.csv`.
- v2 stretches to fill capex commentary when a filing says little (PG).
- Extraction is only run by `evaluate`; nothing else uses the insights yet.
- WACC (9%) and terminal growth (2.5%) are judgment calls, the same for every company, and drive the value.
- The DCF adds only cash and equivalents. AAPL also holds about $100B of marketable securities, roughly $7 a share.
- Capex stays at its historical rate forever. MSFT, WMT and KO trigger the warning for capex over 1.5 times D&A.
- Finance leases are not in debt (MSFT: $66.6B in FY2026).
- The SEC data omits company-specific tags. MSFT D&A is therefore depreciation + amortization, up to 5% off its cash flow line.
- Transition reports (10-KT) are not ingested.
- The rate limit is per process, so do not run several ingests at once.
- Database tests are skipped when `DATABASE_URL` is not set. CI always sets it.

## Next
- Phase 6, when given.
